"""First-field and best-view travel use scoped absolute targets through native control."""

import copy

import numpy as np
import pytest
from test_sample_search_scan import scan as scan
from test_sample_search_scan import scored, start, wait
from test_sample_search_stage_retries import NATIVE_MISS
from test_sample_search_stage_retries import live_scan as live_scan

from orchestrator.sample_search.scan_motion import positioning_leg


def observe_moves(manager, adapter):
    move = adapter.move
    evidence, guards = [], []

    def observed(page, target, check):
        evidence.append(copy.deepcopy(manager.current["planned_step"]))
        guards.append(check)
        check.stage_retry_guard(target)
        move(page, target, check)

    adapter.move = observed
    return evidence, guards


def test_far_first_field_is_one_absolute_request_with_truthful_travel_evidence(scan):
    manager, _, adapter, _ = scan
    adapter.position["x"] += 10
    adapter.position["y"] += 10
    origin = dict(adapter.position)
    evidence, guards = observe_moves(manager, adapter)
    run = wait(manager, start(scan, pause_after=1, initial_autofocus=False))

    assert run["status"] == "paused", run["message"]
    assert run["grid"]["completed"] == 1
    assert adapter.moves == [run["grid"]["points"][0]]
    assert evidence[0]["purpose"] == "initial_positioning"
    assert evidence[0]["motion_mode"] == "direct" and evidence[0]["step_px"] is None
    weights = np.linalg.norm(run["grid"]["mapping"], axis=0)
    delta = [adapter.position[axis] - origin[axis] for axis in ("x", "y")]
    assert evidence[0]["path_px"] == pytest.approx(weights @ np.abs(delta))
    assert evidence[0]["path_px"] > 2000
    assert manager.records.load(run["id"])["context"]["position"] == adapter.position
    assert guards[0].runtime.direct_motion is None
    assert not adapter.commands and adapter.position["insert"] == origin["insert"]

    # A persisted report label cannot authorize another unrestricted request.
    assert manager.current["planned_step"]["motion_mode"] == "direct"
    with pytest.raises(ValueError, match="exceeds the calibrated pixel step"):
        guards[0].stage_retry_guard({"x": origin["x"], "y": origin["y"]})


def test_complete_grid_keeps_spacing_then_returns_directly_to_best_captured_pose(scan):
    manager, _, adapter, _ = scan
    evidence, guards = observe_moves(manager, adapter)
    matched = []

    def match(*args, **kwargs):
        matched.append(dict(adapter.position))
        return scored(score=99 if len(matched) == 1 else 1)

    manager.matcher = match
    run = wait(manager, start(scan, initial_autofocus=False, step_px=10))

    assert run["status"] == "completed", run["message"]
    assert len(matched) == run["grid"]["total"]
    scan_steps = [step for step in evidence if step["purpose"] == "scan"]
    assert len(scan_steps) >= run["grid"]["total"] - 1
    assert all(step["path_px"] <= 10 + 1e-8 for step in scan_steps)
    assert all(step["step_px"] == 10 and step["motion_mode"] == "scan_step" for step in scan_steps)
    returns = [step for step in evidence if step["purpose"] == "best_view_return"]
    assert len(returns) == 1
    assert returns[0]["motion_mode"] == "direct" and returns[0]["step_px"] is None
    assert returns[0]["path_px"] > 10
    assert returns[0]["target_rotations"] == pytest.approx(matched[0], abs=1 / 4096)
    assert adapter.position == pytest.approx(matched[0], abs=1 / 4096)
    assert run["selection"]["status"] == "positioned"
    assert all(guard.runtime.direct_motion is None for guard in guards)
    assert not adapter.commands


def test_far_first_positioning_retries_top_without_repeating_completed_bottom(live_scan):
    manager, _, adapter, _ = live_scan.scan
    adapter.position["x"] += 10
    adapter.position["y"] += 10
    live_scan.console.behaviors = ["ok", "miss", "ok"]
    run = wait(manager, start(live_scan.scan, pause_after=1, initial_autofocus=False))

    assert run["status"] == "paused", run["message"]
    commands = live_scan.console.commands
    assert [command["motor"] for command in commands] == ["bottom", "top", "top"]
    assert commands[1] == commands[2]
    assert commands[0]["position"] == run["grid"]["points"][0]["y"]
    assert commands[1]["position"] == run["grid"]["points"][0]["x"]
    assert all(command["speed"] == 0.25 for command in commands)
    assert len(adapter.moves) == 1 and run["views_used"] == 1
    assert not live_scan.console.stops


