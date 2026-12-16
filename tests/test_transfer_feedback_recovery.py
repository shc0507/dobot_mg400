"""Accepted stage moves recover reads without resending an unknown physical result."""

import copy
import json
import threading
import time
from types import SimpleNamespace

import pytest
from test_console_sample_transfer import PAGE
from test_transfer_position_retries import RetryAdapter

from labkit.errors import ServiceError
from orchestrator import transfer_feedback
from orchestrator.web.sample_transfer import SampleTransfer


class FeedbackAdapter(RetryAdapter):
    def __init__(self, script=(), **options):
        super().__init__(**options)
        self.script = list(script)
        self.hook = None
        self.timeouts = []

    def stage_state(self, page, *, timeout=None):
        stage = super().stage_state(page)
        if self.calls:
            self.timeouts.append(timeout)
            callback = self.script.pop(0) if self.script else self.hook
            if callback is not None:
                stage = callback(stage)
        return stage


def mutate(motor, **values):
    def changed(stage):
        next(row for row in stage["motors"] if row["id"] == motor).update(values)
        return stage

    return changed


def run(adapter, *, retries=10, guard=None, target=None):
    manager = SampleTransfer(SimpleNamespace(), adapter)
    manager.start_coordinates(
        PAGE,
        target or {"x": 2, "y": 5},
        position_retries=retries,
        feedback_guard=guard,
    )
    assert manager.operation["done"].wait(3)
    return manager, manager.operation_state(PAGE)


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(transfer_feedback, "FEEDBACK_TIMEOUT", 0.15)
    monkeypatch.setattr(transfer_feedback, "POLL_INTERVAL", 0.005)


@pytest.mark.parametrize("motor", ["bottom", "top", "insert"])
def test_each_axis_stale_feedback_recovers_same_accepted_command(motor):
    stale = mutate(motor, telemetry_fresh=False, telemetry_age_ms=2500)
    adapter = FeedbackAdapter([stale, stale])
    _, result = run(adapter)
    assert result["status"] == "completed"
    assert len(adapter.calls) == 1 and adapter.stops == 0
    recovery = result["feedback_recovery"]
    assert recovery["status"] == "recovered" and not recovery["active"]
    assert recovery["attempts"] == 2
    events = result["feedback_recovery_history"]
    assert [row["event"] for row in events] == ["waiting", "recovered"]
    assert [row["sequence"] for row in events] == [1, 2]
    assert len({row["incident_id"] for row in events}) == 1
    coordinate = {"top": "x", "bottom": "y", "insert": "insert"}[motor]
    assert recovery["first_bad"]["axes"][coordinate]["telemetry_age_ms"] == 2500
    assert recovery["latest_bad"]["axes"][coordinate]["telemetry_fresh"] is False
    assert recovery["recovered_snapshot"]["last_command"]["id"] == recovery["command_id"]
    assert all(0 < timeout <= 1 for timeout in adapter.timeouts if timeout is not None)


def test_recovery_accepts_fresh_commanded_axis_still_moving():
    adapter = FeedbackAdapter()
    adapter.finish_move.clear()
    adapter.script = [
        mutate("top", telemetry_fresh=False),
        lambda stage: stage,
        lambda stage: adapter.finish_move.set() or stage,
    ]
    seen_modes = []

    def guard(stage):
        if stage is not None:
            seen_modes.append(stage["motors"][1]["mode"])

    _, result = run(adapter, guard=guard)
    assert result["status"] == "completed" and "moving" in seen_modes
    assert len(adapter.calls) == 1 and adapter.stops == 0


@pytest.mark.parametrize("kind", ["missing_axis", "nonfinite", "missing_encoder", "unavailable"])
def test_transient_missing_fields_recover_without_dispatch(kind):
    def incomplete(stage):
        if kind == "missing_axis":
            stage["motors"] = [row for row in stage["motors"] if row["id"] != "top"]
        elif kind == "nonfinite":
            mutate("top", position_rotations=float("nan"))(stage)
        elif kind == "missing_encoder":
            next(row for row in stage["motors"] if row["id"] == "top").pop("encoder")
        else:
            mutate("top", encoder="unavailable")(stage)
        return stage

    adapter = FeedbackAdapter([incomplete])
    _, result = run(adapter)
    assert result["status"] == "completed" and len(adapter.calls) == 1
    json.dumps(result, allow_nan=False)
    assert result["feedback_recovery"]["first_bad"]["axes"]["x"]["issues"]


