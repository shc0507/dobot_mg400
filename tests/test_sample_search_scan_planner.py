"""Automatic coverage is bounded and does not turn inferred edges into absence."""

import copy
import json

import numpy as np
import pytest
from test_sample_search_coordinates import observation, xy_profile

from orchestrator.sample_search.scan_planner import (
    create_plan,
    next_tile,
    record_tile,
    revisit_tile,
    summary,
)


def setup(matrix=None, max_tiles=20, limits=None):
    profile = xy_profile("5x", matrix=matrix or [[-1000, 100], [50, 1000]])
    source = observation("5x")
    source["position_rotations"].update(x=10, y=10)
    plan = create_plan(
        source, profile, limits or {"x": [0, 20], "y": [0, 20]}, overlap=0.25, max_tiles=max_tiles
    )
    return plan, source


def record(plan, source, *, visibility=None, usable=True, match_status="no_match"):
    tile = next_tile(plan)
    source = copy.deepcopy(source)
    source.update(id="frame:" + tile["id"], position_rotations=tile["target_rotations"])
    record_tile(
        plan,
        tile["id"],
        source,
        visibility or {"classification": "opening", "boundaries": []},
        usable=usable,
        match_status=match_status,
    )
    return tile


def test_rotated_grid_preserves_calibrated_overlap_and_polygon():
    matrix = [[-600, 800], [800, 600]]
    plan, source = setup(matrix)
    tile = next_tile(plan)
    assert tile["grid"] == [0, 0]
    assert tile == next_tile(plan), "Reservation must not skip uncaptured fields"
    corners = np.array([[p[a] for a in ("x", "y")] for p in tile["footprint"]])
    edges = corners[1:] - corners[:-1]
    image_edges = edges @ np.array(matrix).T
    assert image_edges == pytest.approx(np.array([[-640, 0], [0, -480], [640, 0]]), abs=1e-9)
    assert np.array(plan["basis_rotations"]) @ np.array(matrix).T == pytest.approx(
        np.array([[-480, 0], [0, -360]]), abs=1e-9
    )
    record(plan, source)
    assert {tuple(t["grid"]) for t in plan["tiles"].values()} >= {(1, 0), (-1, 0), (0, 1), (0, -1)}


def test_default_pixel_grid_uses_both_signed_calibration_axes():
    matrix = [[-600, 800], [800, 600]]
    profile = xy_profile("5x", matrix=matrix)
    source = observation("5x")
    source["position_rotations"].update(x=10, y=10)
    plan = create_plan(source, profile, {"x": [0, 20], "y": [0, 20]})
    assert plan["step_px"] == 200
    assert plan["grid_step_px"] == [200, 200]
    assert plan["overlap"] is None
    assert np.array(plan["basis_rotations"]) @ np.array(matrix).T == pytest.approx(
        np.array([[-200, 0], [0, -200]]), abs=1e-9
    )
    assert summary(plan)["step_px"] == 200


def test_explicit_pixel_step_is_not_silently_capped():
    profile, source = xy_profile("5x"), observation("5x")
    source["position_rotations"].update(x=10, y=10)
    with pytest.raises(ValueError, match="half the raw image"):
        create_plan(source, profile, {"x": [0, 20], "y": [0, 20]}, step_px=241)
    plan = create_plan(source, profile, {"x": [0, 20], "y": [0, 20]}, step_px=240)
    assert plan["grid_step_px"] == [240, 240]


def test_legacy_plan_keeps_saved_overlap_grid_on_restore():
    plan, _ = setup()
    plan.pop("step_px")
    plan.pop("grid_step_px")
    saved_basis = copy.deepcopy(plan["basis_rotations"])
    restored = json.loads(json.dumps(plan))
    next_tile(restored)
    assert restored["basis_rotations"] == saved_basis
    assert summary(restored)["overlap"] == 0.25
    assert summary(restored)["step_px"] is None


def test_serialized_checkpoint_keeps_pending_target_and_complete_history():
    plan, source = setup()
    record(plan, source)
    tile = next_tile(plan)
    restored = json.loads(json.dumps(plan, allow_nan=False))
    assert next_tile(restored) == tile
    assert summary(restored) == summary(plan)


def test_budget_keeps_unvisited_positions_and_cannot_report_not_found():
    plan, source = setup(max_tiles=2)
    record(plan, source)
    record(plan, source)
    assert next_tile(plan) is None
    state = summary(plan)
    assert state["status"] == "tile_budget"
    assert state["visited"] == 2 and state["pending"] > 0
    assert not state["coverage_complete"]


