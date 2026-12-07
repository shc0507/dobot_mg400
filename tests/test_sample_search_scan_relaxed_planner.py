"""Direction-aware edges and bounded frontier recovery retain unsearched areas."""

import copy
import json

import numpy as np
import pytest
from test_sample_search_coordinates import observation, xy_profile

from orchestrator.sample_search.scan_edge_policy import decision, overlap
from orchestrator.sample_search.scan_frontier import record_boundary
from orchestrator.sample_search.scan_planner import (
    create_plan,
    defer_tile,
    next_tile,
    record_tile,
    summary,
    support_observation,
)


def edge(fraction=0.12, normal=(-1, 0), *, usable=True):
    return {
        "usable": usable,
        "classification": "uncertain",
        "boundaries": [],
        "edge": {"detected": True, "normal_px": list(normal), "dark_fraction": fraction},
    }


def evaluate(visible, travel, *, mapping=None, prior=None, latched=False):
    mapping = np.array(mapping if mapping is not None else [[1000, 0], [0, 1000]])
    origin = np.array([10.0, 10.0])
    measured = origin - np.linalg.solve(mapping, travel)
    previous = {"position_rotations": dict(zip(("x", "y"), origin, strict=True))}
    if prior is not None:
        previous["edge"] = prior["edge"]
    return decision(
        visible,
        dict(zip(("x", "y"), measured, strict=True)),
        previous,
        mapping,
        latched=latched,
    )


@pytest.mark.parametrize("dy", [-200, 200])
@pytest.mark.parametrize("normal", [(-0.99633, 0.08557), (0.99503, -0.09958), (-1, 0.004)])
@pytest.mark.parametrize("mapping", [[[1000, 0], [0, 1000]], [[-600, 800], [800, 600]]])
def test_actual_thin_tilted_side_edges_keep_tangential_travel(dy, normal, mapping):
    result = evaluate(edge(0.16, normal), [0, dy], mapping=mapping)
    assert result["action"] == "continue"
    assert result["reason"] == "side_edge"
    assert result["travel_px"] == pytest.approx([0, dy])


@pytest.mark.parametrize("travel", [[-200, 0], [0, 200], [200, 0]])
def test_thin_band_alone_does_not_abandon_an_otherwise_usable_view(travel):
    assert evaluate(edge(0.102), travel)["action"] == "continue"


def test_broad_intrusion_turns_outward_but_preserves_tangent_and_inward_travel():
    visible = edge(0.4)
    assert evaluate(visible, [-200, 0])["reason"] == "outward_dark_intrusion"
    assert evaluate(visible, [200, 0])["action"] == "continue"
    assert evaluate(visible, [0, 200])["action"] == "continue"
    assert evaluate(visible, [-4, 0])["action"] == "continue", "Ignore encoder-sized jitter"


@pytest.mark.parametrize("travel", [[-200, 0], [0, 200], [200, 0]])
def test_dominant_unusable_exterior_turns_back_even_without_outward_heading(travel):
    result = evaluate(edge(0.627, usable=False), travel)
    assert result["action"] == "turnback" and result["reason"] == "dominant_dark_view"


def test_dark_growth_requires_consistent_edge_identity_and_outward_heading():
    assert evaluate(edge(0.23), [-200, 0], prior=edge(0.15))["action"] == "turnback"
    assert evaluate(edge(0.23), [0, 200], prior=edge(0.15))["action"] == "continue"
    opposite = edge(0.15, (1, 0))
    assert evaluate(edge(0.23), [-200, 0], prior=opposite)["action"] == "continue"


def test_hysteresis_lowers_outward_threshold_without_forcing_inward_turnback():
    assert evaluate(edge(0.30), [-200, 0])["action"] == "continue"
    assert evaluate(edge(0.30), [-200, 0], latched=True)["action"] == "turnback"
    assert evaluate(edge(0.24), [-200, 0], latched=True)["action"] == "continue"
    assert evaluate(edge(0.40), [200, 0], latched=True)["action"] == "continue"


def test_missing_edge_and_blank_quality_are_not_fabricated_boundary_evidence():
    assert evaluate({"usable": False, "edge": None}, [0, 200]) == {
        "action": "continue",
        "reason": "no_dark_edge",
    }


def test_overlap_uses_both_calibrated_raw_axes_including_rotated_camera():
    mapping = np.array([[-600, 800], [800, 600]])
    before = {"x": 10, "y": 10}
    for pixels, expected in (([319, 239], True), ([321, 0], False), ([0, 241], False)):
        delta = np.linalg.solve(mapping, pixels)
        after = {"x": 10 + delta[0], "y": 10 + delta[1]}
        assert overlap(before, after, mapping, [640, 480]) is expected


def setup_plan():
    source = observation("5x")
    source["position_rotations"].update(x=10, y=10)
    profile = xy_profile("5x", matrix=[[-1000, 0], [0, 1000]])
    plan = create_plan(source, profile, {"x": [0, 20], "y": [0, 20]}, step_px=100)
    return plan, source


OPEN = {"usable": True, "classification": "opening", "boundaries": [], "edge": None}


def record_next(plan, source, visibility=None):
    tile = next_tile(plan)
    frame = copy.deepcopy(source)
    frame.update(id="frame:" + tile["id"], position_rotations=tile["target_rotations"])
    record_tile(plan, tile["id"], frame, visibility or OPEN, usable=True)
    return tile, frame


