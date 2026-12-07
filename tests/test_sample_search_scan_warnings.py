"""Only healthy, completed XY arrival differences become retained scan warnings."""

import copy
import json

import pytest
from test_sample_search_scan import no_match, start, start_legacy, wait
from test_sample_search_scan import scan as scan
from test_sample_search_scan_recovery import self_match
from test_sample_search_scan_steps import target_match
from test_sample_search_settlement import Clock

from orchestrator.sample_search.scan_diagnostics import MAX_LOG_ENTRIES, append_log
from orchestrator.sample_search.scan_planner import footprint


def mismatch_after_success(adapter):
    move = adapter.move

    def moved(page, target, check):
        move(page, target, check)
        adapter.position["x"] += 0.03

    adapter.move = moved


def test_completed_mismatch_records_actual_image_and_footprint_without_retry(scan):
    manager, _, adapter, _ = scan
    mismatch_after_success(adapter)
    matched_positions = []

    def match(*args, **kwargs):
        matched_positions.append(dict(adapter.position))
        return no_match()

    manager.matcher = match
    run = wait(manager, start(scan, max_tiles=3, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    assert len(adapter.moves) == 2 and adapter.moves[0] != adapter.moves[1]
    assert len(run["motion_views"]) == 2 and not adapter.stops
    saved = manager.records.load(run["id"])
    warnings = [item for item in run["log"] if item["code"] == "stage_target_mismatch"]
    assert len(warnings) == 2 and saved["log"] == run["log"]
    assert json.loads(manager.artifact(run["id"], "report.json").read_text())["log"] == run["log"]
    assert run["log"][-1]["severity"] == "warning"
    for index, entry in enumerate(warnings):
        assert entry["timestamp"] and entry["severity"] == "warning"
        details = entry["details"]
        assert details["target_rotations"] == adapter.moves[index]
        assert details["difference_rotations"]["x"] == pytest.approx(0.03)
        assert details["tolerance_rotations"] == {"x": 0.001, "y": 0.001}
        assert not details["axes"]["x"]["within_tolerance"]
        assert details["axes"]["x"]["error_counts"] > details["axes"]["x"]["tolerance_counts"]
        actual = run["motion_views"][index]["position_rotations"]
        assert actual == matched_positions[index + 1]
        assert actual["x"] == pytest.approx(adapter.moves[index]["x"] + 0.03)
        tile = run["tiles"][index + 1]
        assert tile["position_rotations"] == actual
        assert tile["footprint"] == footprint(saved["plan"], actual)
        assert tile["footprint"] == saved["plan"]["tiles"][tile["tile_id"]]["footprint"]
        assert tile["movement_warning"] == entry
    assert saved["context"]["position"] == adapter.position
    assert run["planned_step"]["arrival_status"] == "warning"
    assert sum(gap["reason"] == "stage_target_mismatch" for gap in run["coverage"]["gaps"]) == 2
    assert not run["coverage"]["coverage_complete"]


@pytest.mark.parametrize(
    "problem",
    [
        "axis_fault",
        "global_fault",
        "locked",
        "stale",
        "missing",
        "moving",
        "insert",
        "identity",
        "control",
        "limits",
        "outside_limits",
        "missing_tolerance",
        "bad_tolerance",
    ],
)
def test_arrival_problem_remains_failure_before_warning_or_capture(scan, problem):
    manager, _, adapter, _ = scan
    clock = Clock()
    manager.clock, manager.readiness_sleep = clock, clock.sleep
    move, stage = adapter.move, adapter.stage
    changed = False
    serial = []

    def state():
        value = stage()
        if not changed:
            return value
        axis = value["motors"][0]
        if problem == "axis_fault":
            axis["fault"] = "encoder_fault"
        elif problem == "global_fault":
            value["fault"] = "stop_unconfirmed"
        elif problem == "locked":
            value["locked"] = True
        elif problem == "stale":
            axis["telemetry_fresh"] = False
        elif problem == "missing":
            value["motors"].pop(0)
        elif problem == "moving":
            axis["mode"] = "position"
        elif problem == "limits":
            axis["upper_limit_rotations"] = 90
        elif problem == "missing_tolerance":
            axis.pop("tolerance")
        elif problem == "bad_tolerance":
            axis["tolerance"] = float("nan")
        return value

    def moved(page, target, check):
        nonlocal changed
        move(page, target, check)
        adapter.position["x"] += 0.03
        serial.append(adapter.serial)
        changed = True
        if problem == "insert":
            adapter.position["insert"] += 0.03
        elif problem == "identity":
            adapter.revision += 1
        elif problem == "control":
            adapter.control = False
        elif problem == "outside_limits":
            adapter.position["x"] = 101

    adapter.stage, adapter.move = state, moved
    run = wait(manager, start(scan, max_tiles=3, initial_autofocus=False))
    assert run["status"] == "failed", run["message"]
    assert len(adapter.moves) == 1 and adapter.serial == serial[0]
    assert not run.get("motion_views")
    assert all(item["code"] != "stage_target_mismatch" for item in run["log"])
    assert run["log"][-1]["severity"] == "error"
    assert manager.records.load(run["id"])["log"] == run["log"]
    if problem != "control":
        assert adapter.stops == ["stage", "microscope"]


@pytest.mark.parametrize("message", ["Native movement failed", "Unknown command outcome"])
def test_native_error_is_not_an_arrival_warning(scan, message):
    manager, _, adapter, _ = scan

    def failed(page, target, check):
        adapter.position["x"] += 0.03
        raise ValueError(message)

    adapter.move = failed
    run = wait(manager, start(scan, max_tiles=3, initial_autofocus=False))
    assert run["status"] == "failed" and not run["can_resume"]
    assert run["message"] == message
    assert not run.get("motion_views")
    assert [item["code"] for item in run["log"]] == ["operation_failed"]
    saved = manager.records.load(run["id"])
    assert saved["pending"]["kind"] == "moving"
    assert saved["log"][0]["details"]["pending"]["kind"] == "moving"


def test_capture_error_retains_earlier_arrival_warning_and_error(scan):
    manager, _, adapter, _ = scan
    mismatch_after_success(adapter)
    move = adapter.move

    def moved(*args):
        move(*args)
        adapter.capture_error = ValueError("Camera unavailable")

    adapter.move = moved
    run = wait(manager, start(scan, max_tiles=3, initial_autofocus=False))
    assert run["status"] == "failed" and run["message"] == "Camera unavailable"
    assert [item["code"] for item in run["log"]] == ["stage_target_mismatch", "operation_failed"]
    assert manager.records.load(run["id"])["log"] == run["log"]
    assert len(adapter.moves) == 1


def test_warning_checkpoint_failure_blocks_capture_and_next_motion(scan, monkeypatch):
    manager, _, adapter, _ = scan
    mismatch_after_success(adapter)
    save = manager.records.save
    serial = []

    def fail(run):
        if any(item["code"] == "stage_target_mismatch" for item in run.get("log", [])):
            serial.append(adapter.serial)
            raise OSError("disk full")
        return save(run)

    monkeypatch.setattr(manager.records, "save", fail)
    run = wait(manager, start(scan, max_tiles=3, initial_autofocus=False))
    assert run["status"] == "failed" and run["reason"] == "storage_error"
    assert len(adapter.moves) == 1 and adapter.serial == serial[0]
    assert not run.get("motion_views")
    assert adapter.stops == ["stage", "microscope"]


def test_legacy_centering_does_not_repeat_warned_target_and_search_continues(scan):
    manager, _, adapter, _ = scan
    desired = {"x": adapter.position["x"] + 1, "y": adapter.position["y"] + 0.5}
    matched = target_match(adapter, desired)
    move = adapter.move

    def accepted_without_progress(page, target, check):
        if not adapter.moves:
            check()
            adapter.moves.append(copy.deepcopy(target))
        else:
            move(page, target, check)

    def match(*args, **kwargs):
        # The initial candidate remains visible after the failed arrival. Later
        # frontier views have no target and must continue under the view budget.
        return matched() if len(adapter.moves) <= 1 else no_match()

    adapter.move, manager.matcher = accepted_without_progress, match
    run = wait(manager, start_legacy(scan, max_tiles=4, step_px=30, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    assert len(adapter.moves) == 3 and adapter.moves[1] != adapter.moves[0]
    assert run["views_used"] == 4 and not adapter.stops
    assert run["centering_outcomes"][0]["status"] == "uncentered"
    assert any(item["code"] == "centering_target_not_retried" for item in run["log"])
    assert manager.records.load(run["id"])["continuation"] is None


def test_diagnostics_support_old_records_and_bound_retained_entries():
    run = {"phase": "matching"}
    for index in range(MAX_LOG_ENTRIES + 3):
        append_log(run, "warning", "example", str(index))
    assert len(run["log"]) == MAX_LOG_ENTRIES and run["log_dropped"] == 3
    assert run["log"][0]["message"] == "3" and run["log"][-1]["phase"] == "matching"


def test_legacy_resume_uses_latest_uncentered_view_without_restarting_from_old_image(
    scan, monkeypatch
):
    from orchestrator.sample_search import scan_runtime

    manager, _, adapter, _ = scan
    desired = {"x": adapter.position["x"] + 1, "y": adapter.position["y"] + 0.5}
    matched = target_match(adapter, desired)
    move, center = adapter.move, scan_runtime.center_candidate
    centering_inputs, returned = [], []

    def moved(page, target, check):
        if len(adapter.moves) == 1:
            check()
            adapter.moves.append(copy.deepcopy(target))
        else:
            move(page, target, check)
            if len(adapter.moves) == 1:
                manager.pause(page, manager.current["id"])

    def match(reference, image, lens, *args, **kwargs):
        if reference.name != "reference.png":
            return self_match(manager, adapter, lens)
        return matched() if len(adapter.moves) <= 2 else no_match()

    def centered(runtime, observation, visible, result):
        centering_inputs.append(observation["id"])
        value = center(runtime, observation, visible, result)
        if value is not None:
            returned.append(value[0]["id"])
        return value

    adapter.move, manager.matcher = moved, match
    monkeypatch.setattr(scan_runtime, "center_candidate", centered)
    run = wait(manager, start_legacy(scan, max_tiles=6, step_px=30, initial_autofocus=False))
    assert run["status"] == "paused" and run["can_resume"]
    assert manager.records.load(run["id"])["continuation"]
    manager.resume("page", run["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "incomplete", resumed["message"]
    assert len(centering_inputs) == 2 and len(returned) == 1
    assert returned[0] != centering_inputs[-1]
    assert resumed["centering_skipped_observation"] == returned[0]
    assert len(adapter.moves) >= 3 and adapter.moves[2] != adapter.moves[1]
    assert not adapter.stops
