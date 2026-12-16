"""Arduino boot/zero changes invalidate active work, not saved optical coefficients."""

import copy

import pytest
from test_sample_search_acquisition import harness as harness

from orchestrator.sample_search.microscope_reference import encoder_reference
from orchestrator.sample_search.records import compatibility, evidence
from orchestrator.sample_search.wizard import microscope_identity


def reference():
    return {"boot_id": 7, "reference_revision": 3, "referenced": True}


def test_live_encoder_readings_do_not_change_operation_identity(harness):
    state = harness.microscope
    legacy = microscope_identity(state)
    state["turret_encoder"] = reference() | {"position_rotations": 0, "sample_age_s": 0}
    identity = microscope_identity(state)
    assert identity[:-4] == legacy[:-1]
    assert identity[-1] == state["stop_epoch"]
    state["turret_encoder"].update(position_rotations=2, sample_age_s=0.1)
    assert microscope_identity(state) == identity
    for key, value in (("boot_id", 8), ("reference_revision", 4), ("referenced", False)):
        changed = copy.deepcopy(state)
        changed["turret_encoder"][key] = value
        assert microscope_identity(changed) != identity


@pytest.mark.parametrize(
    "key,value", [("boot_id", None), ("boot_id", 0), ("reference_revision", -1), ("referenced", 1)]
)
def test_partial_encoder_identity_is_not_treated_as_legacy(key, value):
    state = {"turret_encoder": reference() | {key: value}}
    with pytest.raises(ValueError, match="reference identity"):
        encoder_reference(state)
    assert encoder_reference({}) is None


@pytest.mark.parametrize(
    "key,value", [("boot_id", 8), ("reference_revision", 4), ("referenced", False)]
)
def test_capture_rejects_reference_change_and_writes_no_image_record(harness, key, value):
    harness.microscope["turret_encoder"] = reference()
    harness.completed["turret_encoder"] = reference() | {key: value}
    with pytest.raises(ValueError, match="encoder reference changed"):
        harness.live.capture("page", lambda: None)
    assert not harness.writes


def test_capture_pins_encoder_reference_outside_saved_profile_bindings(harness):
    harness.microscope["turret_encoder"] = reference()
    harness.completed["turret_encoder"] = reference()
    observation = harness.live.capture("page", lambda: None)
    assert observation["turret_encoder_reference"] == reference()
    assert "turret_encoder_reference" not in observation["bindings"]
    assert "boot_id" not in observation["bindings"]
    assert evidence(observation)["turret_encoder_reference"] == reference()


def test_missing_native_status_keeps_compatibility_state_readable(harness):
    observation = harness.live.capture("page", lambda: None)
    harness.microscope["turret_encoder"] = {
        "boot_id": None,
        "reference_revision": None,
        "referenced": False,
    }
    result = compatibility({}, observation, harness.stage, harness.microscope, "5x")
    assert result["compatible"] is False
    assert "reference identity is unavailable" in result["mismatches"][0]