def test_same_pose_captures_and_encoder_jitter_do_not_reopen_deferred_frontier():
    plan, source = setup_plan()
    _, seed = record_next(plan, source)
    support_observation(plan, seed, OPEN)
    defer_tile(plan, "1,0", "interior_route_unavailable")
    revision = plan["evidence_revision"]
    for index in range(10):
        frame = copy.deepcopy(seed)
        frame["id"] = f"jitter:{index}"
        frame["position_rotations"]["x"] += (-1) ** index * 5 / 4096
        support_observation(plan, frame, OPEN)
    assert plan["evidence_revision"] == revision
    assert plan["tiles"]["1,0"]["status"] == "deferred"
    assert "1,0" not in plan["pending"]


def test_new_spatial_evidence_grants_one_retry_then_needs_further_evidence():
    plan, source = setup_plan()
    _, seed = record_next(plan, source)
    support_observation(plan, seed, OPEN)
    plan["edge_avoidance"] = [
        {
            "position_rotations": seed["position_rotations"],
            **edge(0.5, (1, 0)),
            "decision": {"action": "turnback"},
        }
    ]
    defer_tile(plan, "1,0", "inferred_edge_direction")
    frame = copy.deepcopy(seed)
    frame["id"] = "new-position"
    frame["position_rotations"]["x"] += 0.03
    support_observation(plan, frame, OPEN)
    assert plan["tiles"]["1,0"]["status"] == "pending"
    assert next_tile(plan)["id"] == "1,0"
    assert "retry_revision" not in plan["tiles"]["1,0"]
    defer_tile(plan, "1,0", "detected_dark_edge")
    assert "retry_revision" not in plan["tiles"]["1,0"]
    frame["id"] = "same-new-position"
    support_observation(plan, frame, OPEN)
    assert plan["tiles"]["1,0"]["status"] == "deferred"
    assert len(plan["tiles"]["1,0"]["deferral_history"]) == 1


def test_verified_connectivity_change_can_reopen_without_new_spatial_coverage():
    plan, source = setup_plan()
    _, seed = record_next(plan, source)
    support_observation(plan, seed, OPEN)
    defer_tile(plan, "1,0", "interior_route_unavailable")
    support_observation(plan, seed, OPEN, connectivity=True)
    assert plan["tiles"]["1,0"]["status"] == "pending"
    defer_tile(plan, "1,0", "interior_route_unavailable")
    support_observation(plan, seed, OPEN)
    assert plan["tiles"]["1,0"]["status"] == "deferred"


def test_unusable_or_distant_evidence_does_not_reopen_a_frontier():
    plan, source = setup_plan()
    _, seed = record_next(plan, source)
    support_observation(plan, seed, OPEN)
    defer_tile(plan, "1,0", "interior_route_unavailable")
    frame = copy.deepcopy(seed)
    frame["id"] = "not-supporting"
    frame["position_rotations"]["x"] += 0.03
    support_observation(plan, frame, {"usable": False})
    assert plan["tiles"]["1,0"]["status"] == "deferred"
    frame["position_rotations"]["x"] += 1
    support_observation(plan, frame, OPEN)
    assert plan["tiles"]["1,0"]["status"] == "deferred"


def test_row_traversal_continues_then_reverses_on_the_adjacent_row_after_restore():
    plan, source = setup_plan()
    assert record_next(plan, source)[0]["grid"] == [0, 0]
    # Once directional discovery is done, continue the existing row coverage.
    for index, normal in enumerate(([-1, 0], [1, 0], [0, -1], [0, 1])):
        frame = copy.deepcopy(source)
        frame["id"] = f"boundary:{index}"
        record_boundary(plan, frame, edge(0.4, normal))
    assert record_next(plan, source)[0]["grid"] == [1, 0]
    assert record_next(plan, source)[0]["grid"] == [2, 0]
    defer_tile(plan, "3,0", "detected_dark_edge")
    restored = json.loads(json.dumps(plan))
    adjacent, _ = record_next(restored, source)
    assert adjacent["grid"][0] == 2 and abs(adjacent["grid"][1]) == 1
    assert restored["row_direction"] == -1
    following = next_tile(restored)
    assert following["grid"] == [1, adjacent["grid"][1]]


def test_seed_side_edge_does_not_preemptively_exclude_the_neighboring_field():
    plan, source = setup_plan()
    _, seed = record_next(plan, source)
    plan["edge_avoidance"] = [{"position_rotations": seed["position_rotations"], **edge()}]
    defer_tile(plan, "1,0", "interior_route_unavailable")
    for identifier in ("0,1", "0,-1"):
        defer_tile(plan, identifier, "interior_route_unavailable")
    assert next_tile(plan)["id"] == "-1,0"


def test_deferred_frontier_remains_explicit_and_never_counts_as_complete_search():
    plan, source = setup_plan()
    record_next(plan, source)
    for identifier in list(plan["pending"]):
        defer_tile(plan, identifier, "detected_dark_edge")
    state = summary(plan)
    assert state["status"] == "deferred_frontier"
    assert state["searched"] == 1 and state["ready"] == 0
    assert state["deferred"] == 4 and state["boundary_excluded"] == 4
    assert state["coverage_complete"] is False


def test_unusable_capture_is_visited_but_not_reported_as_searched():
    plan, source = setup_plan()
    tile = next_tile(plan)
    record_tile(
        plan,
        tile["id"],
        source,
        {"usable": False, "classification": "uncertain", "boundaries": []},
        usable=False,
        match_status="unusable",
    )
    state = summary(plan)
    assert state["visited"] == 1 and state["searched"] == 0
    assert state["deferred"] == 4 and not state["coverage_complete"]
