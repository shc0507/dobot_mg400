"""Exhausted inferred exploration does not claim complete physical chip coverage."""

import copy
import json

import pytest

from orchestrator.sample_search.scan_coverage import survey_coverage


def plan():
    return {
        "mapping": [[-1000, 100], [50, 1000]],
        "dimensions": [640, 480],
        "grid_step_px": [200, 200],
        "max_tiles": 100,
        "current": None,
        "pending": [],
        "tiles": {
            "0,0": {
                "id": "0,0",
                "grid": [0, 0],
                "status": "visited",
                "usable": True,
                "match_status": "no_match",
                "target_rotations": {"x": 10, "y": 10},
                "position_rotations": {"x": 10, "y": 10},
            }
        },
        "gaps": {},
        "boundary_evidence": {
            side: {"observation_ids": [side], "latest_observation_id": side}
            for side in ("left", "right", "top", "bottom")
        },
    }


def test_finished_exploration_is_pure_json_evidence_without_physical_coverage_claim():
    value = plan()
    before = copy.deepcopy(value)
    result = survey_coverage(value)
    assert result["survey_complete"]
    assert result["survey_status"] == "survey_complete"
    assert result["survey_missing_sides"] == []
    assert result["survey_unresolved_reasons"] == {}
    assert "coverage_complete" not in result
    assert value == before
    assert json.loads(json.dumps(result, allow_nan=False)) == result


@pytest.mark.parametrize("status", ["matched", "ambiguous", "low_confidence", "no_match"])
def test_usable_uncertain_view_was_compared_even_without_a_match(status):
    value = plan()
    value["tiles"]["0,0"]["match_status"] = status
    value["gaps"]["view:0,0"] = {"grid": [0, 0], "reason": "uncertain_visibility"}
    result = survey_coverage(value)
    assert result["survey_complete"]
    assert result["survey_gap_counts"]["usable_uncertain"] == 1
    assert value["gaps"], "Physical uncertainty stays in the original plan."


@pytest.mark.parametrize(
    "reason", ["detected_dark_edge", "inferred_edge_direction", "inferred_rim"]
)
def test_boundary_only_deferred_destination_can_finish_inferred_exploration(reason):
    value = plan()
    value["tiles"]["1,0"] = {"id": "1,0", "grid": [1, 0], "status": "deferred"}
    value["gaps"]["1,0"] = {"grid": [1, 0], "reason": reason}
    result = survey_coverage(value)
    assert result["survey_complete"]
    assert result["survey_gap_counts"]["boundary_excluded"] == 1
    assert result["survey_gap_counts"]["unresolved"] == 0


@pytest.mark.parametrize(
    "reason",
    ["interior_route_unavailable", "deferred_visibility", "travel_limit", "unknown_gap"],
)
def test_unobserved_or_unreachable_area_remains_unresolved(reason):
    value = plan()
    value["gaps"]["1,0"] = {"grid": [1, 0], "reason": reason}
    result = survey_coverage(value)
    assert not result["survey_complete"]
    assert result["survey_status"] == "unresolved_areas"
    assert result["survey_unresolved_reasons"] == {reason: 1}


def test_interior_unusable_image_remains_unresolved_with_all_sides_observed():
    value = plan()
    value["tiles"]["1,0"] = {"id": "1,0", "status": "visited", "usable": False}
    value["gaps"]["view:1,0"] = {"reason": "unusable_image"}
    result = survey_coverage(value)
    assert not result["survey_complete"]
    assert result["survey_unresolved_reasons"] == {"unusable_image": 1}


@pytest.mark.parametrize("status", ["deferred", "visited"])
def test_missing_gap_record_does_not_hide_unsearched_tile(status):
    value = plan()
    value["tiles"]["1,0"] = {"id": "1,0", "status": status, "usable": True}
    result = survey_coverage(value)
    assert not result["survey_complete"]
    assert result["survey_gap_counts"]["unresolved"] == 1


@pytest.mark.parametrize("pending", ["queue", "status", "current"])
def test_four_edges_never_hide_remaining_work(pending):
    value = plan()
    if pending == "queue":
        value["pending"] = ["1,0"]
    elif pending == "status":
        value["tiles"]["1,0"] = {"id": "1,0", "status": "pending"}
    else:
        value["current"] = "1,0"
    result = survey_coverage(value)
    assert not result["survey_complete"]
    assert result["survey_status"] == "searching"


def test_exhausted_view_budget_cannot_be_reported_as_finished_survey():
    value = plan()
    value["max_tiles"] = 1
    result = survey_coverage(value)
    assert not result["survey_complete"]
    assert result["survey_status"] == "view_budget"


def test_missing_historical_edge_evidence_stays_unknown():
    value = plan()
    value.pop("boundary_evidence")
    result = survey_coverage(value)
    assert not result["survey_complete"]
    assert set(result["survey_missing_sides"]) == {"left", "right", "top", "bottom"}
    assert result["survey_status"] == "edges_missing"


def test_arrival_warning_can_be_covered_by_measured_view_with_rotated_mapping():
    value = plan()
    # The actual view is displaced by (14, 140) raw pixels from the target.
    # The 200 x 200 grid cell still fits inside the 640 x 480 capture.
    value["tiles"]["0,0"]["position_rotations"]["y"] = 9.86
    value["gaps"]["arrival:0,0"] = {"reason": "stage_target_mismatch"}
    result = survey_coverage(value)
    assert result["survey_complete"]
    assert result["survey_gap_counts"]["arrival_covered"] == 1
    assert value["gaps"], "Keep the original arrival warning as evidence."


def test_overlapping_arrival_view_does_not_cover_a_missing_part_of_grid_cell():
    value = plan()
    value["tiles"]["0,0"]["position_rotations"].update(x=9.8, y=9.8)
    value["gaps"]["arrival:0,0"] = {"reason": "stage_target_mismatch"}
    result = survey_coverage(value)
    assert not result["survey_complete"]
    assert result["survey_unresolved_reasons"] == {"stage_target_mismatch": 1}


@pytest.mark.parametrize("missing", ["mapping", "dimensions", "grid_step_px"])
def test_arrival_warning_without_mapping_evidence_remains_unresolved(missing):
    value = plan()
    value.pop(missing)
    value["gaps"]["arrival:0,0"] = {"reason": "stage_target_mismatch"}
    result = survey_coverage(value)
    assert not result["survey_complete"]
    assert result["survey_gap_counts"]["arrival_covered"] == 0


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), True])
def test_nonfinite_or_boolean_arrival_geometry_cannot_resolve_a_gap(invalid):
    value = plan()
    value["grid_step_px"][0] = invalid
    value["gaps"]["arrival:0,0"] = {"reason": "stage_target_mismatch"}
    assert not survey_coverage(value)["survey_complete"]


def test_empty_plan_cannot_finish_exploration():
    result = survey_coverage(None)
    assert not result["survey_complete"]
    assert result["survey_status"] == "no_compared_views"
