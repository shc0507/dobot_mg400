"""Legacy camera profiles remain readable; new calibration records encoder positions."""

import copy

import pytest
from test_microscope_service import demo_rig as _demo_rig
from test_microscope_service import service_post
from test_microscope_turret import image_with_markers

from microscope import turret_calibration as turret

demo_rig = _demo_rig


def focused_profile():
    profile = turret.new_single_capture_profile("One picture per lens", "side")
    for ident in range(4):
        profile["captures"][str(ident)] = turret.capture(image_with_markers(ident), ident)
    return turret.validate_profile(profile)


def test_four_manual_capture_schema_and_store_round_trip(tmp_path):
    profile = focused_profile()
    assert turret.single_capture_ready(profile)
    assert len(profile["captures"]) == 4
    assert not {
        "clearance_captures",
        "safe_objective_id",
        "focus_response",
        "focus_offsets_pulses",
    } & set(profile)
    store = turret.TurretProfileStore(tmp_path)
    store.save(profile)
    assert store.select(profile["profile_id"]) == profile
    assert store.load(profile["profile_id"]) == profile
    assert turret.ProfileLocator(profile).locate(image_with_markers(2), target_id=2)["markers"]


def test_partial_manual_profile_is_readable_but_not_ready():
    profile = focused_profile()
    del profile["captures"]["0"]
    assert turret.validate_profile(profile) == profile
    assert not turret.single_capture_ready(profile)


@pytest.mark.parametrize("field", ["focus_response", "focus_offsets_pulses", "clearance_captures"])
def test_manual_profile_rejects_old_mechanical_fields(field):
    profile = focused_profile()
    profile[field] = {}
    with pytest.raises(ValueError, match="fields"):
        turret.validate_profile(profile)


def test_legacy_two_height_profile_is_not_silently_reinterpreted():
    legacy = turret.new_visual_profile("Two heights", "side")
    before = copy.deepcopy(legacy)
    assert turret.validate_profile(legacy) == before
    assert not turret.single_capture_ready(legacy)


def test_new_alignment_profile_requires_only_four_x_captures():
    old = focused_profile()
    profile = turret.new_alignment_profile("X alignment", "side")
    assert not turret.is_complete(profile)
    profile["captures"] = copy.deepcopy(old["captures"])
    assert turret.visual_ready(turret.validate_profile(profile))
    assert profile["schema_version"] == 6
    assert "initial_5x_capture" not in profile


@pytest.mark.parametrize("version", [2, 3, 4, 5])
def test_legacy_x_profiles_are_readable_without_rewriting_height_evidence(tmp_path, version):
    profile = focused_profile()
    profile["schema_version"] = version
    if version == 3:
        profile.update(clearance_captures={}, safe_objective_id=0, focus_response=None)
    elif version == 5:
        profile["initial_5x_capture"] = None
    original = copy.deepcopy(profile)
    store = turret.TurretProfileStore(tmp_path)
    store.save(profile)
    saved = (store.root / (profile["profile_id"] + ".json")).read_bytes()
    assert turret.visual_ready(profile)
    assert store.select(profile["profile_id"]) == original
    assert store.load(profile["profile_id"]) == original
    assert (store.root / (profile["profile_id"] + ".json")).read_bytes() == saved
    summary = store.list()[0]
    assert not summary["ready"]
    assert summary["legacy"]
    assert not summary["needs_initial_focus"] and not summary["needs_height_calibration"]


def test_loading_legacy_profile_preserves_id_schema_and_saved_bytes(demo_rig):
    rig = demo_rig()
    old = focused_profile()
    old["schema_version"] = 5
    old["initial_5x_capture"] = copy.deepcopy(old["captures"]["0"])
    rig.service._turret_store.save(old)
    path = rig.service._turret_store.root / (old["profile_id"] + ".json")
    original = path.read_bytes()
    service_post(rig, "heartbeat")
    loaded = service_post(rig, "turret-calibration/load", {"id": old["profile_id"]})
    assert loaded.status_code == 200
    assert loaded.json["draft"] == old
    assert path.read_bytes() == original
    before = len(rig.port.commands)
    assert service_post(rig, "turret-calibration/begin").status_code == 409
    assert not any(" MOVE " in c or c.endswith(" ENABLE") for c in rig.port.commands[before:])
    assert path.read_bytes() == original


