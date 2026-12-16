"""Encoder turret contract and service checks use only simulated hardware."""

import copy
from dataclasses import replace

import pytest
from test_microscope_service import demo_rig as _demo_rig
from test_microscope_service import (
    dispatch,
    install_visual_profile,
    prepare_focused_source,
    service_post,
)

from microscope.encoder_profile import counts_for_rotations, validate_profile
from microscope.motors import CommandRejected, MotorController

demo_rig = _demo_rig


def installed(rig):
    service_post(rig, "heartbeat")
    return install_visual_profile(rig)


@pytest.mark.parametrize("delta", [-101, -100, -11, 0, 100, 101])
def test_idle_lens_recognition_uses_accumulated_counts_across_all_lenses(demo_rig, delta):
    rig = demo_rig()
    profile = installed(rig)
    for ident, position in profile["positions"].items():
        target = counts_for_rotations(position["rotations"])
        rig.port.sim.set_encoder_rotations((target + delta) / 4096)
        status = rig.service._fresh_status()
        assert status.objective_reference.tolerance_counts == 5
        state = rig.service.snapshot()
        assert state["objective_id"] == (int(ident) if abs(delta) <= 100 else None)
        assert state["objective_offset_steps"] == (0 if delta == 0 else None)


def test_settled_20x_can_autofocus_but_explicit_reselection_still_positions(demo_rig):
    rig = demo_rig()
    profile = installed(rig)
    profile["positions"]["2"]["rotations"] = 7640 / 4096
    rig.service._turret_store.save(profile)
    rig.port.sim.set_encoder_rotations(7629 / 4096)
    before = len(rig.port.commands)
    state = prepare_focused_source(rig)
    assert state["autofocus_run"]["objective_id"] == 2
    assert not any(line.startswith("OBJ GOTO") for line in rig.port.commands[before:])
    state = dispatch(rig, "select_objective", id=2)
    assert state["last_command"]["result"] == "ok"
    assert len(state["last_result"]["switches"]) == 1
    encoder = rig.service._motor.read_status().objective_reference
    assert abs(encoder.counts - 7640) <= encoder.tolerance_counts == 5


def test_recognition_does_not_erase_small_nudges(demo_rig):
    rig = demo_rig()
    installed(rig)
    assert dispatch(rig, "select_objective", id=2)["objective_id"] == 2
    for offset in (1, 2):
        assert dispatch(rig, "objective_nudge", steps=1)["objective_offset_steps"] == offset
        rig.service._fresh_status()
        assert rig.service.snapshot()["objective_offset_steps"] == offset


def test_overlapping_recognition_windows_do_not_guess_an_objective(demo_rig):
    rig = demo_rig()
    profile = installed(rig)
    profile["positions"]["1"]["rotations"] = 160 / 4096
    rig.service._turret_store.save(profile)
    rig.port.sim.set_encoder_rotations(80 / 4096)
    state = dispatch(rig, "autofocus", mode="local")
    assert state["objective_id"] is None
    assert "between recorded lenses" in state["last_command"]["message"]


@pytest.mark.parametrize("source,target", [(0, 3), (3, 0), (2, 1), (1, 1)])
def test_native_absolute_selection_is_nonwrapping_and_camera_independent(
    demo_rig, monkeypatch, source, target
):
    rig = demo_rig()
    profile = installed(rig)
    rig.port.sim.set_encoder_rotations(source * 0.925)
    rig.service._objective_id = target  # An old cached ID must not decide whether to move.
    monkeypatch.setattr(rig.service._side, "open", lambda: pytest.fail("Opened Camera3"))
    monkeypatch.setattr(
        rig.service._side, "get_frame_packet", lambda **_: pytest.fail("Read Camera3")
    )
    before = len(rig.port.commands)
    state = dispatch(rig, "select_objective", id=target)
    assert state["last_command"]["result"] == "ok", state["last_command"]
    assert state["objective_id"] == target
    assert not any(line.startswith("FOCUS MOVE") for line in rig.port.commands[before:])
    moves = [line for line in rig.port.commands[before:] if line.startswith("OBJ GOTO")]
    assert len(moves) == (source != target)
    encoder = rig.service._motor.read_status().objective_reference
    expected = counts_for_rotations(profile["positions"][str(target)]["rotations"])
    assert abs(encoder.counts - expected) <= encoder.tolerance_counts
    assert not rig.port.sim.focus.enabled and not rig.port.sim.objective.enabled


