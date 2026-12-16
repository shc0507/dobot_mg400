"""Sample Search waits for native positioning readiness without replaying motion."""

import threading

import pytest
from test_sample_search_feedback_recovery import FeedbackGap
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start, wait
from test_sample_search_scan_readiness import clocked
from test_sample_search_stage_retries import live_scan as live_scan

from orchestrator.sample_search.scan_readiness import ReadinessPending, ScanReadiness, diagnose
from orchestrator.sample_search.wizard import validate_targets


def unavailable(stage, *, cooldown=0):
    for axis in stage["motors"]:
        axis["positioning_ready"] = False
        axis["cooldown"] = cooldown if axis["id"] == "bottom" else 0
    return stage


def test_bottom_global_cooldown_delays_top_dispatch_without_repeating_bottom(
    live_scan, monkeypatch
):
    case = live_scan
    manager, _, adapter, _ = case.scan
    clock = clocked(case.scan)
    case.console.behaviors = ["ok"]
    adapter.position["x"] -= 0.1
    adapter.position["y"] -= 0.1
    guard = ScanReadiness.stage_retry_guard
    stage, command = adapter.stage, case.console.command
    deadline = None
    sent = []

    def before_axis(self, target):
        nonlocal deadline
        operation = case.transfer.operation_state("page")
        if deadline is None and operation.get("motor") == "top" and case.console.commands:
            # The board's final idle report can start a cooldown after the
            # preceding command's successful receipt was already observed.
            deadline = clock() + 1
        return guard(self, target)

    def read():
        value = stage()
        if deadline is not None and clock() < deadline:
            unavailable(value, cooldown=deadline - clock())
        return value

    def dispatch(device, page, action, params):
        if params["motor"] == "top":
            assert deadline is not None and clock() >= deadline
        sent.append((params["motor"], clock()))
        return command(device, page, action, params)

    monkeypatch.setattr(ScanReadiness, "stage_retry_guard", before_axis)
    monkeypatch.setattr(adapter, "stage", read)
    monkeypatch.setattr(case.console, "command", dispatch)
    run = wait(manager, start(case.scan, pause_after=1, initial_autofocus=False))

    assert run["reason"] == "operator_pause", run["message"]
    assert [motor for motor, _ in sent] == ["bottom", "top"]
    assert sent[1][1] - sent[0][1] >= 1
    assert not case.console.stops and not adapter.commands
    codes = [row["code"] for row in run["log"]]
    assert "readiness_wait" in codes and "readiness_recovered" in codes
    assert "stage_move_retry" not in codes
    waiting = next(row["details"] for row in run["log"] if row["code"] == "readiness_wait")
    assert waiting["axes"]["y"]["cooldown"] > 0
    assert waiting["axes"]["x"]["positioning_ready"] is False
    assert manager.records.load(run["id"])["log"] == run["log"]


@pytest.mark.parametrize("flicker", [False, True])
def test_positioning_not_ready_uses_one_ten_second_deadline(scan, flicker):
    manager, _, adapter, _ = scan
    clock = clocked(scan)
    stage, move = adapter.stage, adapter.move
    armed = False
    captured = adapter.serial

    def read():
        value = stage()
        if armed and (not flicker or round(clock() * 10) % 4 != 1):
            unavailable(value)
        return value

    def moved(*args):
        nonlocal armed, captured
        move(*args)
        armed, captured = True, adapter.serial

    adapter.stage, adapter.move = read, moved
    run = wait(manager, start(scan, pause_after=2, initial_autofocus=False))

    assert run["reason"] == "readiness_timeout", run["message"]
    assert clock() == pytest.approx(10)
    assert len(adapter.moves) == 1 and adapter.serial == captured
    assert adapter.stops == ["stage", "microscope"]
    assert "bounds" not in run["message"].lower()
    assert not run["recovery"]["active"] and run["recovery"]["remaining_s"] == 0


@pytest.mark.parametrize("blocker", ["stop", "fault"])
def test_native_stop_and_fault_interrupt_cooldown_wait_immediately(scan, blocker):
    manager, _, adapter, _ = scan
    clock = clocked(scan)
    stage, move = adapter.stage, adapter.move
    armed = False

    def read():
        value = stage()
        if armed:
            unavailable(value, cooldown=1)
        if clock() >= 0.3:
            if blocker == "stop":
                value["stop_epoch"] += 1
            else:
                value["motors"][0]["fault"] = "encoder_fault"
        return value

    def moved(*args):
        nonlocal armed
        move(*args)
        armed = True

    adapter.stage, adapter.move = read, moved
    run = wait(manager, start(scan, pause_after=2, initial_autofocus=False))

    assert run["status"] in {"failed", "cancelled"}
    assert run["reason"] != "readiness_timeout" and clock() < 1
    assert len(adapter.moves) == 1 and not run.get("motion_views")
    assert adapter.stops == ["stage", "microscope"]


def test_accepted_running_move_does_not_require_positioning_ready_or_replay(live_scan, monkeypatch):
    case = live_scan
    manager, _, adapter, _ = case.scan
    gap = FeedbackGap(case, monkeypatch, current_axis=True)
    stage = adapter.stage
    observed = threading.Event()

    def read():
        value = stage()
        if gap.pending:
            # A moving axis is normally not ready for a new positioning command.
            gap.stale = False
            for axis in value["motors"]:
                axis["telemetry_fresh"] = True
                axis["telemetry_age_ms"] = 0
                axis["positioning_ready"] = False
            observed.set()
        return value

    monkeypatch.setattr(adapter, "stage", read)
    job = start(case.scan, pause_after=2, initial_autofocus=False)
    assert gap.started.wait(2)
    assert observed.wait(2)
    assert len(case.console.commands) == 1
    assert case.transfer.operation_state("page")["status"] == "moving"
    gap.complete()
    run = wait(manager, job)

    assert run["reason"] == "operator_pause", run["message"]
    assert [row["motor"] for row in case.console.commands] == ["top"]
    assert not case.console.stops


@pytest.mark.parametrize("moving,require_idle", [(False, False), (True, True)])
def test_idle_checks_require_positioning_readiness(scan, moving, require_idle):
    _, _, adapter, _ = scan
    state = unavailable(adapter.stage(), cooldown=0.2)
    with pytest.raises(ReadinessPending) as raised:
        diagnose(state, adapter.microscope(), moving=moving, require_idle=require_idle)
    assert raised.value.details["axes"]["y"]["cooldown"] == 0.2
    assert all(row["issues"] for row in raised.value.details["axes"].values())


def test_observing_running_move_allows_positioning_not_ready(scan):
    _, _, adapter, _ = scan
    state = unavailable(adapter.stage())
    state["motors"][0]["mode"] = "moving"
    state["busy"] = True
    result = diagnose(state, adapter.microscope(), moving=True)
    assert not result["issues"]
    assert all(not row["issues"] for row in result["axes"].values())


def test_target_validation_distinguishes_not_ready_from_real_bounds(scan):
    _, _, adapter, _ = scan
    stage = unavailable(adapter.stage(), cooldown=0.3)
    target = {"x": 1.4753, "y": 2.7314}
    with pytest.raises(ValueError) as raised:
        validate_targets(stage, [target])
    assert "bounds" not in str(raised.value).lower()
    assert "ready" in str(raised.value).lower() or "cooldown" in str(raised.value).lower()

    stage = adapter.stage()
    stage["motors"][0]["upper_limit_rotations"] = 1.4
    with pytest.raises(ValueError) as raised:
        validate_targets(stage, [target])
    message = str(raised.value).lower()
    assert "x" in message and "1.4753" in message and "1.4" in message