def test_removed_initial_capture_is_rejected_without_changes_or_motor_commands(demo_rig):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    service_post(rig, "turret-calibration/begin", {"new": True})
    service_post(rig, "turret-calibration/zero")
    saved = copy.deepcopy(rig.service._turret_draft)
    before = list(rig.port.commands)
    response = service_post(rig, "turret-calibration/record_initial")
    assert response.status_code == 400
    assert rig.service._turret_draft == saved
    assert rig.port.commands == before


def test_human_sets_zero_then_records_other_lenses_once_without_powering_motors(demo_rig):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    prefix = "turret-calibration/"
    assert service_post(rig, prefix + "begin", {"name": "Manual four"}).status_code == 200
    before = len(rig.port.commands)
    assert service_post(rig, prefix + "zero").status_code == 200
    for ident in (2, 3, 1):
        rig.port.sim.set_encoder_rotations(ident * 0.925)
        rig.port.sim.focus.position = ident * 20
        result = service_post(rig, prefix + "record", {"objective_id": ident})
        assert result.status_code == 200, result.json
        assert not rig.port.sim.objective.enabled and not rig.port.sim.focus.enabled
    profile = result.json["draft"]
    assert profile["schema_version"] == 7
    assert turret.is_complete(profile)
    assert service_post(rig, prefix + "finish").status_code == 200
    assert service_post(rig, prefix + "save").status_code == 200
    assert not any(
        " MOVE " in line or line.endswith(" ENABLE") for line in rig.port.commands[before:]
    )


@pytest.mark.parametrize(
    "action,args",
    [
        ("measure_response", {}),
        ("focus_move", {"steps": 10}),
        ("return_clearance", {"objective_id": 0}),
    ],
)
def test_manual_calibration_does_not_expose_motor_actions(demo_rig, action, args):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    before = list(rig.port.commands)
    result = service_post(rig, "turret-calibration/" + action, args)
    assert result.status_code == 400
    assert rig.port.commands == before


def test_rerecord_zero_preserves_other_manual_positions(demo_rig):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    prefix = "turret-calibration/"
    service_post(rig, prefix + "begin", {"name": "Manual four"})
    assert service_post(rig, prefix + "zero").status_code == 200
    rig.port.sim.set_encoder_rotations(0.925)
    assert service_post(rig, prefix + "record", {"objective_id": 1}).status_code == 200
    first = copy.deepcopy(rig.service._turret_draft["positions"]["1"])
    rig.port.sim.set_encoder_rotations(0)
    rig.port.sim.focus.position = 20
    result = service_post(rig, prefix + "zero")
    assert result.status_code == 200
    assert result.json["draft"]["positions"]["1"] == first


def test_begin_attempts_both_disables_even_if_first_acknowledgement_fails(demo_rig, monkeypatch):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    calls = []
    disable_focus = rig.service._motor.focus_disable

    def fail_objective(**_kwargs):
        calls.append("objective")
        raise RuntimeError("Missing objective acknowledgement")

    def focus(**kwargs):
        calls.append("focus")
        return disable_focus(**kwargs)

    monkeypatch.setattr(rig.service._motor, "objective_disable", fail_objective)
    monkeypatch.setattr(rig.service._motor, "focus_disable", focus)
    result = service_post(rig, "turret-calibration/begin", {"name": "Manual"})
    assert result.status_code == 503
    assert calls[:2] == ["objective", "focus"]
    assert rig.service._turret_session is None


def test_record_refuses_if_focus_driver_is_still_powered(demo_rig):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    service_post(rig, "turret-calibration/begin", {"name": "Manual"})
    assert service_post(rig, "turret-calibration/zero").status_code == 200
    rig.port.sim.focus.enabled = True
    rig.port.sim.focus.sleeping = False
    before = copy.deepcopy(rig.service._turret_draft)
    result = service_post(rig, "turret-calibration/record", {"objective_id": 1})
    assert result.status_code == 409
    assert rig.service._turret_draft == before
