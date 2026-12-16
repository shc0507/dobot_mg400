"""Opt-in retries for confirmed absolute-position misses through Sample Transfer."""

import copy
import re
import time

from orchestrator.transfer_motion import (
    AXES,
    SPEED,
    finite,
    fresh,
    idle,
    motors,
    reached,
    target_ready,
)

MAX_RETRIES = 10
READINESS_TIMEOUT = 10.0
RETRY_DELAY = 0.15
NATIVE_MISS = "Motor stopped without reaching the requested position."
COOLDOWN_REFUSAL = "Wait for the stage cooldown to finish."
# The encoder stage service names the axis: "Wait for bottom's 1 second cooldown to finish."
AXIS_COOLDOWN_REFUSAL = re.compile(
    rf"Wait for ({'|'.join(AXES)})'s \d+(\.\d+)? seconds? cooldown to finish\."
)


def cooldown_refusal(error):
    """True for the stage service's cooldown refusal text, legacy or per axis."""
    return isinstance(error, str) and (
        error == COOLDOWN_REFUSAL or AXIS_COOLDOWN_REFUSAL.fullmatch(error) is not None
    )


class PositionMiss(ValueError):
    """A matching completed command failed to reach its absolute encoder target."""

    def __init__(self, message, actual=None, last=None):
        super().__init__(message)
        self.actual = actual
        self.last = last


class RecoveredStageFault(PositionMiss):
    """A terminal owned move fault was cleared; preserve verified completion."""

    def __init__(self, message, actual=None, last=None, *, completed=False):
        super().__init__(message, actual, last)
        self.completed = completed


class RetryExhausted(ValueError):
    pass


def _guard(operation):
    callback = operation.get("retry_guard")
    if callback is not None:
        callback()


def _progress(manager, operation, **values):
    with manager.lock:
        operation["position_retry"].update(values)
        state = operation["position_retry"]
        operation.update(
            phase="position_retry" if state["attempt"] > 1 else "moving",
            message=(
                f"{state['motor']}: attempt {state['attempt']} of {state['limit'] + 1}; "
                f"{state['outcome']}."
            ),
        )


def _ready(manager, operation, motor, target, fixed_positions, previous=None):
    deadline = time.monotonic() + READINESS_TIMEOUT
    while True:
        _guard(operation)
        stage = manager._stage(operation)
        axes = motors(stage)
        if stage.get("fault") or stage.get("locked"):
            raise ValueError("The stage is faulted or locked. Position retry was stopped.")
        if set(axes) != set(AXES):
            raise ValueError("Stage axes are unavailable. Position retry was stopped.")
        for name, axis in axes.items():
            if axis.get("encoder") not in (None, "ok"):
                raise ValueError(
                    f"Stage {name} encoder is not healthy. Position retry was stopped."
                )
            bounds = [axis.get("lower_limit_rotations"), axis.get("upper_limit_rotations")]
            if bounds != operation["retry_limits"][name]:
                raise ValueError("Stage travel limits changed. Position retry was stopped.")
            measured = (
                stage.get("connected") is True
                and axis.get("telemetry_fresh") is True
                and axis.get("encoder") == "ok"
                and finite(axis.get("position_rotations"))
            )
            if name != motor and measured and not reached(axis, fixed_positions[name]):
                raise ValueError("Another stage axis changed position. Position retry was stopped.")
        if previous is not None:
            latest = stage.get("last_command") or {}
            if any(
                latest.get(key) != previous.get(key) for key in ("id", "action", "client", "result")
            ):
                raise ValueError(
                    "The stage command changed before retry. No further attempt was sent."
                )
        if any(axis.get("fault") not in (None, "none") for axis in axes.values()):
            recover = operation.get("fault_recovery")
            if recover is None:
                raise ValueError("The stage is faulted or locked. Position retry was stopped.")
            last = stage.get("last_command") or {}
            if last and last.get("result") not in {"ok", "failed", "rejected"}:
                raise ValueError("The stage command outcome is unknown. The fault is not cleared.")
            stage = recover(stage, receipt=None, operation=operation)
            manager._check(operation)
            manager._stage_context(operation, stage)
            previous = copy.deepcopy(stage.get("last_command") or {})
            axes = motors(stage)
            if any(axis.get("fault") not in (None, "none") for axis in axes.values()):
                raise ValueError("Stage fault recovery did not clear all axis faults.")
        ready = all(
            fresh(stage, axis)
            and idle(axis)
            and finite(axis.get("cooldown", 0))
            and axis.get("cooldown", 0) <= 0
            for axis in axes.values()
        )
        if ready and target_ready(stage, motor, target):
            _guard(operation)
            manager._check(operation)
            return stage
        if time.monotonic() >= deadline:
            raise ValueError(
                "Stage retry readiness was not confirmed within 10 seconds. "
                "Wait for fresh, healthy, stationary readings and cooldown completion."
            )
        operation["cancelled"].wait(0.05)


