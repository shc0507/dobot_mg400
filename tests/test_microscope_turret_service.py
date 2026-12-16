"""Manual turret teaching uses only simulated motors and encoder feedback."""

import copy
import json
import threading
from dataclasses import replace

import pytest
from test_microscope_service import (
    demo_rig as _demo_rig,
)
from test_microscope_service import (
    dispatch,
    establish_manual_reference,
    service_post,
    wait_command,
)

from microscope.encoder_profile import new_profile

demo_rig = _demo_rig


def turret(rig, action, body=None, actor="operator"):
    return service_post(rig, "turret-calibration/" + action, body, actor)


def begin(rig, *, reference=True):
    if reference:
        establish_manual_reference(rig)
    else:
        assert service_post(rig, "heartbeat").status_code == 200
    response = turret(rig, "begin", {"name": "Bench turret"})
    assert response.status_code == 200, response.json
    return response.json


def teach_all(rig):
    rig.port.sim.set_encoder_rotations(0)
    response = turret(rig, "zero")
    assert response.status_code == 200, response.json
    for ident in (1, 2, 3):
        with rig.port.lock:
            rig.port.sim.set_encoder_rotations(ident * 0.925)
        response = turret(rig, "record", {"objective_id": ident})
        assert response.status_code == 200, response.json
    assert turret(rig, "finish").status_code == 200
    response = turret(rig, "save", {"name": "Saved turret"})
    assert response.status_code == 200, response.json
    return response.json["draft"]


@pytest.mark.parametrize("known", [False, True])
def test_begin_releases_both_axes_without_moving_focus(demo_rig, known):
    rig = demo_rig()
    if known:
        establish_manual_reference(rig)
        assert dispatch(rig, "focus_move", steps=30)["last_command"]["result"] == "ok"
    else:
        assert service_post(rig, "heartbeat").status_code == 200
        rig.port.sim.focus.position = 30
    rig.service._objective_id, rig.service._objective_offset = 0, 0
    before = len(rig.port.commands)
    response = turret(rig, "begin", {"name": "Manual position"})
    assert response.status_code == 200, response.json
    commands = rig.port.commands[before:]
    assert [command for command in commands if command != "STATUS"] == [
        "OBJ DISABLE",
        "FOCUS DISABLE",
    ]
    assert rig.port.sim.focus.position == 30
    assert "focus_position" not in response.json["draft"]
    assert response.json["session"]["focus_position"] == 30
    assert response.json["session"]["focus_zeroed"] is False
    assert response.json["alignment"] == "encoder_rotations"
    assert response.json["draft"]["sensor"] == "AS5600"
    assert "reference" not in response.json
    assert not response.json["compatible_for_switch"]
    assert rig.service.snapshot()["objective_id"] is None
    assert rig.service.snapshot()["objective_offset_steps"] is None
    assert rig.service.snapshot()["busy"]


def test_begin_requires_lease_stationary_axes_and_no_recording(demo_rig, monkeypatch):
    rig = demo_rig()
    assert turret(rig, "begin", {"name": "x"}).status_code == 409
    establish_manual_reference(rig)
    rig.service._recording = object()
    assert turret(rig, "begin", {"name": "x"}).status_code == 409
    rig.service._recording = None
    status = rig.service._motor.read_status()
    monkeypatch.setattr(
        rig.service,
        "_fresh_status",
        lambda _: replace(status, focus=replace(status.focus, moving=True)),
    )
    assert turret(rig, "begin", {"name": "x"}).status_code == 409


def test_session_blocks_jobs_and_other_clients(demo_rig):
    rig = demo_rig()
    begin(rig)
    for action, args in (("focus_move", {"steps": 1}), ("select_objective", {"id": 1})):
        assert service_post(rig, "command", {"action": action, **args}).status_code == 409
    assert service_post(rig, "command", {"action": "set_focus_zero"}).status_code == 400
    assert turret(rig, "record", {"objective_id": 0}, actor="other").status_code == 409
    assert turret(rig, "upload", {"profile": "{}"}).status_code == 409