def test_far_first_positioning_retains_eleven_attempt_limit_and_original_error(live_scan):
    manager, _, adapter, _ = live_scan.scan
    adapter.position["x"] += 10
    adapter.position["y"] += 10
    live_scan.console.behaviors = ["miss"]
    run = wait(manager, start(live_scan.scan, initial_autofocus=False))

    commands = live_scan.console.commands
    assert len(commands) == 11
    assert all(command == commands[0] for command in commands)
    assert commands[0]["motor"] == "bottom"
    assert len(adapter.moves) == 1 and run.get("views_used", 0) == 0
    assert run["reason"] == "stage_retry_exhausted" and NATIVE_MISS in run["message"]
    assert not run.get("selection")


@pytest.mark.parametrize("outcome", ["stop", "fault", "unknown"])
def test_far_first_positioning_keeps_stop_fault_and_unknown_outcome_blocking(live_scan, outcome):
    manager, _, adapter, _ = live_scan.scan
    adapter.position["x"] += 10
    adapter.position["y"] += 10
    live_scan.console.behaviors = [outcome]
    run = wait(manager, start(live_scan.scan, initial_autofocus=False))

    assert len(live_scan.console.commands) == 1
    assert len(adapter.moves) == 1 and run.get("views_used", 0) == 0
    assert run["status"] in {"cancelled", "failed"}
    assert not any(row["code"] == "stage_move_retry" for row in run["log"])
    assert not run.get("selection")


@pytest.mark.parametrize("change", ["request", "pinned_destination", "native_bounds", "stop"])
def test_direct_scope_cannot_authorize_a_different_destination_or_changed_context(scan, change):
    manager, _, adapter, _ = scan
    adapter.position["x"] += 10
    adapter.position["y"] += 10
    guards = []

    def invalid_move(page, target, check):
        guards.append(check)
        if change == "request":
            target = {**target, "x": target["x"] + 0.01}
        elif change == "pinned_destination":
            manager.current["grid"]["points"][0]["x"] += 0.01
        elif change == "native_bounds":
            target = {**target, "x": 101}
        else:
            adapter.epoch += 1
        check.stage_retry_guard(target)
        pytest.fail("The guard must reject this changed positioning request")

    adapter.move = invalid_move
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "failed", run["message"]
    assert not adapter.moves and run.get("views_used", 0) == 0
    assert guards[0].runtime.direct_motion is None
    assert {
        "request": "request changed",
        "pinned_destination": "does not match the saved position",
        "native_bounds": "outside calibrated bounds",
        "stop": "Stop revision changed",
    }[change] in run["message"]


@pytest.mark.parametrize("target", [{"x": float("nan"), "y": 1}, {"x": 1e8, "y": 1}])
def test_direct_target_still_rejects_undefined_or_non_native_coordinates(target):
    with pytest.raises(ValueError):
        positioning_leg({"x": 0, "y": 0}, target, [[100, 0], [0, 100]])


def test_direct_target_rounds_to_native_counts_and_reports_full_sequential_path():
    leg = positioning_leg({"x": 1, "y": 2}, {"x": 3.123456, "y": 5.765432}, [[3, 5], [4, 12]])
    target = leg["target_rotations"]
    assert all(value * 4096 == round(value * 4096) for value in target.values())
    assert leg["path_px"] == pytest.approx(5 * (target["x"] - 1) + 13 * (target["y"] - 2))
    assert leg["reaches_target"] and leg["remaining_px"] == 0


def test_pause_during_first_positioning_settles_then_resumes_without_repeating_travel(scan):
    manager, _, adapter, _ = scan
    adapter.position["x"] += 10
    adapter.position["y"] += 10
    move = adapter.move

    def pause_after_arrival(page, target, check):
        move(page, target, check)
        if len(adapter.moves) == 1:
            manager.pause(page, manager.current["id"])

    adapter.move = pause_after_arrival
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "paused" and run["reason"] == "operator_pause", run["message"]
    assert run["grid"]["completed"] == 0 and run["can_resume"]
    assert len(adapter.moves) == 1
    assert run["planned_step"]["arrival_status"] == "native_completed"
    target = adapter.moves[0]
    manager.resume("page", run["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "completed", resumed["message"]
    assert adapter.moves.count(target) == 1
    assert len(adapter.moves) == resumed["grid"]["total"]
    assert resumed["grid"]["completed"] == resumed["grid"]["total"]
    assert not adapter.commands
