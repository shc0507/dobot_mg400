"""Four inferred sides guide bounded exploration without proving full coverage."""

import copy
import json

import numpy as np
import pytest
from test_sample_search_coordinates import observation, xy_profile
from test_sample_search_scan_relaxed_planner import OPEN, edge, record_next, setup_plan

from orchestrator.sample_search.scan_frontier import boundary_summary, record_boundary
from orchestrator.sample_search.scan_planner import (
    create_plan,
    defer_tile,
    next_tile,
    summary,
    support_observation,
)

NORMALS = {"left": [-1, 0.08], "right": [1, -0.1], "top": [0.1, -1], "bottom": [-0.1, 1]}


@pytest.mark.parametrize("side", NORMALS)
@pytest.mark.parametrize("usable", [False, True])
def test_side_evidence_includes_transit_and_unusable_edge_views(side, usable):
    plan, source = setup_plan()
    assert record_boundary(plan, source, edge(0.6, NORMALS[side], usable=usable))
    result = boundary_summary(plan)
    assert result["boundary_sides"][side] == {
        "status": "inferred",
        "observations": 1,
        "latest_observation_id": source["id"],
    }
    assert side not in result["missing_boundary_sides"]
    assert len(result["missing_boundary_sides"]) == 3
    assert not result["four_sides_observed"]


def test_one_diagonal_view_does_not_count_as_two_sides():
    plan, source = setup_plan()
    record_boundary(plan, source, edge(0.4, [-1, -1]))
    assert (
        sum(row["observations"] for row in boundary_summary(plan)["boundary_sides"].values()) == 1
    )
    assert len(boundary_summary(plan)["missing_boundary_sides"]) == 3


def test_duplicate_capture_cannot_create_sides_or_recovery_revisions():
    plan, source = setup_plan()
    record_boundary(plan, source, edge(0.4))
    revision = plan["evidence_revision"]
    assert not record_boundary(plan, source, edge(0.4, [1, 0]))
    assert plan["evidence_revision"] == revision
    another = copy.deepcopy(source)
    another["id"] = "another-left-image"
    assert record_boundary(plan, another, edge(0.3))
    assert plan["evidence_revision"] == revision
    assert boundary_summary(plan)["boundary_sides"]["left"]["observations"] == 2


@pytest.mark.parametrize("normal", [[0, 0], [float("nan"), 1], [1], None, [True, 0]])
def test_invalid_edge_direction_does_not_invent_boundary_evidence(normal):
    plan, source = setup_plan()
    visible = edge()
    visible["edge"]["normal_px"] = normal
    assert not record_boundary(plan, source, visible)
    assert len(boundary_summary(plan)["missing_boundary_sides"]) == 4


def test_missing_edge_is_not_boundary_evidence_even_for_a_blank_view():
    plan, source = setup_plan()
    assert not record_boundary(plan, source, {"usable": False, "edge": None})
    assert plan["boundary_evidence"] == {}


def test_missing_directions_take_priority_after_an_observed_side():
    plan, source = setup_plan()
    _, seed = record_next(plan, source, edge(0.15, NORMALS["left"]))
    assert "left" not in summary(plan)["missing_boundary_sides"]
    assert next_tile(plan)["grid"] == [1, 0]
    _, right = record_next(plan, source, edge(0.15, NORMALS["right"]))
    assert right["id"] != seed["id"]
    assert next_tile(plan)["grid"] == [1, 1], "Seek the unseen bottom, not continue right"
    assert plan["active_boundary_direction"] == "bottom"


def test_image_direction_priority_respects_rotated_signed_calibration():
    source = observation("5x")
    source["position_rotations"].update(x=10, y=10)
    matrix = np.array([[-600, 800], [800, 600]])
    plan = create_plan(
        source, xy_profile("5x", matrix=matrix.tolist()), {"x": [0, 20], "y": [0, 20]}, step_px=100
    )
    record_next(plan, source, edge(0.15, NORMALS["left"]))
    target = next_tile(plan)["target_rotations"]
    raw_shift = -matrix @ [target[a] - source["position_rotations"][a] for a in ("x", "y")]
    assert raw_shift == pytest.approx([100, 0])


def test_native_limit_in_one_unknown_direction_does_not_block_another_direction():
    source = observation("5x")
    source["position_rotations"].update(x=10, y=10)
    plan = create_plan(
        source,
        xy_profile("5x", matrix=[[-1000, 0], [0, 1000]]),
        {"x": [9, 10.1001], "y": [9, 11]},
        step_px=100,
    )
    record_next(plan, source)
    assert record_next(plan, source)[0]["grid"] == [1, 0]
    assert next_tile(plan)["grid"] == [1, 1]
    assert "right" in summary(plan)["missing_boundary_sides"]
    assert any(gap["reason"] == "travel_limit" for gap in summary(plan)["gaps"])


def test_all_four_sides_preserve_ready_interior_work_and_do_not_claim_coverage():
    plan, source = setup_plan()
    record_next(plan, source)
    for side, normal in NORMALS.items():
        frame = copy.deepcopy(source)
        frame["id"] = side
        record_boundary(plan, frame, edge(0.4, normal))
    saved = json.loads(json.dumps(plan))
    state = summary(saved)
    assert state["four_sides_observed"] and state["missing_boundary_sides"] == []
    assert not state["coverage_complete"]
    assert state["ready"] == 4 and next_tile(saved) is not None


def test_empty_frontier_reconsiders_each_supported_deferred_field_only_once_per_evidence():
    plan, source = setup_plan()
    record_next(plan, source)
    expected = set(plan["pending"])
    for identifier in expected:
        defer_tile(plan, identifier, "interior_route_unavailable")
    attempted = []
    for _ in range(10):
        tile = next_tile(plan)
        if tile is None:
            break
        attempted.append(tile["id"])
        defer_tile(plan, tile["id"], "interior_route_unavailable")
    assert set(attempted) == expected and len(attempted) == len(expected)
    assert next_tile(json.loads(json.dumps(plan))) is None, "Resume cannot reset retry history"
    support_observation(plan, source, OPEN)
    assert next_tile(plan) is None, "The same image is not new supporting evidence"
    source["id"] = "newly-observed-top"
    record_boundary(plan, source, edge(0.4, NORMALS["top"]))
    assert next_tile(plan) is not None, "A genuinely new boundary side permits reconsideration"


def test_deferred_target_without_route_support_is_not_replayed():
    plan, source = setup_plan()
    record_next(plan, source)
    for identifier in list(plan["pending"]):
        plan["tiles"][identifier]["supported_by"] = []
        defer_tile(plan, identifier, "interior_route_unavailable")
    assert next_tile(plan) is None
    assert summary(plan)["status"] == "deferred_frontier"


def test_view_budget_does_not_reopen_deferred_work_and_keeps_unknown_sides_explicit():
    plan, source = setup_plan()
    plan["max_tiles"] = 1
    record_next(plan, source, edge(0.2, NORMALS["left"]))
    for identifier in list(plan["pending"]):
        defer_tile(plan, identifier, "interior_route_unavailable")
    assert next_tile(plan) is None
    state = summary(plan)
    assert state["status"] == "tile_budget"
    assert set(state["missing_boundary_sides"]) == {"right", "top", "bottom"}
    assert not state["coverage_complete"]


def test_legacy_plan_without_side_metadata_reports_unknown_sides():
    plan, _ = setup_plan()
    plan.pop("boundary_evidence")
    plan.pop("frontier_rechecks")
    assert len(summary(plan)["missing_boundary_sides"]) == 4
    assert next_tile(plan)["grid"] == [0, 0]
