"""Survey rankings retain measured evidence without turning scores into certainty."""

import copy
import json
from types import SimpleNamespace

import pytest
from test_sample_search_confidence_integration import scored
from test_sample_search_coordinates import observation, xy_profile
from test_sample_search_manager import Adapter

from orchestrator.sample_search.scan_survey import WORKFLOW, interrupted_selection, record_view


def setup(matrix=None):
    run = {
        "workflow": WORKFLOW,
        "pinned": {"xy": xy_profile("5x", matrix=matrix)},
        "settings": {"centering_tolerance_px": 10, "confidence_threshold": 60},
        "context": {
            "limits": {"x": [-100, 100], "y": [-100, 100]},
            "position": {"x": 10, "y": -4, "insert": 3},
        },
        "candidates": [],
        "observations": [],
        "top_candidates": [],
        "selection": None,
    }
    runtime = SimpleNamespace(run=run, update=lambda **values: run.update(values))
    image = observation("5x") | {"artifact": "frame.png", "captured_at": 1234}
    return runtime, image


def test_no_match_and_preinspection_have_no_invented_zero_score():
    runtime, image = setup()
    record_view(runtime, image, purpose="survey")
    record_view(runtime, image, {"status": "no_match", "candidates": []}, usable=True)
    rows = runtime.run["observations"]
    assert len(rows) == 1 and rows[0]["match_status"] == "no_match"
    assert rows[0]["confidence_score"] is None and not rows[0]["candidate_ids"]
    assert not runtime.run["top_candidates"]


def test_best_observation_keeps_image_actual_pose_and_estimated_pose_together():
    runtime, first = setup()
    record_view(runtime, first, scored([310, 240], 70), usable=True)
    original = copy.deepcopy(runtime.run["top_candidates"][0])
    later = copy.deepcopy(first)
    later.update(id="second", artifact="second.png", captured_at=1240)
    later["position_rotations"]["x"] += 0.05
    # The changed pixel remains the same world target under this full 2x2 matrix.
    record_view(runtime, later, scored([305, 241.5], 85), usable=True)
    best = runtime.run["top_candidates"][0]
    assert len(runtime.run["candidates"]) == 1 and best["observations"] == 2
    assert best["id"] == original["id"] and best["artifact"] == "second.png"
    assert best["capture_position_rotations"] == later["position_rotations"]
    assert best["position_rotations"] == pytest.approx(original["position_rotations"])
    assert "correspondences" not in best["match"]
    record_view(runtime, later, scored([305, 241.5], 85), usable=True)
    assert runtime.run["top_candidates"][0]["observations"] == 2


def test_calibrated_distance_does_not_merge_separate_targets_on_anisotropic_axes():
    runtime, image = setup([[1000, 0], [0, 100]])
    result = scored([320, 240], 70)
    result["candidates"].append(scored([350, 240], 90)["candidates"][0])
    record_view(runtime, image, result, usable=True)
    assert len(runtime.run["candidates"]) == 2
    assert [row["confidence_score"] for row in runtime.run["top_candidates"]] == [90, 70]


def test_ineligible_high_score_does_not_erase_usable_observation_of_same_area():
    runtime, image = setup()
    record_view(runtime, image, scored([320, 240], 75), usable=True)
    newer = image | {"id": "newer", "artifact": "newer.png"}
    result = scored([320, 240], 95)
    result["candidates"][0]["visibility"] = "inferred_rim_overlap"
    record_view(runtime, newer, result, usable=True)
    best = runtime.run["top_candidates"][0]
    assert best["eligible"] and best["confidence_score"] == 75
    assert runtime.run["observations"][-1]["confidence_score"] == 95
    assert best["observations"] == 2


def test_top_five_are_ranked_and_return_views_do_not_change_selection_or_rank():
    runtime, image = setup()
    for index, score in enumerate([30, 80, 40, 90, 60, 70]):
        frame = image | {"id": str(index), "artifact": f"{index}.png"}
        record_view(runtime, frame, scored([40 + index * 50, 240], score), usable=True)
    assert [row["confidence_score"] for row in runtime.run["top_candidates"]] == [
        90,
        80,
        70,
        60,
        40,
    ]
    ranking = copy.deepcopy(runtime.run["top_candidates"])
    runtime.run["selection"] = {"candidate_id": ranking[0]["id"], "status": "returning"}
    record_view(
        runtime,
        image | {"id": "return"},
        scored([320, 240], 100),
        usable=True,
        purpose="interior_route",
    )
    assert runtime.run["top_candidates"] == ranking
    assert runtime.run["observations"][-1]["purpose"] == "best_return"
    assert runtime.run["observations"][-1]["confidence_score"] == 100
    json.dumps(runtime.run, allow_nan=False)