@pytest.mark.parametrize("kind", ["timeout", "oserror", "http503", "none", "disconnected"])
def test_unavailable_status_reads_recover_with_identical_receipt(kind):
    def unavailable(stage):
        if kind == "timeout":
            raise TimeoutError("read timed out")
        if kind == "oserror":
            raise OSError("temporary transport error")
        if kind == "http503":
            raise ServiceError(503, "status unavailable")
        if kind == "none":
            return None
        return {**stage, "connected": False}

    adapter = FeedbackAdapter([unavailable])
    _, result = run(adapter)
    assert result["status"] == "completed" and len(adapter.calls) == 1
    assert result["feedback_recovery"]["first_bad"]["issues"]


def test_stale_then_known_native_miss_uses_existing_retry_only_after_recovery():
    adapter = FeedbackAdapter(
        [mutate("top", telemetry_fresh=False), mutate("top", telemetry_fresh=False)],
        failures=1,
    )
    _, result = run(adapter)
    assert result["status"] == "completed" and len(adapter.calls) == 2
    assert result["feedback_recovery"]["command_id"] != result["position_retry"]["command_id"]
    assert result["feedback_recovery"]["recovered_snapshot"]["last_command"]["result"] == "failed"
    assert result["position_retry_history"][0]["outcome"] == "target_not_reached"
    assert adapter.stops == 0


@pytest.mark.parametrize("kind", ["stale", "read_error", "missing_receipt", "nonfinite"])
def test_persistent_unavailable_feedback_times_out_with_evidence_and_no_resend(kind):
    def unavailable(stage):
        if kind == "read_error":
            raise TimeoutError("read timed out")
        if kind == "missing_receipt":
            return {**stage, "last_command": None}
        return mutate(
            "insert",
            telemetry_fresh=False,
            telemetry_age_ms=9999,
            position_rotations=float("inf") if kind == "nonfinite" else 4,
        )(stage)

    adapter = FeedbackAdapter()
    adapter.hook = unavailable
    _, result = run(adapter)
    assert result["status"] == "failed" and result["error_code"] == "stage_feedback_timeout"
    assert len(adapter.calls) == 1 and adapter.stops == 1
    details = result["failure"]["details"]
    assert details["status"] == "timeout" and details["remaining_s"] == 0
    assert details["first_bad"] and details["latest_bad"]
    assert details["command_id"] == result["position_retry"]["command_id"]
    assert result["position_retry_history"] == []
    assert [row["event"] for row in result["feedback_recovery_history"]] == ["waiting", "timeout"]
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(
    "kind",
    [
        "fault",
        "locked",
        "stage_fault",
        "offline",
        "magnet",
        "untrusted",
        "reference",
        "instance",
        "stop",
        "lease",
        "limits",
        "insert",
        "other_motion",
        "receipt_client",
        "receipt_action",
        "replacement",
        "unknown_result",
    ],
)
def test_hard_change_during_read_recovery_aborts_without_resending(kind):
    adapter = FeedbackAdapter()

    def hard_change(stage):
        if kind in {"fault", "offline", "magnet", "untrusted"}:
            values = {"fault": "tracking"} if kind == "fault" else {"encoder": kind}
            return mutate("top", **values)(stage)
        if kind in {"locked", "stage_fault"}:
            stage["locked" if kind == "locked" else "fault"] = True
        elif kind in {"reference", "instance"}:
            stage["reference_revision" if kind == "reference" else "instance"] = "changed"
        elif kind == "stop":
            stage["stop_epoch"] += 1
        elif kind == "lease":
            adapter.control = False
        elif kind == "limits":
            mutate("top", upper_limit_rotations=11)(stage)
        elif kind == "insert":
            mutate("insert", position_rotations=4.5)(stage)
        elif kind == "other_motion":
            mutate("top", mode="moving")(stage)
        elif kind == "receipt_client":
            stage["last_command"]["client"] = "foreign"
        elif kind == "receipt_action":
            stage["last_command"]["action"] = "move_guarded"
        elif kind == "replacement":
            stage["last_command"]["id"] = "foreign"
        else:
            stage["last_command"]["result"] = "unknown"
        return stage

    adapter.script = [mutate("top", telemetry_fresh=False), hard_change]
    _, result = run(adapter)
    assert result["status"] in {"failed", "stopped"}
    assert len(adapter.calls) == 1
    assert result["error_code"] != "stage_feedback_timeout"
    assert result["feedback_recovery"]["status"] == "aborted"
    assert [row["event"] for row in result["feedback_recovery_history"]] == ["waiting", "aborted"]


