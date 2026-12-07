"""Latest accepted encoder/image anchors must not be confused with historical nodes."""

import copy

import numpy as np
import pytest
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import candidate, no_match, start, start_legacy, visible, wait
from test_sample_search_scan import scan as scan
from test_sample_search_scan_navigation import exterior
from test_sample_search_scan_recovery import self_match

from orchestrator.sample_search.scan_navigation import ScanNavigation


@pytest.mark.parametrize("axes", [{"x": 1}, {"y": -1}, {"x": 1, "y": -1}])
@pytest.mark.parametrize("resume", [False, True])
def test_accepted_return_anchor_survives_fresh_read_beyond_historical_tolerance(
    scan, monkeypatch, axes, resume
):
    manager, _, adapter, _ = scan
    exterior(scan)
    move, route = adapter.move, ScanNavigation.route_to
    evidence = {}

    def moved(*args, **kwargs):
        value = move(*args, **kwargs)
        if len(adapter.moves) == 3:
            for axis, sign in axes.items():
                adapter.position[axis] += sign * 3 / 4096
            if resume:
                manager.pause("page", manager.current["id"])
        return value

    def later_read():
        state = manager.current["navigation"]
        evidence["node_id"] = state["current"]
        evidence["historical"] = copy.deepcopy(state["nodes"][state["current"]])
        evidence["accepted"] = copy.deepcopy(state["anchor"])
        for axis, sign in axes.items():
            adapter.position[axis] += sign * 2 / 4096
        evidence["fresh"] = dict(adapter.position)

    def routed(navigation, tile):
        if (
            not resume
            and not evidence
            and any(row["code"] == "edge_returned" for row in navigation.run["log"])
        ):
            later_read()
        return route(navigation, tile)

    def match(reference, image, lens, *args, **kwargs):
        return (
            self_match(manager, adapter, lens) if reference.name != "reference.png" else no_match()
        )

    adapter.move, manager.matcher = moved, match
    monkeypatch.setattr(ScanNavigation, "route_to", routed)
    run = wait(manager, start(scan, max_tiles=12, step_px=60))
    if resume:
        assert run["status"] == "paused", run["message"]
        later_read()
        manager.resume("page", run["id"])
        run = wait(manager, manager.active)
    assert evidence and run["status"] == "incomplete", run["message"]
    saved = manager.records.load(run["id"])
    assert saved["navigation"]["nodes"][evidence["node_id"]] == evidence["historical"]
    assert len(adapter.commands) == 1 and len(adapter.moves) > 3
    diagnostics = [
        row
        for row in run["log"]
        if row["code"] in {"route_anchor_historical_difference", "route_anchor_reanchored"}
    ]
    assert diagnostics
    comparison = diagnostics[0]["details"]["historical_comparison"]
    assert all(comparison["axes"][axis]["error_counts"] == 5 for axis in axes)
    assert all(not comparison["axes"][axis]["within_tolerance"] for axis in axes)
    if not resume:
        accepted = diagnostics[0]["details"]["accepted_comparison"]
        assert all(accepted["axes"][axis]["error_counts"] == 2 for axis in axes)
    assert not adapter.stops


def test_within_run_context_anchor_variation_gets_one_read_only_recheck(scan, monkeypatch):
    manager, _, adapter, _ = scan
    route, calls, captures = ScanNavigation.route_to, [], []
    capture = adapter.capture

    def captured(*args, **kwargs):
        value = capture(*args, **kwargs)
        captures.append((len(adapter.moves), value["id"]))
        return value

    def routed(navigation, tile):
        if not calls:
            calls.append(True)
            state = navigation.state()
            state["anchor"]["position_rotations"]["x"] -= 3 / 4096
            navigation.runtime.update(navigation=state)
            adapter.position["x"] += 3 / 4096
        return route(navigation, tile)

    adapter.capture = captured
    monkeypatch.setattr(ScanNavigation, "route_to", routed)
    run = wait(manager, start(scan, max_tiles=5, step_px=60))
    assert run["status"] == "incomplete", run["message"]
    logs = [row for row in run["log"] if row["code"] == "route_anchor_rechecked"]
    assert len(logs) == 1
    assert logs[0]["details"]["accepted_comparison"]["axes"]["x"]["error_counts"] == 6
    assert captures[2][0] == 0
    assert len(adapter.commands) == 1


@pytest.mark.parametrize("problem", ["external_move", "fault", "identity", "insert", "control"])
def test_anchor_recovery_cannot_swallow_native_or_context_failures(scan, monkeypatch, problem):
    manager, _, adapter, _ = scan
    route, stage, changed = ScanNavigation.route_to, adapter.stage, []

    def state():
        value = stage()
        if changed and problem == "fault":
            value["motors"][0]["fault"] = "encoder_fault"
        return value

    def routed(navigation, tile):
        if not changed:
            changed.append(True)
            if problem == "external_move":
                adapter.position["x"] += 0.03
            elif problem == "identity":
                adapter.revision += 1
            elif problem == "insert":
                adapter.position["insert"] += 0.03
            elif problem == "control":
                adapter.control = False
        return route(navigation, tile)

    adapter.stage = state
    monkeypatch.setattr(ScanNavigation, "route_to", routed)
    run = wait(manager, start(scan, max_tiles=5, step_px=60, initial_autofocus=False))
    assert run["status"] == "failed", run["message"]
    assert not adapter.moves and run["views_used"] == 1
    if problem == "external_move":
        assert run["log"][-1]["details"]["position_comparison"]["axes"]["x"]["error_counts"] > 4


def test_legacy_confirmed_target_finishes_before_exploring_four_sides(scan):
    manager, _, adapter, _ = scan
    manager.matcher = lambda *args, **kwargs: candidate([320, 240])
    run = wait(manager, start_legacy(scan, max_tiles=10))
    assert run["status"] == "completed" and run["reason"] == "candidate_centered"
    assert not adapter.moves and len(adapter.commands) == 1
    assert run["coverage"]["missing_boundary_sides"]


def test_no_target_explores_all_four_inferred_sides_before_budget(scan):
    manager, _, adapter, _ = scan
    origin = dict(adapter.position)

    def visibility(path, observation, *, seed=False):
        value = visible(path, observation, seed=seed)
        delta = -MATRIX @ [observation["position_rotations"][a] - origin[a] for a in ("x", "y")]
        axis = int(np.argmax(np.abs(delta)))
        if abs(delta[axis]) >= 45:
            normal = [0, 0]
            normal[axis] = 1 if delta[axis] > 0 else -1
            outside = abs(delta[axis]) >= 100
            value.update(
                usable=not outside,
                edge={
                    "detected": True,
                    "normal_px": normal,
                    "dark_fraction": 0.65 if outside else 0.12,
                },
            )
        return value

    manager.visibility = visibility
    job = start(scan, max_tiles=30, step_px=60, initial_autofocus=False)
    job["thread"].join(15)
    run = wait(manager, job)
    assert run["status"] == "incomplete", run["message"]
    assert run["coverage"]["four_sides_observed"]
    assert run["coverage"]["missing_boundary_sides"] == []
    assert all(value["observations"] > 0 for value in run["coverage"]["boundary_sides"].values())
    assert not run["coverage"]["coverage_complete"]
    assert not adapter.commands