@pytest.mark.parametrize("status", ["paused", "incomplete", "cancelled", "failed"])
def test_interrupted_return_keeps_selected_target_and_measured_final_pose(status):
    runtime, image = setup()
    runtime.run.update(status=status, reason="test")
    runtime.run["selection"] = {
        "candidate_id": "best",
        "status": "positioning",
        "target_rotations": {"x": 11, "y": -5, "insert": 3},
    }
    interrupted_selection(runtime.run)
    assert runtime.run["result"]["status"] == "survey_best_unpositioned"
    assert runtime.run["result"]["position_rotations"] == image["position_rotations"]
    assert runtime.run["selection"]["status"] == (
        "positioning" if status == "paused" else "unpositioned"
    )


@pytest.mark.parametrize("score", [None, float("nan"), float("inf"), -1, 101, True])
def test_invalid_or_missing_score_is_not_a_positioning_candidate(score):
    runtime, image = setup()
    result = scored([320, 240], 80)
    result["candidates"][0]["confidence_score"] = score
    record_view(runtime, image, result, usable=True)
    best = runtime.run["top_candidates"][0]
    assert best["confidence_score"] is None and not best["eligible"]
    assert not best["accepted"] and best["eligibility_reason"] == "confidence_unavailable"
    json.dumps(runtime.run, allow_nan=False)


@pytest.mark.parametrize("reason", ["inferred_rim_overlap", "outside_stage_limits"])
def test_score_does_not_override_native_limits_or_rim_evidence(reason):
    runtime, image = setup()
    result = scored([310, 240], 95)
    if reason == "inferred_rim_overlap":
        result["candidates"][0]["visibility"] = reason
    else:
        runtime.run["context"]["limits"] = {"x": [10, 10], "y": [-4, -4]}
    record_view(runtime, image, result, usable=True)
    best = runtime.run["top_candidates"][0]
    assert best["accepted"] and not best["eligible"]
    assert best["eligibility_reason"] == reason


@pytest.mark.parametrize("score, verified", [(85, True), (59, False), (None, False)])
def test_final_check_reports_unconfirmed_without_pausing_or_discarding_rank(score, verified):
    from orchestrator.sample_search.scan_runtime import SearchEnd
    from orchestrator.sample_search.scan_survey import _verify

    runtime, image = setup()
    record_view(runtime, image, scored([320, 240], 90), usable=True)
    best = copy.deepcopy(runtime.run["top_candidates"][0])
    runtime.run["selection"] = {
        "candidate_id": best["id"],
        "candidate": best,
        "status": "verifying",
        "target_rotations": copy.deepcopy(best["position_rotations"]),
    }
    adapter = Adapter()
    adapter.position = image["position_rotations"]
    runtime.check = lambda: (adapter.stage(), {})
    warnings = []
    runtime.warn = lambda *args: warnings.append(args)
    result = (
        scored([320, 240], score) if score is not None else {"status": "no_match", "candidates": []}
    )
    with pytest.raises(SearchEnd) as end:
        _verify(runtime, (image, {}, True, result))
    assert end.value.status == "completed"
    assert runtime.run["result"]["status"] == (
        "survey_best_positioned" if verified else "survey_best_unconfirmed"
    )
    assert runtime.run["top_candidates"] == [best]
    assert runtime.run["selection"]["verification"]["confidence_score"] == score
    assert bool(warnings) is not verified
    assert not adapter.moves and not adapter.commands


def test_final_arrival_warning_retains_actual_pose_and_does_not_claim_centered():
    from orchestrator.sample_search.scan_runtime import SearchEnd
    from orchestrator.sample_search.scan_survey import _verify

    runtime, image = setup()
    record_view(runtime, image, scored([320, 240], 90), usable=True)
    best = copy.deepcopy(runtime.run["top_candidates"][0])
    runtime.run["selection"] = {
        "candidate_id": best["id"],
        "candidate": best,
        "status": "verifying",
        "target_rotations": copy.deepcopy(best["position_rotations"]),
    }
    adapter = Adapter()
    actual = copy.deepcopy(image)
    actual["position_rotations"]["x"] += 0.01
    adapter.position = actual["position_rotations"]
    runtime.check = lambda: (adapter.stage(), {})
    runtime.warn = lambda *args: None
    with pytest.raises(SearchEnd) as end:
        _verify(runtime, (actual, {}, True, scored([320, 240], 90)))
    assert end.value.status == "completed"
    selection = runtime.run["selection"]
    assert selection["status"] == "positioned_unconfirmed"
    assert not selection["arrival_within_tolerance"]
    assert selection["arrival_error_rotations"]["x"] == pytest.approx(0.01)
    assert runtime.run["result"]["position_rotations"] == actual["position_rotations"]
