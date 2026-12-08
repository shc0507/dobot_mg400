"""Accepted stage moves recover temporary sensor gaps without duplicate commands."""

import copy
import json
import threading
import time
from types import SimpleNamespace

import pytest
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start, wait
from test_sample_search_stage_retries import NATIVE_MISS
from test_sample_search_stage_retries import live_scan as live_scan

from orchestrator.sample_search.scan_readiness import ScanReadiness
from orchestrator.transfer_motion import AXES


class FeedbackGap:
    """Hold the first accepted move open while another encoder report is outdated."""

    def __init__(self, case, monkeypatch, *, current_axis=False):
        self.case = case
        self.adapter = case.scan[2]
        self.started = threading.Event()
        self.pending = False
        self.stale = False
        self.target = None
        self.bad_axis = None
        self.failure = None
        self.case.console.behaviors = ["short", "ok"]
        command, stage = case.console.command, self.adapter.stage

        def dispatch(device, page, action, params):
            result = command(device, page, action, params)
            if len(case.console.commands) == 1:
                self.target = copy.deepcopy(params)
                self.bad_axis = (
                    params["motor"]
                    if current_axis
                    else "top"
                    if params["motor"] == "bottom"
                    else "bottom"
                )
                self.pending = self.stale = True
                self.adapter.stage_last["result"] = "running"
                self.started.set()
            return result

        def read():
            value = stage()
            if self.target:
                for axis in value["motors"]:
                    if axis["id"] == self.target["motor"] and self.pending:
                        axis["mode"] = "moving"
                    if axis["id"] == self.bad_axis:
                        if self.stale:
                            axis["telemetry_fresh"] = False
                            axis["telemetry_age_ms"] = 2500
                        if self.failure:
                            axis["fault"] = self.failure
            return value

        monkeypatch.setattr(case.console, "command", dispatch)
        monkeypatch.setattr(self.adapter, "stage", read)

    def complete(self, outcome="ok"):
        if outcome == "ok":
            self.adapter.position[AXES[self.target["motor"]]] = self.target["position"]
        self.adapter.stage_last.update(
            result="ok" if outcome == "ok" else "failed",
            **({"message": NATIVE_MISS} if outcome == "miss" else {}),
        )
        self.pending = self.stale = False

    def waiting(self):
        assert self.started.wait(2), self.case.scan[0].current.get("message")
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            operation = self.case.transfer.operation_state("page")
            if (operation.get("feedback_recovery") or {}).get("active"):
                assert len(self.case.console.commands) == 1
                return operation
            if operation.get("status") in {"failed", "stopped", "completed"}:
                pytest.fail(f"The native move ended before feedback recovery: {operation}")
            time.sleep(0.01)
        pytest.fail("The native move did not publish feedback recovery")


@pytest.mark.parametrize("outcome", ["ok", "miss"])
def test_scan_waits_for_other_axis_feedback_before_resuming_or_retrying(
    live_scan, monkeypatch, outcome
):
    case = live_scan
    manager, _, adapter, _ = case.scan
    gap = FeedbackGap(case, monkeypatch)
    job = start(case.scan, pause_after=2, initial_autofocus=False)
    waiting = gap.waiting()
    assert manager.current["views_used"] == 1
    assert waiting["position_retry"]["retries_used"] == 0
    assert not case.console.stops

    gap.complete(outcome)
    run = wait(manager, job)

    assert run["status"] == "paused", run["message"]
    assert run["reason"] == "operator_pause" and run["views_used"] == 2
    assert not case.console.stops and not run.get("selection")
    assert not adapter.commands
    same_axis = [row for row in case.console.commands if row["motor"] == gap.target["motor"]]
    assert len(same_axis) == (2 if outcome == "miss" else 1)
    assert all(row == gap.target for row in same_axis)
    assert run["observations"][-1]["position_rotations"] == adapter.position
    codes = {row["code"] for row in run["log"]}
    assert {"stage_feedback_wait", "stage_feedback_recovered"} <= codes
    assert ("stage_move_retry" in codes) == (outcome == "miss")
    saved = manager.records.load(run["id"])
    assert {row["code"] for row in saved["log"]} >= {
        "stage_feedback_wait",
        "stage_feedback_recovered",
    }
    assert "2500" in json.dumps(saved["log"])


