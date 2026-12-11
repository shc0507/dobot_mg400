"""Transient scan status failures recover through bounded reads, never command replay."""

import pytest
from test_sample_search_scan import no_match, start, wait
from test_sample_search_scan import scan as scan
from test_sample_search_settlement import Clock

from labkit.errors import ServiceError
from orchestrator.sample_search.settlement import settle_stage


def clocked(scan):
    manager, _, _, _ = scan
    clock = Clock()
    manager.clock, manager.readiness_sleep = clock, clock.sleep
    return clock


@pytest.mark.parametrize("problem", ["stale", "missing", "moving", "encoder", "transport"])
def test_post_move_recovery_reads_until_ready_and_never_replays_native_command(scan, problem):
    manager, _, adapter, _ = scan
    clock = clocked(scan)
    stage, move, capture = adapter.stage, adapter.move, adapter.capture
    timeouts, captured = [], []

    def read(*, timeout=None):
        timeouts.append(timeout)
        value = stage()
        if adapter.moves and clock() < 2:
            if problem == "transport":
                raise ServiceError(502, "Temporary status read failure")
            if problem == "missing":
                value["motors"].pop(0)
            elif problem == "stale":
                value["motors"][0]["telemetry_fresh"] = False
            elif problem == "moving":
                value["motors"][0]["mode"] = "decelerating"
            else:
                value["motors"][0]["encoder"] = "unavailable"
        return value

    def moved(*args):
        # Change the read after native completion, not during its initial checks.
        adapter.stage = stage
        move(*args)
        adapter.position["x"] += 0.03
        adapter.stage = read

    def snap(*args, **kwargs):
        captured.append((len(adapter.moves), clock()))
        return capture(*args, **kwargs)

    adapter.stage, adapter.move, adapter.capture = read, moved, snap
    run = wait(manager, start(scan, pause_after=2, initial_autofocus=False))
    assert run["status"] == "paused", run["message"]
    assert len(adapter.moves) == 2 and not adapter.stops
    assert captured[-1][0] == 2 and captured[-1][1] >= 2.5
    assert run["latest_observation"]["position_rotations"] == adapter.position
    codes = [entry["code"] for entry in run["log"]]
    assert codes.count("readiness_wait") == codes.count("readiness_recovered") == 2
    assert "stage_target_mismatch" not in codes
    assert not run["recovery"]["active"]
    assert run["recovery"]["axes"]["x"]["telemetry_fresh"] is True
    assert not run["recovery"]["axes"]["x"]["issues"]
    assert all(value is None or 0 < value <= 1 for value in timeouts)
    assert manager.records.load(run["id"])["log"] == run["log"]


@pytest.mark.parametrize("flicker", [False, True])
def test_one_deadline_survives_readiness_flicker_and_stops_after_ten_seconds(scan, flicker):
    manager, _, adapter, _ = scan
    clock = clocked(scan)
    stage, move = adapter.stage, adapter.move
    armed = False
    captured = adapter.serial

    def read():
        value = stage()
        if armed and (not flicker or round(clock() * 10) % 4 != 1):
            value["motors"][0]["telemetry_fresh"] = False
        return value

    def moved(*args):
        nonlocal armed, captured
        move(*args)
        armed, captured = True, adapter.serial

    adapter.stage, adapter.move = read, moved
    run = wait(manager, start(scan, pause_after=2, initial_autofocus=False))
    assert run["status"] == "failed" and run["reason"] == "readiness_timeout", run["message"]
    assert clock() == pytest.approx(10)
    assert len(adapter.moves) == 1 and adapter.serial == captured
    assert adapter.stops == ["stage", "microscope"]
    assert "x:" in run["message"]
    assert [entry["code"] for entry in run["log"]] == ["readiness_wait", "readiness_timeout"]
    assert not run["recovery"]["active"] and run["recovery"]["remaining_s"] == 0
    assert run["recovery"]["axes"]["x"]["telemetry_fresh"] is False


@pytest.mark.parametrize(
    "blocker", ["cancel", "control", "identity", "stop", "insert", "fault", "locked", "limits"]
)
def test_hard_change_interrupts_readiness_wait_without_waiting_for_deadline(scan, blocker):
    manager, _, adapter, _ = scan
    clock = clocked(scan)
    stage, move = adapter.stage, adapter.move
    armed = False

    def read():
        value = stage()
        if armed:
            value["motors"][0]["telemetry_fresh"] = False
        if clock() >= 0.3:
            if blocker == "cancel":
                manager.cancel("page")
            elif blocker == "control":
                adapter.control = False
            elif blocker == "identity":
                value["reference_revision"] += 1
            elif blocker == "stop":
                value["stop_epoch"] += 1
            elif blocker == "insert":
                value["motors"][2]["position_rotations"] += 0.1
            elif blocker == "fault":
                value["motors"][0]["fault"] = "encoder_fault"
            elif blocker == "locked":
                value["locked"] = True
            else:
                value["motors"][0]["upper_limit_rotations"] -= 1
        return value

    def moved(*args):
        nonlocal armed
        move(*args)
        armed = True

    adapter.stage, adapter.move = read, moved
    run = wait(manager, start(scan, pause_after=2, initial_autofocus=False))
    assert run["status"] in {"failed", "cancelled"} and clock() < 1, run["message"]
    assert len(adapter.moves) == 1 and not run.get("motion_views")
    assert run["reason"] != "readiness_timeout" and not run["recovery"]["active"]