def test_firmware_version_three_reports_native_encoder_reference(demo_rig):
    rig = demo_rig()
    assert rig.service._motor.firmware_version == "3.0.0"
    state = rig.service.snapshot()["turret_encoder"]
    assert state["boot_id"] == 1 and state["reference_revision"] == 0
    assert not state["referenced"] and state["position_rotations"] is None


def test_zero_references_only_the_current_shaft_without_changing_saved_offsets(demo_rig):
    rig = demo_rig()
    profile = installed(rig)
    digest = rig.service.snapshot()["turret_profile"]["digest"]
    rig.port.sim.set_encoder_rotations(0.25)
    rig.service._objective_id = 3
    before = len(rig.port.commands)
    response = service_post(rig, "turret-calibration/zero")
    assert response.status_code == 200, response.json
    assert response.json["encoder"]["reference_revision"] == 2
    assert response.json["encoder"]["position_rotations"] == 0
    assert response.json["encoder"]["raw_counts"] == 1024
    assert rig.service.snapshot()["objective_id"] is None
    assert rig.service._turret_store.selected() == profile
    assert rig.service.snapshot()["turret_profile"]["digest"] == digest
    assert not any(
        " MOVE " in line or " GOTO " in line or " ENABLE" in line
        for line in rig.port.commands[before:]
    )


def test_zero_requires_owner_and_no_active_job(demo_rig):
    rig = demo_rig()
    assert service_post(rig, "turret-calibration/zero").status_code == 409
    installed(rig)
    assert service_post(rig, "turret-calibration/zero", actor="other").status_code == 409
    rig.service._recording = object()
    try:
        assert service_post(rig, "turret-calibration/zero").status_code == 409
    finally:
        rig.service._recording = None


def test_unknown_encoder_reference_blocks_selection_without_automatic_zero(demo_rig):
    rig = demo_rig()
    installed(rig)
    rig.port.sim.encoder_referenced = False
    before = len(rig.port.commands)
    state = dispatch(rig, "select_objective", id=1)
    assert state["last_command"]["result"] == "failed"
    assert "5x" in state["last_command"]["message"]
    assert not any(line == "OBJ ZERO" or " GOTO " in line for line in rig.port.commands[before:])


def test_raw_focus_move_requires_no_encoder_reference_profile_or_side_camera(demo_rig, monkeypatch):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    monkeypatch.setattr(rig.service._side, "open", lambda: pytest.fail("Opened Camera3"))
    state = dispatch(rig, "focus_move", steps=10)
    assert state["last_command"]["result"] == "ok"
    assert state["last_result"]["focus_position_pulses"] == 10
    assert not state["turret_encoder"]["referenced"]


def test_main_camera_autofocus_is_independent_of_side_camera(demo_rig, monkeypatch):
    rig = demo_rig()
    installed(rig)
    monkeypatch.setattr(rig.service._side, "open", lambda: pytest.fail("Opened Camera3"))
    service_post(rig, "autofocus-settings", {"five_x_half_range_pulses": 62})
    state = dispatch(rig, "autofocus", mode="local")
    assert state["last_command"]["result"] == "ok", state["last_command"]
    assert state["autofocus_run"]["verified"]
    assert state["visual_focus"]["phase"] == "idle_released"


def test_changed_zero_revision_during_selection_invalidates_result(demo_rig, monkeypatch):
    rig = demo_rig()
    installed(rig)
    original = rig.service._motor.objective_goto

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        rig.port.sim.encoder_revision += 1
        return result

    monkeypatch.setattr(rig.service._motor, "objective_goto", changed)
    state = dispatch(rig, "select_objective", id=1)
    assert state["last_command"]["result"] == "failed"
    assert state["objective_id"] is None
    assert not rig.port.sim.objective.enabled and not rig.port.sim.focus.enabled


def test_native_failure_does_not_retry_or_fall_back_to_images(demo_rig, monkeypatch):
    rig = demo_rig()
    installed(rig)
    calls = []

    def fail(*args, **kwargs):
        calls.append(args)
        raise CommandRejected("OBJ GOTO: ERR OBJ STALL")

    monkeypatch.setattr(rig.service._motor, "objective_goto", fail)
    state = dispatch(rig, "select_objective", id=1)
    assert state["last_command"]["result"] == "failed"
    assert "STALL" in state["last_command"]["message"]
    assert state["objective_id"] is None and len(calls) == 1