def test_explicit_native_failure_is_not_hidden_by_bad_feedback():
    def failed(stage):
        mutate("top", telemetry_fresh=False)(stage)
        stage["last_command"].update(result="failed", message="Native controller refused motion.")
        return stage

    adapter = FeedbackAdapter([failed])
    _, result = run(adapter)
    assert "Native controller refused" in result["message"]
    assert (
        result["feedback_recovery"]["terminal_details"]["snapshot"]["last_command"]["result"]
        == "failed"
    )
    assert len(adapter.calls) == 1


def test_context_guard_uses_rejected_snapshot_and_aborts_without_another_read():
    adapter = FeedbackAdapter([mutate("top", telemetry_fresh=False)])
    snapshots = []

    def guard(stage):
        if stage is not None:
            snapshots.append(copy.deepcopy(stage))
            raise ValueError("The selected calibration changed.")

    _, result = run(adapter, guard=guard)
    assert "calibration changed" in result["message"]
    assert len(snapshots) == 1 and snapshots[0]["motors"][0]["telemetry_fresh"] is False
    assert len(adapter.calls) == 1 and len(adapter.timeouts) == 1


def test_operator_cancel_wakes_feedback_wait_and_no_replay():
    adapter = FeedbackAdapter()
    entered = threading.Event()

    def bad(stage):
        entered.set()
        return mutate("top", telemetry_fresh=False)(stage)

    adapter.hook = bad
    manager = SampleTransfer(SimpleNamespace(), adapter)
    manager.start_coordinates(PAGE, {"x": 2, "y": 5}, position_retries=10)
    assert entered.wait(1)
    manager.cancel(PAGE)
    assert manager.operation["done"].wait(2)
    assert manager.operation_state(PAGE)["status"] == "stopped"
    assert len(adapter.calls) == 1


def test_default_manual_wait_still_fails_immediately_without_recovery():
    adapter = FeedbackAdapter([mutate("bottom", telemetry_fresh=False)])
    _, result = run(adapter, retries=0)
    assert result["status"] == "failed" and "encoder feedback" in result["message"]
    assert result["feedback_recovery"] is None
    assert len(adapter.calls) == 1


def test_healthy_response_after_recovery_deadline_cannot_accept_completion():
    def late(stage):
        time.sleep(0.18)
        return stage

    adapter = FeedbackAdapter([mutate("top", telemetry_fresh=False), late])
    _, result = run(adapter)
    assert result["error_code"] == "stage_feedback_timeout" and len(adapter.calls) == 1
    details = result["failure"]["details"]
    assert details["latest_bad"]["axes"]["x"]["telemetry_fresh"] is False
    assert details["terminal_details"]["axes"]["x"]["telemetry_fresh"] is True
    assert details["remaining_s"] == 0


@pytest.mark.parametrize("error", [ServiceError(401, "denied"), ValueError("invalid response")])
def test_nontransient_status_errors_fail_without_read_recovery(error):
    def failed(stage):
        raise error

    adapter = FeedbackAdapter([failed])
    _, result = run(adapter)
    assert result["status"] == "failed" and str(error) in result["message"]
    assert result["error_code"] != "stage_feedback_timeout"
    assert len(adapter.calls) == 1 and len(adapter.timeouts) == 1
    assert result["feedback_recovery"]["status"] == "aborted"


def test_later_native_fault_preserves_new_diagnostics_after_a_recovery():
    adapter = FeedbackAdapter(
        [
            mutate("top", telemetry_fresh=False),
            lambda stage: stage,
            mutate("insert", fault="tracking"),
        ]
    )
    adapter.finish_move.clear()
    _, result = run(adapter)
    assert result["status"] == "failed" and "insert axis fault" in result["message"]
    assert len(adapter.calls) == 1
    events = result["feedback_recovery_history"]
    assert [row["event"] for row in events] == ["waiting", "recovered", "aborted"]
    assert events[0]["incident_id"] != events[-1]["incident_id"]
    assert result["feedback_recovery"]["message"] == result["message"]
    assert result["feedback_recovery"]["terminal_details"]["axes"]["insert"]["fault"] == "tracking"