@pytest.mark.parametrize("status", [401, 403, 404, 409])
def test_read_contract_and_permission_errors_are_not_retried(scan, status):
    manager, _, adapter, _ = scan
    clock = clocked(scan)
    stage = adapter.stage
    armed_at = None
    log_length_at_failure = None

    def read():
        if armed_at is not None:
            raise ServiceError(status, "Read denied or unsupported contract")
        return stage()

    def arm(*args, **kwargs):
        nonlocal armed_at, log_length_at_failure
        armed_at = clock()
        log_length_at_failure = len(manager.current["log"])
        return no_match()

    adapter.stage, manager.matcher = read, arm
    run = wait(manager, start(scan, pause_after=2, initial_autofocus=False))
    assert run["status"] == "failed" and clock() == armed_at
    assert len(adapter.moves) == 1
    assert [entry["code"] for entry in run["log"][log_length_at_failure:]] == ["operation_failed"]


@pytest.mark.parametrize("settles", [False, True])
def test_capture_recovery_and_settlement_share_deadline_without_snapshot_replay(scan, settles):
    manager, _, adapter, _ = scan
    clock = clocked(scan)
    stage, capture = adapter.stage, adapter.capture
    settling, snapped = False, []
    armed_at = None
    sequence = 0

    def read():
        nonlocal sequence
        value = stage()
        sequence += 1
        repeating = settling and not settles
        value.update(seq=1 if repeating else sequence, sampled_at=0.0 if repeating else clock())
        for axis in value["motors"]:
            axis.update(telemetry_age_ms=0, limit_telemetry_age_ms=0)
        if settling and clock() < 3:
            value["motors"][0]["telemetry_fresh"] = False
        return value

    def snap(page, check, *, progress=None, context=None):
        nonlocal settling, armed_at
        settling = True
        if armed_at is None:
            armed_at = clock()
        settle_stage(
            context["stage_reader"], check, progress=progress, clock=clock, sleep=clock.sleep
        )
        # A normal slow snapshot after settlement must not start another readiness timeout.
        for _ in range(110):
            clock.sleep(0.1)
            check()
        snapped.append(clock())
        return capture(page, check, progress=progress, context=context)

    adapter.stage, adapter.capture = read, snap
    run = wait(manager, start(scan, pause_after=2, initial_autofocus=False))
    if settles:
        assert run["status"] == "paused", run["message"]
        assert len(snapped) == 2 and snapped[0] > 14
        assert not adapter.stops
        assert [entry["code"] for entry in run["log"]].count("readiness_recovered") == 4
    else:
        assert run["reason"] == "readiness_timeout", run["message"]
        assert clock() - armed_at == pytest.approx(10)
        assert not snapped and adapter.stops == ["stage", "microscope"]
    assert len(adapter.moves) == (2 if settles else 1) and not adapter.commands


def test_native_command_failure_is_not_retried_as_readiness(scan):
    manager, _, adapter, _ = scan
    clock = clocked(scan)
    calls = []

    def rejected(*args):
        calls.append(True)
        raise ServiceError(502, "Native command outcome unknown")

    adapter.move = rejected
    run = wait(manager, start(scan, pause_after=2, initial_autofocus=False))
    assert run["status"] == "failed" and clock() == 0 and calls == [True]
    assert not run.get("recovery") and not run["can_resume"]
    assert manager.records.load(run["id"])["pending"]["kind"] == "moving"


def test_read_deadline_is_checked_before_accepting_recovered_snapshot(scan):
    manager, _, adapter, _ = scan
    clock = clocked(scan)
    stage = adapter.stage
    armed_at, timeouts = None, []

    def read(*, timeout=None):
        if armed_at is not None:
            timeouts.append(timeout)
            clock.sleep(timeout)
            if clock() - armed_at < 9.9:
                raise TimeoutError("read timed out")
        return stage()

    def arm(*args, **kwargs):
        nonlocal armed_at
        armed_at = clock()
        return no_match()

    adapter.stage, manager.matcher = read, arm
    run = wait(manager, start(scan, pause_after=2, initial_autofocus=False))
    assert run["reason"] == "readiness_timeout" and clock() - armed_at == pytest.approx(10)
    assert 0 < timeouts[-1] < 1 and len(adapter.moves) == 1