def _receipt(result, operation):
    if not all(
        isinstance(result.get(key), str) and result[key].strip()
        for key in ("command_id", "instance", "client")
    ):
        raise ValueError(
            "The stage returned no verifiable command receipt. The move is not retried."
        )
    if result["instance"] != operation["instance"]:
        raise ValueError(
            "The stage process changed during command admission. The move is not retried."
        )


def position_with_retries(manager, operation, motor, target, initial_stage):
    limit = operation["position_retries"]
    fixed_positions = {
        name: axis.get("position_rotations") for name, axis in motors(initial_stage).items()
    }
    previous = None
    with manager.lock:
        operation["position_retry"] = {
            "limit": limit,
            "attempt": 1,
            "retries_used": 0,
            "motor": motor,
            "target_rotations": target,
            "last_cause": None,
            "outcome": "waiting",
            "command_id": None,
        }
    for attempt in range(1, limit + 2):
        _progress(
            manager,
            operation,
            attempt=attempt,
            retries_used=attempt - 1,
            outcome="waiting",
            command_id=None,
        )
        if attempt > 1:
            operation["cancelled"].wait(RETRY_DELAY)
        stage = _ready(manager, operation, motor, target, fixed_positions, previous)
        axis = motors(stage)[motor]
        if reached(axis, target):
            with manager.lock:
                operation["position_retry_history"].append(
                    {
                        "motor": motor,
                        "target_rotations": target,
                        "attempt": attempt - 1,
                        "command_id": (previous or {}).get("id"),
                        "outcome": "measured_recovery" if attempt > 1 else "already_at_target",
                        "cause": None,
                        "actual_rotations": axis["position_rotations"],
                        "timestamp": time.time(),
                    }
                )
            _progress(
                manager,
                operation,
                attempt=attempt - 1,
                retries_used=max(0, attempt - 2),
                command_id=(previous or {}).get("id"),
                outcome="succeeded",
            )
            return
        params = {
            "motor": motor,
            "position": target,
            "speed": min(SPEED, axis.get("max_speed", SPEED)),
            "stop_epoch": operation["stop_epoch"],
            "expected_instance": operation["instance"],
            "expected_reference_revision": operation["reference_revision"],
        }
        _guard(operation)
        manager._check(operation)
        _progress(manager, operation, outcome="moving")
        result = manager.adapter.position(operation["page"], **params)
        identifier = result.get("command_id")
        _progress(manager, operation, command_id=identifier)
        failure = None
        actual = None
        recovered_fault = False
        recovery_cause = None
        cooldown = False
        if (
            result.get("outcome") == "refused"
            and result.get("status") == 409
            and cooldown_refusal(result.get("error"))
        ):
            failure, cooldown = result["error"], True
            previous = copy.deepcopy(stage.get("last_command") or {})
        elif result.get("outcome") != "accepted":
            raise ValueError(
                result.get("error")
                or "The stage command outcome is unknown. The move is not retried."
            )
        else:
            _receipt(result, operation)
            try:
                manager._wait(
                    operation,
                    motor,
                    target,
                    identifier,
                    receipt=result,
                    fixed_positions=fixed_positions,
                    previous_command=stage.get("last_command"),
                )
            except PositionMiss as error:
                failure, actual = str(error), error.actual
                previous = copy.deepcopy(error.last or {})
                recovered_fault = isinstance(error, RecoveredStageFault)
                if recovered_fault:
                    recovery_cause = str(error)
                    if error.completed:
                        failure = None
        with manager.lock:
            operation["position_retry_history"].append(
                {
                    "motor": motor,
                    "target_rotations": target,
                    "attempt": attempt,
                    "command_id": identifier,
                    "outcome": "fault_recovered"
                    if recovered_fault
                    else "target_not_reached"
                    if failure == NATIVE_MISS
                    else "cooldown_refused"
                    if cooldown
                    else "target_not_reached"
                    if failure
                    else "succeeded",
                    "cause": recovery_cause or failure,
                    "actual_rotations": actual,
                    "timestamp": time.time(),
                }
            )
        if failure is None:
            _progress(manager, operation, outcome="succeeded")
            return
        _progress(manager, operation, last_cause=failure, outcome="waiting")
        if attempt == limit + 1:
            _progress(manager, operation, outcome="exhausted")
            raise RetryExhausted(
                f"Stage {motor} did not reach {target:g} rotations after {attempt} "
                f"attempts ({limit} retries). Last cause: {failure}"
            )


def failure_details(operation, error):
    retry = operation.get("position_retry") or {}
    code = getattr(error, "code", None) or (
        "stage_retry_exhausted" if isinstance(error, RetryExhausted) else "stage_move_failed"
    )
    return {
        "code": code,
        "message": str(error),
        "motor": operation.get("motor"),
        "target_rotations": operation.get("target_rotations"),
        "attempts": retry.get("attempt", 1),
        "retry_limit": operation.get("position_retries", 0),
        "command_id": retry.get("command_id"),
        "retry": copy.deepcopy(retry),
        "details": copy.deepcopy(getattr(error, "details", None)),
        "feedback_recovery": copy.deepcopy(operation.get("feedback_recovery")),
    }
