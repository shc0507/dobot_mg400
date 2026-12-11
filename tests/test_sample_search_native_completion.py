"""A successful native request advances the scan without a second arrival test."""

import copy
import math

import pytest
from test_sample_search_scan import no_match, scored, start, wait
from test_sample_search_scan import scan as scan
from test_sample_search_stage_retries import live_scan as live_scan


def completed_without_motion(manager, adapter):
    evidence = []

    def move(page, target, check):
        check.stage_retry_guard(target)
        evidence.append(copy.deepcopy(manager.current["planned_step"]))
        adapter.moves.append(dict(target))
        check()

    adapter.move = move
    return evidence


def test_native_four_count_acceptance_then_five_count_read_does_not_pause(live_scan):
    manager, owner, adapter, _ = live_scan.scan
    window = owner.window_profiles.selected()
    for axis in ("x", "y"):
        first = math.ceil(window["bounds"][axis][0] * 4096) / 4096
        adapter.position[axis] = first + 4 / 4096
    native_move = adapter.move
    outcomes = []

    def move(page, target, check):
        native_move(page, target, check)
        outcomes.extend(live_scan.transfer.operation_state(page)["position_retry_history"])
        # The native handler accepted 4 counts. A later stationary sample is
        # 1 encoder count higher, with no new move or hardware fault.
        adapter.position["x"] += 1 / 4096

    adapter.move = move
    run = wait(manager, start(live_scan.scan, pause_after=1))
    assert run["status"] == "paused" and run["reason"] == "operator_pause", run["message"]
    assert run["views_used"] == 1 and len(adapter.moves) == 1
    assert not live_scan.console.commands
    assert {row["outcome"] for row in outcomes} == {"already_at_target"}
    target = run["grid"]["points"][0]
    actual = run["observations"][0]["position_rotations"]
    assert actual["x"] - target["x"] == pytest.approx(5 / 4096)
    assert actual["y"] - target["y"] == pytest.approx(4 / 4096)
    assert run["planned_step"]["arrival_status"] == "native_completed"
    assert not any(row["code"] == "stage_target_mismatch" for row in run["log"])


def test_unchanged_measured_pose_still_finishes_each_requested_field_once(scan):
    manager, _, adapter, _ = scan
    actual = dict(adapter.position)
    evidence = completed_without_motion(manager, adapter)
    run = wait(manager, start(scan, step_px=10))
    assert run["status"] == "completed", run["message"]
    assert adapter.moves == run["grid"]["points"]
    assert len(run["tiles"]) == len(evidence) == run["grid"]["total"]
    assert all(tile["position_rotations"] == actual for tile in run["tiles"])
    assert manager.records.load(run["id"])["context"]["position"] == actual
    assert all(row["path_px"] <= 10 + 1e-8 for row in evidence if row["purpose"] == "scan")
    assert not adapter.stops


def test_older_resumed_position_uses_finite_segments_without_measured_progress(scan):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, pause_after=1))
    saved = manager.records.load(run["id"])
    # Simulate an older paused report with a measured context but no new native
    # completion checkpoint. It needs a segmented trip to the next grid field.
    adapter.position["x"] += 5
    adapter.position["y"] += 5
    actual = dict(adapter.position)
    saved["context"]["position"] = actual
    saved.pop("planned_step", None)
    manager.records.save(saved)
    adapter.moves.clear()
    evidence = completed_without_motion(manager, adapter)
    manager.matcher = no_match
    manager.resume("page", run["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "completed", resumed["message"]
    assert 3 < len(adapter.moves) < 20
    assert len({tuple(sorted(target.items())) for target in adapter.moves}) == len(adapter.moves)
    assert all(row["path_px"] <= resumed["settings"]["step_px"] + 1e-8 for row in evidence)
    assert resumed["grid"]["completed"] == resumed["grid"]["total"]
    assert all(tile["position_rotations"] == actual for tile in resumed["tiles"][1:])
    assert not adapter.stops


def test_best_view_return_uses_native_completion_and_retains_different_actual_pose(scan):
    manager, _, adapter, _ = scan
    native_move = adapter.move
    scores = iter((99, 10, 20, 30))
    manager.matcher = lambda *args, **kwargs: scored(score=next(scores))

    def move(page, target, check):
        check.stage_retry_guard(target)
        native_move(page, target, check)
        adapter.position["x"] += 0.03

    adapter.move = move
    run = wait(manager, start(scan))
    assert run["status"] == "completed" and run["reason"] == "target_centered"
    assert run["selection"]["completion_basis"] == "stage_handler"
    assert run["selection"]["actual_rotations"] == adapter.position
    assert run["selection"]["target_rotations"] != adapter.position
    assert run["planned_step"]["arrival_status"] == "native_completed"
    assert not any(row["code"] == "stage_target_mismatch" for row in run["log"])

    # Resume a checkpoint after its completed return but before final reporting.
    # Its target includes Insert; the commanded X/Y endpoint is native-quantized.
    saved = manager.records.load(run["id"])
    saved.update(status="paused", result=None)
    saved["selection"]["status"] = "returning"
    manager.records.save(saved)
    count = len(adapter.moves)
    manager.resume("page", run["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "completed" and len(adapter.moves) == count


@pytest.mark.parametrize("change", ["request", "destination", "origin"])
def test_scan_segment_scope_rejects_changed_request_or_plan(scan, change):
    manager, _, adapter, _ = scan
    native_move = adapter.move

    def move(page, target, check):
        if check.runtime.scan_motion is None:
            return native_move(page, target, check)
        if change == "request":
            target = {**target, "x": target["x"] + 0.01}
        elif change == "destination":
            manager.current["grid"]["points"][manager.current["grid"]["next_index"]]["x"] += 1
        else:
            check.runtime.scan_motion["origin"]["x"] += 10
        check.stage_retry_guard(target)
        pytest.fail("Changed planned requests must be rejected")

    adapter.move = move
    run = wait(manager, start(scan))
    assert run["status"] == "failed" and run["views_used"] == 1
    assert len(adapter.moves) == 1
    assert {
        "request": "request changed",
        "destination": "does not match the saved grid",
        "origin": "does not match its bounded planned segment",
    }[change] in run["message"]