@pytest.mark.parametrize("event", ["stop", "fault", "profile"])
def test_stop_and_fault_interrupt_feedback_wait_without_another_command(
    live_scan, monkeypatch, event
):
    case = live_scan
    manager, owner, _, _ = case.scan
    gap = FeedbackGap(case, monkeypatch)
    store = owner.stores["xy"]
    replacement = store.save(store.selected("5x"), as_new=True)
    job = start(case.scan, pause_after=2, initial_autofocus=False)
    gap.waiting()
    if event == "stop":
        owner.cancel()
    elif event == "fault":
        gap.failure = "jammed"
    else:
        store.select(replacement["id"], "5x")
    run = wait(manager, job)

    assert len(case.console.commands) == 1
    assert run["status"] in {"cancelled", "failed"}
    assert run["views_used"] == 1 and not run.get("selection")
    assert run["reason"] != "stage_feedback_timeout"
    assert case.console.stops
    if event == "profile":
        assert "selected 5x XY calibration changed" in run["message"], run["message"]


def test_manual_move_does_not_enable_scan_feedback_recovery(live_scan, monkeypatch):
    case = live_scan
    FeedbackGap(case, monkeypatch, current_axis=True)
    with pytest.raises(ValueError, match="feedback"):
        case.live.move("page", {"x": 1.5, "y": 2.5}, lambda: None)
    operation = case.transfer.operation_state("page")
    assert operation["status"] == "failed"
    assert not operation.get("feedback_recovery")
    assert len(case.console.commands) == 1


def test_scan_feedback_timeout_keeps_diagnostics_through_cleanup(live_scan, monkeypatch):
    from orchestrator import transfer_feedback

    # Keep the production deadline path, with a shorter test-only wall-clock cap.
    monkeypatch.setattr(transfer_feedback, "FEEDBACK_TIMEOUT", 0.2)
    case = live_scan
    manager, _, _, _ = case.scan
    # CompletionFeedback uses a wall clock. Use the same clock domain here;
    # the fixture's instantaneous fake sleep can otherwise exhaust readiness's
    # simulated 10 seconds before 0.2 real seconds have elapsed.
    manager.clock, manager.readiness_sleep = time.monotonic, time.sleep
    gap = FeedbackGap(case, monkeypatch)
    job = start(case.scan, pause_after=2, initial_autofocus=False)
    gap.waiting()
    run = wait(manager, job)

    assert run["status"] == "failed", run["message"]
    assert run["reason"] == "stage_feedback_timeout"
    assert "cancelled" not in run["message"].lower()
    assert len(case.console.commands) == 1 and case.console.stops
    assert run["views_used"] == 1 and not run.get("selection")
    saved = manager.records.load(run["id"])
    failure = next(
        row
        for row in saved["log"]
        if row["code"] == "stage_feedback_timeout" and "stage_operation" in row["details"]
    )
    operation = failure["details"]["stage_operation"]
    assert operation["position_retry"]["retries_used"] == 0
    assert operation["feedback_recovery"]["active"] is False
    assert operation["feedback_recovery"]["status"] == "timeout"
    assert "2500" in json.dumps(operation["failure"])
    assert gap.bad_axis in json.dumps(operation["failure"])


def test_already_at_target_native_result_does_not_log_a_failed_attempt(live_scan):
    case = live_scan
    manager, _, adapter, _ = case.scan
    case.console.behaviors = ["ok"]
    run = wait(manager, start(case.scan, pause_after=2, initial_autofocus=False))
    target = {axis: adapter.position[axis] for axis in ("x", "y")}
    case.console.commands.clear()
    case.transfer.start_coordinates("page", target, stop_epoch=adapter.epoch, position_retries=10)
    assert case.transfer.operation["done"].wait(2)
    operation = case.transfer.operation_state("page")
    assert operation["status"] == "completed"
    assert all(
        row["outcome"] == "already_at_target" and row["attempt"] == 0
        for row in operation["position_retry_history"]
    )
    readiness = ScanReadiness(
        SimpleNamespace(manager=manager, run=manager.current, records=manager.records)
    )
    readiness.stage_move_progress(operation)
    saved = manager.records.load(run["id"])
    assert not any(row["code"] == "stage_move_retry" for row in saved["log"])
    assert "attempt 0 failed" not in json.dumps(saved)
    assert not case.console.commands and not case.console.stops
