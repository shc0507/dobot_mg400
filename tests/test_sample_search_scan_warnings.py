"""Only healthy, completed XY arrival differences become retained scan warnings."""

import json

import pytest
from test_sample_search_scan import no_match, start, wait
from test_sample_search_scan import scan as scan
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
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "completed", run["message"]
    assert len(adapter.moves) == 3 and adapter.moves[0] != adapter.moves[1]
    assert len(run["tiles"]) == 4 and not adapter.stops
    saved = manager.records.load(run["id"])
    warnings = [item for item in run["log"] if item["code"] == "stage_target_mismatch"]
    assert len(warnings) == 3 and saved["log"] == run["log"]
    assert json.loads(manager.artifact(run["id"], "report.json").read_text())["log"] == run["log"]
    for index, entry in enumerate(warnings):
        assert entry["timestamp"] and entry["severity"] == "warning"
        details = entry["details"]
        assert details["target_rotations"] == adapter.moves[index]
        assert details["difference_rotations"]["x"] == pytest.approx(0.03)
        assert details["tolerance_rotations"] == {"x": 0.001, "y": 0.001}
        assert not details["axes"]["x"]["within_tolerance"]
        assert details["axes"]["x"]["error_counts"] > details["axes"]["x"]["tolerance_counts"]
        actual = run["tiles"][index + 1]["position_rotations"]
        assert actual == matched_positions[index + 1]
        assert actual["x"] == pytest.approx(adapter.moves[index]["x"] + 0.03)
        tile = run["tiles"][index + 1]
        assert tile["position_rotations"] == actual
        assert tile["footprint"] == footprint(saved["grid"], actual)
        assert tile["movement_warning"] == entry
    assert saved["context"]["position"] == adapter.position
    assert run["planned_step"]["arrival_status"] == "warning"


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
    run = wait(manager, start(scan, initial_autofocus=False))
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
    run = wait(manager, start(scan, initial_autofocus=False))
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
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "failed" and run["message"] == "Camera unavailable"
    assert [item["code"] for item in run["log"]][-2:] == [
        "stage_target_mismatch",
        "operation_failed",
    ]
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
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "failed" and run["reason"] == "storage_error"
    assert len(adapter.moves) == 1 and adapter.serial == serial[0]
    assert not run.get("motion_views")
    assert adapter.stops == ["stage", "microscope"]


def test_diagnostics_support_old_records_and_bound_retained_entries():
    run = {"phase": "matching"}
    for index in range(MAX_LOG_ENTRIES + 3):
        append_log(run, "warning", "example", str(index))
    assert len(run["log"]) == MAX_LOG_ENTRIES and run["log_dropped"] == 3
    assert run["log"][0]["message"] == "3" and run["log"][-1]["phase"] == "matching"