def test_native_limits_leave_explicit_gaps_without_clamping_targets():
    plan, source = setup(limits={"x": [9.99, 10.01], "y": [9.99, 10.01]})
    record(plan, source)
    assert next_tile(plan) is None
    state = summary(plan)
    assert state["status"] == "frontier_exhausted"
    assert state["visited"] == 1
    assert state["unresolved"] == 4
    assert {g["reason"] for g in state["gaps"]} == {"travel_limit"}
    assert not state["coverage_complete"]


@pytest.mark.parametrize("match_status", ["no_match", "ambiguous", "unusable"])
def test_unknown_view_and_failed_match_do_not_prune_frontier(match_status):
    plan, source = setup()
    record(plan, source, visibility={"classification": "uncertain"}, match_status=match_status)
    assert len(plan["pending"]) == 4
    assert not plan["boundaries"]
    assert summary(plan)["unresolved"] == 1


def test_unusable_image_retains_a_gap():
    plan, source = setup()
    record(plan, source, usable=False)
    assert summary(plan)["usable"] == 0
    assert summary(plan)["gaps"][0]["reason"] == "unusable_image"


def test_revisit_usable_initial_view_opens_frontier_and_preserves_prior_gap():
    plan, source = setup()
    first = record(plan, source, visibility={"classification": "uncertain"}, usable=False)
    first = plan["tiles"][first["id"]]
    assert not plan["pending"] and summary(plan)["deferred"] == 4
    current = copy.deepcopy(source)
    current.update(id="fresh-usable", position_rotations=first["position_rotations"])
    revisit_tile(plan, first["id"], current, {"classification": "opening"}, usable=True)
    result = summary(plan)
    assert result["visited"] == result["usable"] == 1
    assert result["pending"] == 4 and result["deferred"] == 0
    tile = plan["tiles"][first["id"]]
    assert tile["observation_id"] == "fresh-usable"
    assert tile["history"][0]["observation_id"] == "frame:0,0"
    assert tile["history"][0]["gap"]["reason"] == "unusable_image"
    assert "view:" + first["id"] not in plan["gaps"]
    assert not result["coverage_complete"]
    current["id"] = "frame:0,0"
    with pytest.raises(ValueError, match="new captured image"):
        revisit_tile(plan, first["id"], current, {"classification": "opening"}, usable=True)


@pytest.mark.parametrize("change", ["position", "identity", "setup", "reserved"])
def test_revisit_invalid_capture_keeps_checkpoint_unchanged(change):
    plan, source = setup()
    first = record(plan, source)
    first = plan["tiles"][first["id"]]
    current = copy.deepcopy(source)
    current.update(id="new-view", position_rotations=copy.deepcopy(first["position_rotations"]))
    if change == "position":
        current["position_rotations"]["x"] += 0.01
    elif change == "identity":
        current["id"] = first["observation_id"]
    elif change == "setup":
        current["bindings"]["camera_session"] = "changed"
    else:
        next_tile(plan)
    original = copy.deepcopy(plan)
    with pytest.raises(ValueError):
        revisit_tile(plan, first["id"], current, {"classification": "opening"}, usable=True)
    assert plan == original


def test_revisit_uses_recorded_native_encoder_tolerance():
    plan, source = setup()
    first = record(plan, source, visibility={"classification": "uncertain"}, usable=False)
    current = copy.deepcopy(source)
    current.update(id="settled-view", position_rotations=copy.deepcopy(first["target_rotations"]))
    current["position_rotations"]["x"] += 3 / 4096
    with pytest.raises(ValueError, match="Return to the recorded field"):
        revisit_tile(plan, first["id"], current, {"classification": "opening"}, usable=True)
    current["stage_after"] = {
        "motors": [{"id": motor, "tolerance": 4 / 4096} for motor in ("top", "bottom", "insert")]
    }
    revisit_tile(plan, first["id"], current, {"classification": "opening"}, usable=True)
    assert summary(plan)["usable"] == 1 and summary(plan)["pending"] == 4


