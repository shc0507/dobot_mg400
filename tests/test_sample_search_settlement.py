"""Measured stage settlement with deterministic clocks and no equipment commands."""

import copy

import pytest

from orchestrator.sample_search import settlement


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def stage(clock, seq):
    return {
        "instance": "stage-1",
        "reference_revision": 1,
        "stop_epoch": 0,
        "connected": True,
        "seq": seq,
        "sampled_at": clock(),
        "motors": [
            {
                "id": name,
                "position_rotations": 0.0,
                "tolerance": tolerance / 4096,
                "encoder": "ok",
                "telemetry_fresh": True,
                "telemetry_age_ms": 0,
                "limit_telemetry_age_ms": 0,
                "mode": "idle",
                "fault": None,
            }
            for name, tolerance in (("top", 4), ("bottom", 5), ("insert", 6))
        ],
    }


def run(mutator=None, check=lambda: None):
    clock, calls, progress = Clock(), [], []

    def read():
        value = stage(clock, len(calls) + 1)
        if mutator is not None:
            mutator(value, clock, len(calls))
        calls.append(copy.deepcopy(value))
        return value

    def wait():
        return settlement.settle_stage(
            read, check, progress=progress.append, clock=clock, sleep=clock.sleep
        )

    return wait, clock, calls, progress


def test_requires_distinct_reports_over_a_measured_stable_window():
    wait, clock, calls, progress = run()
    value, evidence = wait()
    assert value == calls[-1]
    assert evidence["samples"] >= 3
    assert evidence["stable_seconds"] >= settlement.STABLE_SECONDS
    assert clock() >= settlement.STABLE_SECONDS
    assert evidence["last_seq"] > evidence["first_seq"]
    assert evidence["last_sampled_at"] - evidence["first_sampled_at"] >= 0.5
    assert evidence["tolerance_counts"] == {"x": 4, "y": 5, "insert": 6}
    assert evidence["range_counts"] == {"x": 0, "y": 0, "insert": 0}
    assert progress[-1]["settlement"] == evidence


def test_waits_for_deceleration_then_measures_stability():
    def decelerating(value, clock, index):
        value["motors"][0]["position_rotations"] = min(index, 4) / 4096
        if clock() < 0.2:
            value["busy"] = True
            value["motors"][0]["mode"] = "decelerating"

    wait, clock, _, progress = run(decelerating)
    value, evidence = wait()
    assert clock() >= 0.7
    assert value["motors"][0]["position_rotations"] == 4 / 4096
    assert evidence["first_sampled_at"] >= 0.2
    assert any("deceleration" in update["message"] for update in progress)


def test_span_uses_native_tolerance_and_resets_when_drift_accumulates():
    def drift(value, clock, index):
        value["motors"][0]["position_rotations"] = min(index, 8) / 4096

    wait, _, _, _ = run(drift)
    _, evidence = wait()
    assert evidence["first_seq"] == 6  # 5 counts exceed Top's 4-count tolerance.
    assert evidence["range_counts"]["x"] == 3


@pytest.mark.parametrize("source", ["seq", "telemetry_age_ms", "limit_telemetry_age_ms"])
def test_repeated_reports_cannot_satisfy_settlement(source):
    def repeat(value, clock, index):
        if source == "seq":
            value["seq"] = 1
        else:
            for axis in value["motors"]:
                axis[source] = round(clock() * 1000)

    wait, clock, _, _ = run(repeat)
    with pytest.raises(ValueError, match="timed out.*distinct fresh encoder reports"):
        wait()
    assert clock() == pytest.approx(settlement.SETTLE_TIMEOUT)


def test_client_elapsed_time_alone_does_not_establish_measured_duration():
    def slow_samples(value, clock, index):
        value["sampled_at"] = clock() / 100

    wait, _, _, _ = run(slow_samples)
    with pytest.raises(ValueError, match="timed out"):
        wait()


def test_two_fresh_reports_over_the_full_duration_are_not_enough():
    def two(value, clock, index):
        value["seq"] = 1 if clock() < 0.6 else 2

    wait, _, _, _ = run(two)
    with pytest.raises(ValueError, match="timed out"):
        wait()


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("telemetry_fresh", False, "healthy"),
        ("encoder", "stale", "healthy"),
        ("fault", "encoder_fault", "healthy"),
        ("tolerance", None, "tolerance"),
        ("telemetry_age_ms", None, "report ages"),
    ],
)
def test_unavailable_or_invalid_measurements_fail(field, value, message):
    def fail(state, clock, index):
        state["motors"][0][field] = value

    wait, _, _, _ = run(fail)
    with pytest.raises(ValueError, match=message):
        wait()


@pytest.mark.parametrize(
    "field,value", [("instance", "new"), ("reference_revision", 2), ("stop_epoch", 1)]
)
def test_identity_reference_and_stop_changes_abort(field, value):
    def change(state, clock, index):
        if index:
            state[field] = value

    wait, _, _, _ = run(change)
    with pytest.raises(ValueError, match="changed during settlement"):
        wait()


def test_insert_remains_fixed_while_xy_may_settle():
    def moved(state, clock, index):
        if index:
            state["motors"][2]["position_rotations"] = 7 / 4096

    wait, _, _, _ = run(moved)
    with pytest.raises(ValueError, match="Insert moved"):
        wait()


def test_check_cancels_before_window_completes():
    checks = []

    def check():
        checks.append(True)
        if len(checks) >= 5:
            raise ValueError("control lost")

    wait, clock, _, _ = run(check=check)
    with pytest.raises(ValueError, match="control lost"):
        wait()
    assert clock() < settlement.STABLE_SECONDS