def test_record_uses_only_encoder_and_preserves_position_on_error(demo_rig, monkeypatch):
    rig = demo_rig()
    begin(rig)
    monkeypatch.setattr(
        rig.service._camera, "get_frame_packet", lambda **_: pytest.fail("Unexpected camera read")
    )
    assert turret(rig, "zero").status_code == 200
    rig.port.sim.set_encoder_rotations(0.925)
    before = len(rig.port.commands)
    first = turret(rig, "record", {"objective_id": 1})
    assert first.status_code == 200, first.json
    record = copy.deepcopy(first.json["draft"]["positions"]["1"])
    assert first.json["draft"]["schema_version"] == 7
    assert record["rotations"] == pytest.approx(0.925, abs=1 / 4096)
    assert set(record) == {
        "rotations",
        "raw_counts",
        "reference_revision",
        "boot_id",
        "recorded_at",
    }
    rig.port.sim.encoder_health = "magnet"
    rig.port.sim.encoder_referenced = False
    rig.port.sim.encoder_fault = "magnet"
    failed = turret(rig, "record", {"objective_id": 2})
    assert failed.status_code == 400
    assert rig.service.turret_calibration_state()["draft"]["positions"]["1"] == record
    assert set(rig.port.commands[before:]) == {"STATUS"}
    assert rig.service.snapshot()["cameras"] == {"microscope": True}


def test_manual_height_change_is_allowed_but_stale_encoder_preserves_draft(demo_rig, monkeypatch):
    rig = demo_rig()
    begin(rig)
    assert turret(rig, "zero").status_code == 200
    rig.port.sim.set_encoder_rotations(0.925)
    rig.port.sim.focus.position = 20
    assert turret(rig, "record", {"objective_id": 1}).status_code == 200
    before = copy.deepcopy(rig.service._turret_draft)
    status = rig.service._motor.read_status()
    monkeypatch.setattr(
        rig.service,
        "_fresh_status",
        lambda _: replace(
            status, objective_reference=replace(status.objective_reference, age_ms=251)
        ),
    )
    assert turret(rig, "record", {"objective_id": 1}).status_code == 400
    assert rig.service._turret_draft == before


@pytest.mark.parametrize("exit_action", ["finish", "cancel", "release", "expiry", "stop", "close"])
def test_all_exit_paths_end_session_without_enabling_or_moving(demo_rig, exit_action):
    rig = demo_rig()
    begin(rig)
    before = len(rig.port.commands)
    if exit_action in {"finish", "cancel"}:
        assert turret(rig, exit_action).status_code == 200
    elif exit_action == "release":
        assert service_post(rig, "release").status_code == 200
    elif exit_action == "expiry":
        rig.clock.now += 4
        rig.service.lease.poll()
    elif exit_action == "stop":
        rig.service.stop("any-client", 1)
    else:
        rig.service.close()
    assert rig.service._stop_done.wait(1)
    assert rig.service._turret_session is None
    assert rig.service._turret_draft is not None
    assert not any("MOVE" in item or "ENABLE" in item for item in rig.port.commands[before:])


def test_cancel_during_encoder_read_cannot_publish_late_record(demo_rig, monkeypatch):
    rig = demo_rig()
    begin(rig)
    assert turret(rig, "zero").status_code == 200
    before = copy.deepcopy(rig.service._turret_draft)
    entered, release = threading.Event(), threading.Event()
    original = rig.service._fresh_status

    def blocked(job):
        entered.set()
        assert release.wait(2)
        return original(job)

    monkeypatch.setattr(rig.service, "_fresh_status", blocked)
    results = []
    thread = threading.Thread(
        target=lambda: results.append(turret(rig, "record", {"objective_id": 1}))
    )
    thread.start()
    assert entered.wait(2)
    assert turret(rig, "cancel").status_code == 200
    release.set()
    thread.join(2)
    assert not thread.is_alive()
    assert results[0].status_code in (409, 503)
    assert rig.service._turret_draft == before


def test_cancel_after_encoder_read_cannot_publish_late_record(demo_rig, monkeypatch):
    rig = demo_rig()
    begin(rig)
    assert turret(rig, "zero").status_code == 200
    rig.port.sim.set_encoder_rotations(0.925)
    before = copy.deepcopy(rig.service._turret_draft)
    entered, release = threading.Event(), threading.Event()
    original = rig.service._require_encoder

    def blocked(status):
        encoder = original(status)
        entered.set()
        assert release.wait(2)
        return encoder

    monkeypatch.setattr(rig.service, "_require_encoder", blocked)
    results = []
    thread = threading.Thread(
        target=lambda: results.append(turret(rig, "record", {"objective_id": 1}))
    )
    thread.start()
    assert entered.wait(2)
    assert turret(rig, "cancel").status_code == 200
    release.set()
    thread.join(2)
    assert not thread.is_alive()
    assert results[0].status_code == 409
    assert rig.service._turret_draft == before


def test_complete_profile_save_select_export_upload_and_delete(demo_rig):
    rig = demo_rig()
    begin(rig)
    profile = teach_all(rig)
    ident = profile["profile_id"]
    selected = turret(rig, "select", {"id": ident})
    assert selected.status_code == 200 and selected.json["selected_profile"] == ident
    assert selected.json["compatible_for_switch"]
    exported = rig.client.get("/api/turret-calibration/profile/" + ident)
    assert exported.status_code == 200 and exported.json == profile
    assert turret(rig, "upload", {"profile": exported.get_data(as_text=True)}).status_code == 200
    assert turret(rig, "delete", {"id": ident}).status_code == 200
    rejected = service_post(rig, "command", {"action": "select_objective", "id": 0})
    assert rejected.status_code == 409
    assert "Select a complete" in rejected.json["error"]