def test_boundary_needs_distinct_overlapping_positions_and_remains_inferred():
    plan, source = setup([[-1000, 0], [0, 1000]])
    first = next_tile(plan)
    edge = {"endpoints": [[600, 0], [600, 480]], "normal_px": [1, 0]}
    record(plan, source, visibility={"classification": "rim_candidate", "boundaries": [edge]})
    assert plan["boundaries"][0]["support"] == 1
    # Move along the boundary to a view overlapping by 25%. Feature pixels shift
    # vertically, while the vertical boundary remains at image X=600.
    tile_id = "0,1"
    plan["current"] = tile_id
    target = plan["tiles"][tile_id]["target_rotations"]
    second = copy.deepcopy(source)
    second.update(id="frame-2", position_rotations=target)
    record_tile(
        plan,
        tile_id,
        second,
        {"classification": "rim_candidate", "boundaries": [edge]},
        usable=True,
    )
    assert plan["boundaries"][0]["support"] == 2
    assert plan["boundaries"][0]["evidence"] == "inferred_rim"
    assert not summary(plan)["coverage_complete"]
    assert first["target_rotations"]["insert"] == target["insert"]


def test_same_view_cannot_confirm_boundary_by_repeated_capture():
    from orchestrator.sample_search.scan_planner import _boundary

    plan, source = setup([[-1000, 0], [0, 1000]])
    edge = {"endpoints": [[600, 0], [600, 480]], "normal_px": [1, 0]}
    _boundary(plan, edge, source)
    second = {**source, "id": "different-frame-same-position"}
    _boundary(plan, edge, second)
    assert len(plan["boundaries"]) == 1 and plan["boundaries"][0]["support"] == 1


def test_nonoverlapping_edges_do_not_confirm_one_boundary():
    from orchestrator.sample_search.scan_planner import _boundary

    plan, source = setup([[-1000, 0], [0, 1000]])
    edge = {"endpoints": [[600, 0], [600, 480]], "normal_px": [1, 0]}
    _boundary(plan, edge, source)
    second = copy.deepcopy(source)
    second.update(id="far-away")
    second["position_rotations"]["y"] += 5
    _boundary(plan, edge, second)
    assert len(plan["boundaries"]) == 2
    assert all(b["support"] == 1 for b in plan["boundaries"])


@pytest.mark.parametrize(
    "field,value", [("overlap", 0), ("overlap", 0.95), ("max_tiles", True), ("max_tiles", 1001)]
)
def test_rejects_invalid_bounds_and_budgets(field, value):
    profile = xy_profile("5x")
    with pytest.raises(ValueError):
        create_plan(observation("5x"), profile, {"x": [0, 20], "y": [-10, 10]}, **{field: value})


def test_record_rejects_changed_image_setup_without_advancing():
    plan, source = setup()
    tile = next_tile(plan)
    source["bindings"]["camera_session"] = "restarted"
    with pytest.raises(ValueError, match="image setup"):
        record_tile(plan, tile["id"], source, {"classification": "opening"}, usable=True)
    assert plan["current"] == tile["id"]
    assert summary(plan)["visited"] == 0


def test_reused_capture_identity_does_not_advance_search():
    plan, source = setup()
    first = record(plan, source)
    tile = next_tile(plan)
    source["id"] = "frame:" + first["id"]
    with pytest.raises(ValueError, match="new captured image identity"):
        record_tile(plan, tile["id"], source, {"classification": "opening"}, usable=True)
    assert summary(plan)["visited"] == 1


def test_confirmed_geometry_prunes_only_wholly_outside_fields_as_gaps():
    plan, source = setup([[-1000, 0], [0, 1000]])
    record(plan, source)
    # A world-space vertical edge at X=10.1 with outward side +X.
    plan["boundaries"] = [
        {
            "normal": [1, 0],
            "offset": 10.1,
            "interval": [9, 11],
            "uncertainty": 0.01,
            "support": 2,
            "evidence": "inferred_rim",
        }
    ]
    # The right neighbor spans X=10.16..10.80, entirely beyond that band.
    next_tile(plan, {"x": 10.48, "y": 10})
    assert plan["tiles"]["1,0"]["status"] == "deferred"
    assert plan["gaps"]["1,0"]["reason"] == "inferred_rim"
    assert not summary(plan)["coverage_complete"]


def test_one_view_rim_candidate_does_not_prune_neighbors():
    plan, source = setup([[-1000, 0], [0, 1000]])
    record(plan, source)
    plan["boundaries"] = [
        {
            "normal": [1, 0],
            "offset": 10.1,
            "interval": [9, 11],
            "uncertainty": 0.01,
            "support": 1,
            "evidence": "inferred_rim",
        }
    ]
    assert next_tile(plan, {"x": 10.48, "y": 10})["id"] == "1,0"


