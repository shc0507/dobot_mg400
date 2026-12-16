"""Autofocus completion survives native motor release, without inventing a height."""

import copy

import pytest
from test_sample_search_phase1 import focused_capture

from orchestrator.sample_search.records import finish_record, focus_evidence


def released_capture():
    observation, _, before, _ = focused_capture()
    before.update(
        focus_position_pulses=None,
        focus_zero_known=False,
        focus_reference="relative_command",
        visual_focus={"phase": "idle_released"},
        motor_power={"focus": {"enabled": False, "sleeping": False}},
        last_result={
            "focus_position_pulses": 355,
            "focus_evidence": {
                "objective_id": 0,
                "quality": [7.0, 0.02],
                "profile": "turret-profile-digest",
                "camera": {"exposure": 20},
                "focus_roi": {"x": 0.1, "y": 0.1, "width": 0.6, "height": 0.6},
            },
        },
    )
    before["autofocus_run"]["phase"] = "complete"
    context = {"focus_evidence": focus_evidence(observation["stage_before"], before)}
    after = copy.deepcopy(before)
    after["last_command"] = {"id": "snapshot-1", "action": "snapshot", "result": "ok"}
    after["last_result"] = {"frame_id": 42, "image_space": "raw"}
    # Idle sleep may begin after autofocus. It does not change the focus result.
    after["motor_power"]["focus"]["sleeping"] = True
    return observation, context, before, after


def test_release_verifies_from_native_completion_not_an_absolute_focus_height():
    observation, context, before, after = released_capture()
    result = finish_record(observation, context, before, after)
    assert result["focus"]["verified"] is True
    assert result["focus"]["source"] == "autofocus_before_capture"
    assert result["focus"]["evidence"]["microscope"]["focus_position_pulses"] is None
    assert result["focus"]["evidence"]["completion"]["quality"] == [7.0, 0.02]
    result["focus"]["evidence"]["completion"]["quality"][0] = 0
    assert context["focus_evidence"]["completion"]["quality"][0] == 7.0
    assert before["last_result"]["focus_position_pulses"] == 355


@pytest.mark.parametrize("boundary", ["before", "after"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("instance", "new-service"),
        ("camera_session", "new-camera"),
        ("stop_epoch", 99),
        ("objective_id", 1),
        ("focus_position_pulses", 355),
        ("focus_zero_known", True),
        ("focus_reference", "unknown"),
        ("visual_focus", {"phase": "unverified"}),
        ("motor_power", {"focus": {"enabled": True}}),
        ("autofocus_run", {"verified": True, "phase": "complete", "objective_id": 1}),
    ],
)
def test_released_focus_requires_uninterrupted_capture_state(boundary, field, value):
    observation, context, before, after = released_capture()
    (before if boundary == "before" else after)[field] = value
    assert finish_record(observation, context, before, after)["focus"]["verified"] is False


@pytest.mark.parametrize(
    "change",
    ["no_proof", "wrong_objective", "bad_quality", "different_proof", "intervening_command"],
)
def test_release_without_matching_native_completion_stays_unverified(change):
    observation, context, before, after = released_capture()
    if change == "no_proof":
        context["focus_evidence"].pop("completion")
    elif change == "wrong_objective":
        context["focus_evidence"]["completion"]["objective_id"] = 1
        before["last_result"]["focus_evidence"]["objective_id"] = 1
    elif change == "bad_quality":
        context["focus_evidence"]["completion"]["quality"] = [None, 0]
        before["last_result"]["focus_evidence"]["quality"] = [None, 0]
    elif change == "different_proof":
        before["last_result"]["focus_evidence"]["quality"] = [9.0, 0.02]
    else:
        before["last_command"] = {"id": "jog-1", "action": "focus_jog", "result": "ok"}
    assert finish_record(observation, context, before, after)["focus"]["verified"] is False


@pytest.mark.parametrize("position", [float("nan"), float("inf"), True])
def test_invalid_numeric_position_does_not_use_release_fallback(position):
    observation, context, before, after = released_capture()
    for state in (context["focus_evidence"]["microscope"], before, after):
        state["focus_position_pulses"] = position
    assert finish_record(observation, context, before, after)["focus"]["verified"] is False


def test_plain_snapshot_does_not_inherit_released_autofocus_verification():
    observation, _, before, after = released_capture()
    assert finish_record(observation, {}, before, after)["focus"]["verified"] is False


def test_released_focus_is_invalid_after_an_intervening_stage_move():
    observation, context, before, after = released_capture()
    observation["stage_before"]["last_command"]["id"] = "move-away-and-back"
    assert finish_record(observation, context, before, after)["focus"]["verified"] is False