def test_unknown_focus_reference_does_not_block_encoder_calibration(demo_rig):
    rig = demo_rig()
    begin(rig, reference=False)
    profile = teach_all(rig)
    assert "focus_position" not in profile
    response = turret(rig, "select", {"id": profile["profile_id"]})
    assert response.status_code == 200
    assert response.json["selected_profile"] == profile["profile_id"]
    assert response.json["compatible_for_switch"]
    assert "focus_position" not in response.json["draft"]
    rig.port.sim.objective.position = 0
    response = service_post(rig, "command", {"action": "focus_move", "steps": 1})
    assert response.status_code == 202
    state = wait_command(rig, response.json["command_id"])
    assert state["last_command"]["result"] == "ok", state
    assert not state["focus_zero_known"] and not rig.port.sim.focus.enabled


def test_legacy_camera_profile_refuses_before_motion(demo_rig):
    from test_microscope_single_capture_profile import focused_profile

    rig = demo_rig()
    service_post(rig, "heartbeat")
    profile = focused_profile()
    rig.service._turret_store.save(profile)
    before = list(rig.port.commands)
    response = turret(rig, "select", {"id": profile["profile_id"]})
    assert response.status_code == 400 and "encoder" in response.json["error"]
    assert rig.port.commands == before


def test_upload_large_profile_does_not_raise_other_route_limits(demo_rig):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    profile = new_profile("Import")
    text = json.dumps(profile, indent=2) + " " * 100_000
    assert turret(rig, "upload", {"profile": text}).status_code == 200
    assert turret(rig, "begin", {"name": "x" * 100_000}).status_code == 413
    assert turret(rig, "upload", {"profile": " " * (2 * 1024 * 1024 + 1)}).status_code == 400
    assert turret(rig, "record", {"objective_id": True}).status_code == 400


def test_resume_keeps_positions_but_new_profile_clears_them(demo_rig):
    rig = demo_rig()
    begin(rig)
    assert turret(rig, "zero").status_code == 200
    assert turret(rig, "finish").status_code == 200
    assert turret(rig, "begin").json["draft"]["positions"]
    assert turret(rig, "finish").status_code == 200
    assert turret(rig, "begin", {"name": "New", "new": True}).json["draft"]["positions"] == {}


def test_saved_draft_loads_without_changing_active_selection(demo_rig):
    rig = demo_rig()
    begin(rig)
    active = rig.service.turret_calibration_state()["selected_profile"]
    assert turret(rig, "zero").status_code == 200
    assert turret(rig, "finish").status_code == 200
    saved = turret(rig, "save").json["draft"]
    assert turret(rig, "begin", {"name": "Another"}).status_code == 200
    assert turret(rig, "finish").status_code == 200
    loaded = turret(rig, "load", {"id": saved["profile_id"]})
    assert loaded.status_code == 200 and loaded.json["draft"] == saved
    assert loaded.json["selected_profile"] == active
    assert turret(rig, "begin").json["draft"] == saved


def test_switch_uses_selected_snapshot_and_never_legacy_locator(demo_rig, monkeypatch):
    rig = demo_rig()
    begin(rig)
    profile = teach_all(rig)
    assert turret(rig, "select", {"id": profile["profile_id"]}).status_code == 200
    rig.port.sim.objective.position = 0
    entered, release = threading.Event(), threading.Event()
    observed = []

    def select(job, motor):
        entered.set()
        assert release.wait(2)
        observed.append(job.turret_profile)
        return {"objective_id": 0}

    monkeypatch.setattr(rig.service, "_select", select)
    response = service_post(rig, "command", {"action": "select_objective", "id": 0})
    assert response.status_code == 202
    assert entered.wait(2)
    changed = dict(profile, name="Changed on disk")
    rig.service._turret_store.save(changed)
    release.set()
    assert wait_command(rig, response.json["command_id"])["last_command"]["result"] == "ok"
    assert observed == [profile]


def test_lost_encoder_reference_refuses_before_any_move(demo_rig):
    rig = demo_rig()
    begin(rig)
    profile = teach_all(rig)
    assert turret(rig, "select", {"id": profile["profile_id"]}).status_code == 200
    rig.port.sim.encoder_referenced = False
    before = len(rig.port.commands)
    state = dispatch(rig, "select_objective", id=0)
    assert state["last_command"]["result"] == "failed"
    assert not any("GOTO" in command or "MOVE" in command for command in rig.port.commands[before:])