def test_local_boundary_does_not_extend_as_an_infinite_straight_rim():
    plan, source = setup([[-1000, 0], [0, 1000]])
    record(plan, source)
    plan["boundaries"] = [
        {
            "normal": [1, 0],
            "offset": 10.1,
            "interval": [1, 2],
            "uncertainty": 0.01,
            "support": 2,
            "evidence": "inferred_rim",
        }
    ]
    assert next_tile(plan, {"x": 10.48, "y": 10})["id"] == "1,0"


def test_curved_rim_preserves_polyline_and_never_prunes_by_its_chord():
    from orchestrator.sample_search.scan_planner import _boundary

    plan, source = setup([[-1000, 0], [0, 1000]])
    curve = {
        "endpoints": [[420, 0], [420, 480]],
        "polyline_px": [[420, 0], [620, 240], [420, 480]],
        "normal_px": [1, 0],
        "prunable": False,
    }
    _boundary(plan, curve, source)
    assert plan["boundaries"][0]["polyline_rotations"]
    assert plan["boundaries"][0]["prunable"] is False
    record(plan, source)
    # Even repeated support does not convert a curved trace into a half-plane.
    plan["boundaries"][0]["support"] = 10
    assert next_tile(plan, {"x": 10.48, "y": 10})["id"] == "1,0"
    assert not summary(plan)["coverage_complete"]


def test_blank_edge_defers_outward_neighbors_but_keeps_other_frontiers():
    plan, source = setup([[-1000, 0], [0, 1000]])
    record(plan, source)
    edge = next_tile(plan, {"x": 10.48, "y": 10})
    assert edge["id"] == "1,0"
    observation = copy.deepcopy(source)
    observation.update(id="blank-edge", position_rotations=edge["target_rotations"])
    record_tile(
        plan,
        edge["id"],
        observation,
        {"classification": "uncertain", "boundaries": [], "usable": False},
        usable=False,
        match_status="unusable",
    )
    assert set(plan["pending"]) == {"-1,0", "0,1", "0,-1"}
    assert plan["gaps"]["2,0"]["reason"] == "deferred_visibility"
    assert summary(plan)["deferred"] == 3
    assert next_tile(plan)["id"] != "2,0"
    assert not summary(plan)["coverage_complete"]


def test_usable_neighbor_can_reopen_deferred_frontier_without_erasing_old_gap():
    plan, source = setup([[-1000, 0], [0, 1000]])
    record(plan, source)
    plan["current"] = "1,0"
    blank = {
        **source,
        "id": "blank",
        "position_rotations": plan["tiles"]["1,0"]["target_rotations"],
    }
    record_tile(plan, "1,0", blank, {"classification": "uncertain"}, usable=False)
    assert "1,1" in plan["gaps"]
    plan["current"] = "0,1"
    good = {**source, "id": "clear", "position_rotations": plan["tiles"]["0,1"]["target_rotations"]}
    record_tile(plan, "0,1", good, {"classification": "opening"}, usable=True)
    assert "1,1" in plan["pending"] and "1,1" not in plan["gaps"]
    assert plan["gaps"]["view:1,0"]["reason"] == "unusable_image"


def test_circular_opening_larger_than_one_field_keeps_both_sides_after_first_blank():
    plan, source = setup([[-1000, 0], [0, 1000]], max_tiles=100)
    last = plan["origin"]
    good, blank = [], []
    while (tile := next_tile(plan, last)) is not None:
        last = tile["target_rotations"]
        inside = np.hypot(last["x"] - 10, last["y"] - 10) < 0.65
        view = {**source, "id": "frame-" + tile["id"], "position_rotations": last}
        record_tile(
            plan,
            tile["id"],
            view,
            {"classification": "opening" if inside else "uncertain"},
            usable=bool(inside),
            match_status="no_match" if inside else "unusable",
        )
        (good if inside else blank).append(tile["grid"])
    assert blank and len(good) > 1
    assert any(x < 0 for x, _ in good) and any(x > 0 for x, _ in good)
    assert any(y < 0 for _, y in good) and any(y > 0 for _, y in good)
    result = summary(plan)
    assert result["deferred"] > 0 and result["status"] == "deferred_frontier"
    assert not result["coverage_complete"]
