"""Read-only recovery while an identified stage command remains in flight."""

import copy
import inspect
import math
import time
from uuid import uuid4

from labkit.errors import ServiceError
from orchestrator.transfer_motion import AXES, finite, fresh, idle, reached
from orchestrator.transfer_retry import NATIVE_MISS

FEEDBACK_TIMEOUT = 10.0
POLL_INTERVAL = 0.05
HISTORY_LIMIT = 1000


class StageFeedbackTimeout(ValueError):
    code = "stage_feedback_timeout"

    def __init__(self, details):
        self.details = copy.deepcopy(details)
        super().__init__(
            "Stage feedback did not recover within 10 seconds while waiting for the "
            f"accepted command. No movement was resent. {details['message']}"
        )


def _safe(value):
    """Keep rejected nonfinite telemetry explicit in JSON diagnostics."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(item) for item in value]
    return value


def diagnostics(stage, axes, error=None):
    result = {"axes": {}, "issues": [], "snapshot": _safe(copy.deepcopy(stage))}
    if error is not None:
        result["read_error"] = {"type": type(error).__name__, "message": str(error)}
    if stage is None:
        result["issues"].append("stage status read unavailable")
    elif stage.get("connected") is not True:
        result["issues"].append("stage connection unavailable")
    for motor, coordinate in AXES.items():
        axis = axes.get(motor, {})
        row = _safe(copy.deepcopy(axis))
        issues = []
        if not axis:
            issues.append("axis reading missing")
        else:
            if axis.get("telemetry_fresh") is not True:
                issues.append("outdated or missing encoder feedback")
            if axis.get("encoder") != "ok":
                issues.append("encoder reading unavailable")
            if not finite(axis.get("position_rotations")):
                issues.append("position unavailable")
            if not axis.get("mode"):
                issues.append("motion state unavailable")
            if not finite(axis.get("tolerance")) or axis.get("tolerance", 0) <= 0:
                issues.append("position tolerance unavailable")
            if not finite(axis.get("cooldown", 0)):
                issues.append("cooldown unavailable")
        row.update(motor=motor, issues=issues)
        result["axes"][coordinate] = row
    return result


class CompletionFeedback:
    """Poll only; the caller retains responsibility for interpreting the same receipt."""

    def __init__(self, manager, operation, motor, target, receipt, fixed, previous):
        self.manager, self.operation = manager, operation
        self.motor, self.target, self.receipt = motor, target, receipt
        self.fixed, self.previous = fixed, previous or {}
        self.started = None
        self.state = None
        self.last_details = None
        self.seen_receipt = False
        self.timed_read = "timeout" in inspect.signature(manager.adapter.stage_state).parameters

    def _guard(self, stage):
        self.manager._check(self.operation)
        callback = self.operation.get("feedback_guard")
        if callback is not None:
            callback(stage)
        self.manager._check(self.operation)

    def _event(self, event):
        with self.manager.lock:
            sequence = self.operation.get("feedback_sequence", 0) + 1
            self.operation["feedback_sequence"] = sequence
            history = self.operation.setdefault("feedback_recovery_history", [])
            history.append({"sequence": sequence, "event": event, **copy.deepcopy(self.state)})
            del history[:-HISTORY_LIMIT]

    def _publish(self):
        with self.manager.lock:
            self.operation["feedback_recovery"] = copy.deepcopy(self.state)

    def _bad(self, details, read_started=None):
        now = time.monotonic()
        messages = list(details["issues"])
        messages.extend(
            f"{name}: {', '.join(axis['issues'])}"
            for name, axis in details["axes"].items()
            if axis["issues"]
        )
        message = "; ".join(messages)
        first = self.started is None
        if first:
            self.started = now if read_started is None else read_started
            self.state = {
                "active": True,
                "status": "waiting",
                "incident_id": uuid4().hex,
                "started_at": time.time(),
                "timeout_s": FEEDBACK_TIMEOUT,
                "motor": self.motor,
                "target_rotations": self.target,
                "command_id": self.receipt["command_id"],
                "receipt": copy.deepcopy(self.receipt),
                "attempts": 0,
                "first_bad": copy.deepcopy(details),
            }
        self.state.update(
            attempts=self.state["attempts"] + 1,
            elapsed_s=max(0, now - self.started),
            remaining_s=max(0, FEEDBACK_TIMEOUT - (now - self.started)),
            message=message,
            latest_bad=copy.deepcopy(details),
        )
        if self.state["remaining_s"] <= 0:
            self._timeout()
        self._publish()
        if first:
            self._event("waiting")

    def _timeout(self):
        self.state.update(
            active=False,
            status="timeout",
            elapsed_s=max(0, time.monotonic() - self.started),
            remaining_s=0,
            terminal_details=copy.deepcopy(self.last_details),
        )
        self._publish()
        self._event("timeout")
        raise StageFeedbackTimeout(self.state)

    def _healthy(self, stage):
        if self.started is not None:
            self.state.update(
                active=False,
                status="recovered",
                elapsed_s=max(0, time.monotonic() - self.started),
                remaining_s=max(0, FEEDBACK_TIMEOUT - (time.monotonic() - self.started)),
                message="Fresh stage feedback recovered. Following the same accepted command.",
                recovered_snapshot=_safe(copy.deepcopy(stage)),
            )
            self._publish()
            self._event("recovered")
            self.started = None

    def _hard_checks(self, stage, axes):
        self.manager._stage_context(self.operation, stage)
        if stage.get("fault") or stage.get("locked"):
            raise ValueError("The stage is faulted or locked. The move was stopped.")
        for name, axis in axes.items():
            if axis.get("fault") not in (None, "none"):
                raise ValueError(f"Stage {name} axis fault: {axis['fault']}.")
            if axis.get("encoder") in {"offline", "magnet", "untrusted"}:
                raise ValueError(f"Stage {name} encoder is not healthy: {axis['encoder']}.")
            bounds = [axis.get("lower_limit_rotations"), axis.get("upper_limit_rotations")]
            if bounds != self.operation["retry_limits"].get(name):
                raise ValueError("Stage travel limits changed during the move.")
            if name != self.motor:
                if axis.get("mode") and not idle(axis):
                    raise ValueError("Another stage axis moved during the move.")
                if fresh(stage, axis) and not reached(axis, self.fixed[name]):
                    raise ValueError("Another stage axis changed position during the move.")
        last = stage.get("last_command") or {}
        if last.get("id") == self.receipt["command_id"]:
            self.seen_receipt = True
            if last.get("client") != self.receipt["client"] or last.get("action") != (
                "move_to_position_guarded"
            ):
                raise ValueError("The stage command identity changed. The move is not retried.")
            if last.get("result") == "stopped":
                self.operation["cancelled"].set()
                self.manager._check(self.operation)
            if last.get("result") not in (None, "pending", "running", "ok") and not (
                last.get("result") == "failed" and last.get("message") == NATIVE_MISS
            ):
                raise ValueError(last.get("message") or "The stage command result is unknown.")
        elif last and (self.seen_receipt or last.get("id") != self.previous.get("id")):
            raise ValueError("Another command replaced the accepted stage command.")

    def read(self):
        try:
            return self._read()
        except Exception as error:
            if isinstance(error, StageFeedbackTimeout):
                raise
            if self.state is None or not self.state["active"]:
                self.state = {
                    "active": True,
                    "status": "waiting",
                    "incident_id": uuid4().hex,
                    "motor": self.motor,
                    "target_rotations": self.target,
                    "command_id": self.receipt["command_id"],
                    "receipt": copy.deepcopy(self.receipt),
                    "attempts": 0,
                    "remaining_s": FEEDBACK_TIMEOUT,
                    "elapsed_s": 0,
                    "first_bad": copy.deepcopy(self.last_details),
                    "latest_bad": copy.deepcopy(self.last_details),
                    "message": str(error),
                }
            if self.state and self.state["active"]:
                self.state.update(
                    active=False,
                    status="aborted",
                    message=str(error),
                    abort_cause=str(error),
                    terminal_details=copy.deepcopy(self.last_details),
                )
                self._publish()
                self._event("aborted")
            raise

    def _read(self):
        while True:
            self._guard(None)
            if self.started is not None and time.monotonic() - self.started >= FEEDBACK_TIMEOUT:
                self._timeout()
            stage = error = None
            read_started = time.monotonic()
            try:
                options = {}
                if self.timed_read:
                    remaining = (
                        FEEDBACK_TIMEOUT - (time.monotonic() - self.started)
                        if self.started is not None
                        else FEEDBACK_TIMEOUT
                    )
                    options["timeout"] = max(0.001, min(1.0, remaining))
                stage = self.manager.adapter.stage_state(self.operation["page"], **options)
            except Exception as caught:
                self.manager._check(self.operation)
                self.last_details = diagnostics(None, {}, caught)
                transient = isinstance(caught, OSError) or (
                    isinstance(caught, ServiceError)
                    and caught.status in (0, 408, 429, 500, 502, 503, 504)
                )
                if not transient:
                    raise
                error = caught
            self.manager._check(self.operation)
            stage = stage if isinstance(stage, dict) and stage else None
            axes = {
                item["id"]: item
                for item in ((stage or {}).get("motors") or [])
                if isinstance(item, dict) and item.get("id") in AXES
            }
            details = diagnostics(stage, axes, error)
            self.last_details = details
            if stage is not None:
                self._hard_checks(stage, axes)
            self._guard(stage)
            if self.started is not None and time.monotonic() - self.started >= FEEDBACK_TIMEOUT:
                self._timeout()
            last = (stage or {}).get("last_command") or {}
            if last.get("id") != self.receipt["command_id"]:
                details["issues"].append("accepted command completion is not yet reported")
            if details["issues"] or any(axis["issues"] for axis in details["axes"].values()):
                self._bad(details, read_started)
                self.operation["cancelled"].wait(POLL_INTERVAL)
                continue
            self._healthy(stage)
            return stage