def test_profile_accepts_both_motor_directions_and_rejects_wrap_order(demo_rig):
    rig = demo_rig()
    profile = installed(rig)
    negative = copy.deepcopy(profile)
    for value in negative["positions"].values():
        value["rotations"] *= -1
    assert validate_profile(negative) == negative
    negative["positions"]["2"]["rotations"] = 0.5
    with pytest.raises(ValueError, match="non-wrapping"):
        validate_profile(negative)


@pytest.mark.parametrize("rotations,counts", [(0.5 / 4096, 1), (-0.5 / 4096, -1), (1, 4096)])
def test_encoder_rounding_matches_native_half_away_from_zero(rotations, counts):
    assert counts_for_rotations(rotations) == counts


def test_status_validation_rejects_inconsistent_encoder_measurements(demo_rig):
    rig = demo_rig()
    line = rig.port.sim.status()[-1]
    assert MotorController._parse_objective_reference(line).boot == 1
    with pytest.raises(ValueError):
        MotorController._parse_objective_reference(
            line.replace("rotations=0.000000", "rotations=1.0")
        )


def test_encoder_reference_is_separate_from_focus_zero(demo_rig):
    rig = demo_rig()
    installed(rig)
    before = rig.service._motor.read_status().objective_reference
    assert dispatch(rig, "focus_move", steps=10)["last_command"]["result"] == "ok"
    after = rig.service._motor.read_status().objective_reference
    assert (after.boot, after.revision, after.counts) == (
        before.boot,
        before.revision,
        before.counts,
    )
    assert replace(after, age_ms=before.age_ms) == before


def test_v3_native_encoder_settlement_can_be_moving_without_remaining_pulses(demo_rig):
    rig = demo_rig()
    installed(rig)
    lines = rig.port.sim.status()
    # Native ObjectiveControl clears the pulse segment during its 150 ms encoder
    # settle window but retains moving until it emits DONE OBJ COUNTS.
    lines[1] = "OBJ: enabled=1 moving=1 speed=400 remaining=0 pos=740 sleeping=0 acceleration=2000"
    status = rig.service._motor._parse_status(lines, 100)
    assert status.objective.moving and status.objective.remaining == 0
    with pytest.raises(ValueError):
        MotorController._parse_axis(lines[1], "OBJ")
    with pytest.raises(ValueError):
        MotorController._parse_axis(lines[1].replace("OBJ:", "FOCUS:"), "FOCUS")


def test_encoder_profile_requires_explicit_simulation_provenance(demo_rig):
    rig = demo_rig()
    profile = installed(rig)
    assert profile["simulated"] is True
    missing = copy.deepcopy(profile)
    del missing["simulated"]
    with pytest.raises(ValueError):
        validate_profile(missing)
    measured = copy.deepcopy(profile)
    measured["simulated"] = False
    assert not rig.service._turret_compatible(measured)
    rig.service._turret_store.save(measured)
    response = service_post(rig, "turret-calibration/select", {"id": measured["profile_id"]})
    assert response.status_code == 400
    assert not rig.service.turret_calibration_state()["profiles"][0]["ready"]


def test_raw_snapshot_blocks_changed_encoder_reference_without_requiring_zero(
    demo_rig, monkeypatch
):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    camera = rig.service._camera
    original = camera.get_frame_packet

    def changed_reference(**kwargs):
        packet = original(**kwargs)
        if "after_id" in kwargs:
            rig.port.sim.encoder_revision += 1
        return packet

    monkeypatch.setattr(camera, "get_frame_packet", changed_reference)
    before = len(rig.port.commands)
    state = dispatch(rig, "snapshot", raw=True)
    assert state["last_command"]["result"] == "failed"
    assert "encoder reference changed" in state["last_command"]["message"]
    assert not any(
        " MOVE " in line or " GOTO " in line or "ZERO" in line
        for line in rig.port.commands[before:]
    )


def test_zero_attempts_both_motor_releases_before_reporting_acknowledgement_failure(
    demo_rig, monkeypatch
):
    rig = demo_rig()
    installed(rig)
    focus_disable = rig.service._motor.focus_disable
    calls = []

    def failed_release(**kwargs):
        calls.append("objective")
        raise RuntimeError("Missing objective release acknowledgement")

    def focus_release(**kwargs):
        calls.append("focus")
        return focus_disable(**kwargs)

    monkeypatch.setattr(rig.service._motor, "objective_disable", failed_release)
    monkeypatch.setattr(rig.service._motor, "focus_disable", focus_release)
    before = len(rig.port.commands)
    response = service_post(rig, "turret-calibration/zero")
    assert response.status_code == 503
    assert calls == ["objective", "focus"]
    assert "OBJ ZERO" not in rig.port.commands[before:]