@pytest.mark.parametrize("recorded_focus", [None, 0, 30])
def test_selected_profile_switches_from_encoder_without_focus_motion(
    demo_rig, monkeypatch, recorded_focus
):
    rig = demo_rig()
    begin(rig, reference=recorded_focus is not None)
    profile = teach_all(rig)
    assert turret(rig, "select", {"id": profile["profile_id"]}).status_code == 200
    rig.port.sim.focus.position = recorded_focus or 0
    height = rig.port.focus_origin + rig.port.sim.focus.position
    monkeypatch.setattr(
        rig.service._camera, "get_frame_packet", lambda **_: pytest.fail("Unexpected camera read")
    )
    before = len(rig.port.commands)
    state = dispatch(rig, "select_objective", id=2)
    assert state["last_command"]["result"] == "ok", state
    assert state["objective_id"] == 2
    assert rig.port.focus_origin + rig.port.sim.focus.position == height
    assert not rig.port.sim.focus.enabled
    assert len(state["last_result"]["switches"]) == 1
    commands = rig.port.commands[before:]
    assert any(command.startswith("OBJ GOTO ") for command in commands)
    assert not any(command.startswith("FOCUS MOVE") for command in commands)


def test_unknown_recorded_focus_allows_direct_selection_at_current_height(demo_rig, monkeypatch):
    rig = demo_rig()
    begin(rig, reference=False)
    profile = teach_all(rig)
    assert turret(rig, "select", {"id": profile["profile_id"]}).status_code == 200
    establish_manual_reference(rig)
    assert dispatch(rig, "focus_move", steps=30)["last_command"]["result"] == "ok"
    height = rig.port.focus_origin + rig.port.sim.focus.position
    monkeypatch.setattr(
        rig.service._motor,
        "wait_focus_done",
        lambda *args, **kwargs: pytest.fail("Direct lens selection moved focus"),
    )
    before = len(rig.port.commands)
    state = dispatch(rig, "select_objective", id=2)
    assert state["last_command"]["result"] == "ok"
    assert state["objective_id"] == 2 and state["last_result"]["autofocus_run"] is False
    assert rig.port.focus_origin + rig.port.sim.focus.position == height
    commands = rig.port.commands[before:]
    assert any(command.startswith("OBJ GOTO ") for command in commands)
    assert not any(command.startswith("FOCUS MOVE") for command in commands)


def test_switch_does_not_read_camera_at_current_focus_height(demo_rig, monkeypatch):
    rig = demo_rig()
    begin(rig, reference=False)
    profile = teach_all(rig)
    assert turret(rig, "select", {"id": profile["profile_id"]}).status_code == 200
    expected = rig.port.sim.focus.position
    monkeypatch.setattr(
        rig.service._camera, "get_frame_packet", lambda **_: pytest.fail("Unexpected camera read")
    )
    before = len(rig.port.commands)
    state = dispatch(rig, "select_objective", id=2)
    assert state["last_command"]["result"] == "ok", state
    assert rig.port.sim.focus.position == expected
    assert not any(item.startswith("FOCUS MOVE") for item in rig.port.commands[before:])
    assert any(item.startswith("OBJ GOTO ") for item in rig.port.commands[before:])


def test_select_loads_saved_profile_and_delete_clears_matching_draft(demo_rig):
    rig = demo_rig()
    begin(rig)
    profile = teach_all(rig)
    assert turret(rig, "begin", {"name": "Different draft"}).status_code == 200
    assert turret(rig, "finish").status_code == 200
    selected = turret(rig, "select", {"id": profile["profile_id"]})
    assert selected.status_code == 200 and selected.json["draft"] == profile
    deleted = turret(rig, "delete", {"id": profile["profile_id"]})
    assert deleted.status_code == 200 and deleted.json["draft"] is None
    assert turret(rig, "save").status_code == 400


@pytest.mark.parametrize("patch", [{"encoder": "offline"}, {"encoder": "magnet"}, {"age_ms": 1000}])
def test_record_rejects_unhealthy_encoder_without_changing_draft(demo_rig, monkeypatch, patch):
    rig = demo_rig()
    begin(rig)
    assert turret(rig, "zero").status_code == 200
    before = copy.deepcopy(rig.service._turret_draft)
    status = rig.service._motor.read_status()
    monkeypatch.setattr(
        rig.service,
        "_fresh_status",
        lambda _: replace(status, objective_reference=replace(status.objective_reference, **patch)),
    )
    assert turret(rig, "record", {"objective_id": 1}).status_code == 400
    assert rig.service._turret_draft == before
