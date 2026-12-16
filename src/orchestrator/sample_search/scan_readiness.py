"""Read-only, bounded sensor recovery for an active automatic search."""

import copy
import inspect
import math
import threading

from labkit.errors import ServiceError
from orchestrator.transfer_motion import AXES, finite, idle, motors
from stage_controller.protocol import ENCODER_COUNTS_PER_ROTATION, ENCODER_NOISE_COUNTS

from .scan_diagnostics import append_log
from .scan_faults import ScanFaultRecovery, fault_axes

TIMEOUT = 10.0
POLL = 0.1
STABLE = 0.5


class ReadinessPending(ValueError):
    def __init__(self, details):
        self.details = details
        messages = [
            f"{axis}: {', '.join(row['issues'])}"
            for axis, row in details["axes"].items()
            if row["issues"]
        ]
        messages.extend(details.get("issues", []))
        super().__init__("; ".join(messages))


class ReadinessTimeout(ValueError):
    def __init__(self, details):
        self.details = details
        super().__init__(f"Sensor readings did not become ready within 10 s. {details['message']}")


def diagnose(stage, microscope, *, moving=False, require_idle=False, reports=False):
    details = {"axes": {}, "issues": [], "stage": {}}
    axes = motors(stage or {})
    for motor, axis in AXES.items():
        value = axes.get(motor, {})
        row = {
            key: value.get(key)
            for key in (
                "telemetry_fresh",
                "telemetry_age_ms",
                "limit_telemetry_age_ms",
                "mode",
                "encoder",
                "fault",
                "position_rotations",
                "tolerance",
                "positioning_ready",
                "cooldown",
            )
        }
        issues = []
        if not value:
            issues.append("missing axis reading")
        else:
            if value.get("telemetry_fresh") is not True:
                issues.append("outdated or missing encoder feedback")
            if value.get("encoder") != "ok":
                issues.append("encoder unavailable")
            if not finite(value.get("position_rotations")):
                issues.append("position unavailable")
            if (not moving or require_idle) and not idle(value):
                issues.append("motion or deceleration still reported")
            if not moving or require_idle:
                cooldown = value.get("cooldown")
                if finite(cooldown) and cooldown > 0:
                    issues.append(f"stage cooldown: {cooldown:.3f} s remaining")
                elif value.get("positioning_ready") is not True:
                    issues.append("waiting for stage positioning readiness")
            if reports and not all(
                finite(value.get(k)) and value[k] >= 0
                for k in (
                    "telemetry_age_ms",
                    "limit_telemetry_age_ms",
                )
            ):
                issues.append("encoder report ages unavailable")
        row["issues"] = issues
        details["axes"][axis] = row
    if stage is None:
        details["issues"].append("stage status read unavailable")
    else:
        details["stage"] = {k: stage.get(k) for k in ("connected", "busy", "seq", "sampled_at")}
        if stage.get("connected") is not True:
            details["issues"].append("stage connection unavailable")
        if (not moving or require_idle) and stage.get("busy"):
            details["issues"].append("stage still busy")
        if reports and (
            type(stage.get("seq")) is not int
            or stage["seq"] < 0
            or not finite(stage.get("sampled_at"))
        ):
            details["issues"].append("report sequence or sample time unavailable")
    if microscope is None:
        details["issues"].append("microscope status read unavailable")
    if details["issues"] or any(row["issues"] for row in details["axes"].values()):
        raise ReadinessPending(details)
    return details


class ScanReadiness:
    position_retries = 10

    def __init__(self, runtime):
        self.runtime = runtime
        self.clock = runtime.manager.clock
        self.sleep = getattr(runtime.manager, "readiness_sleep", None)
        self.started = self.stable_since = None
        self.hold = False
        self.attempts = 0
        self.gap_revision = 0
        self.active = False
        self.previous = None
        self.details = None
        self.latest_ready = None
        self.read_lock = threading.RLock()
        self.fault_lock = threading.RLock()
        self.retry_events = set()
        self.retry_signature = None
        self.feedback_events = set()
        self.feedback_signature = None
        self.faults = ScanFaultRecovery(self)

    def stage_feedback_guard(self, stage):
        """Check the supplied moving snapshot without taking a second stage reading."""
        with self.fault_lock:
            self.faults.observe(stage)
            self.faults.context(stage)

    def stage_fault_recovery(self, stage, *, receipt, operation):
        with self.fault_lock:
            return self.faults.recover(stage, receipt=receipt, operation=operation)

    def stage_retry_guard(self, target):
        """Recheck context, native bounds, and scoped travel before axis dispatch."""
        from .acquisition import stationary
        from .scan_motion import motion_step, next_leg
        from .wizard import validate_targets

        stage, _ = self.runtime.check(require_idle=True)
        if fault_axes(stage):
            return  # The transfer worker verifies its terminal receipt before clearing.
        current = stationary(stage)
        validate_targets(stage, [target])
        direct = getattr(self.runtime, "direct_motion", None)
        if direct is not None:
            if target != direct["target"]:
                raise ValueError("The direct positioning request changed during movement.")
            self.runtime.positioning_leg(current, target, direct["purpose"])
            return
        run = self.runtime.run
        matrix = run["grid"]["mapping"]
        step = motion_step(run)
        planned = getattr(self.runtime, "scan_motion", None)
        if planned is not None:
            if target != planned["target"]:
                raise ValueError("The scan positioning request changed during movement.")
            grid = run["grid"]
            if planned["destination"] != grid["points"][grid["next_index"]]:
                raise ValueError("The scan destination does not match the saved grid position.")
            leg = next_leg(planned["origin"], planned["destination"], matrix, step_px=step)
            if leg["target_rotations"] != target:
                raise ValueError("The scan request does not match its bounded planned segment.")
            # Native success advances this planned segment, even if a later
            # settled encoder sample differs. Do not reconstruct a correction
            # move from that sample before dispatching the next planned target.
            return
        leg = next_leg(
            current,
            target,
            matrix,
            step_px=step,
        )
        # Fresh encoder samples can differ by the existing noise allowance. Use
        # both full matrix columns because the native Y/X path is sequential.
        noise_px = (
            sum(math.hypot(matrix[0][column], matrix[1][column]) for column in range(2))
            * ENCODER_NOISE_COUNTS
            / ENCODER_COUNTS_PER_ROTATION
        )
        if (
            not leg["reaches_target"]
            and leg["path_px"] + leg["remaining_px"] > step + noise_px + 1e-8
        ):
            raise ValueError("The remaining retry move exceeds the calibrated pixel step.")

    def stage_move_progress(self, operation):
        self._feedback_progress(operation)
        retry = operation.get("position_retry")
        if not retry:
            return
        identity = operation["id"]
        with self.runtime.manager.lock:
            changed = False
            for index, row in enumerate(operation.get("position_retry_history") or []):
                key = (identity, index)
                if key in self.retry_events:
                    continue
                self.retry_events.add(key)
                recovered = row.get("outcome") in {"succeeded", "measured_recovery"}
                if row.get("outcome") == "already_at_target" or (
                    row.get("outcome") == "succeeded" and row.get("attempt", 1) <= 1
                ):
                    continue
                message = (
                    f"Stage {row.get('motor')}: position reached on attempt {row.get('attempt')}."
                    if recovered
                    else f"Stage {row.get('motor')}: attempt {row.get('attempt')} failed. "
                    f"{row.get('cause') or 'Position was not confirmed.'}"
                )
                append_log(
                    self.runtime.run,
                    "info" if recovered else "warning",
                    "stage_move_recovered" if recovered else "stage_move_retry",
                    message,
                    details={"operation_id": identity, **copy.deepcopy(row)},
                )
                changed = True
            signature = (identity, repr(retry))
            if signature != self.retry_signature:
                self.retry_signature = signature
                self.runtime.run["movement_retry"] = {
                    "operation_id": identity,
                    **copy.deepcopy(retry),
                }
                if retry.get("retries_used", 0) and operation.get("status") == "moving":
                    self.runtime.run["message"] = (
                        operation.get("message") or "Retrying stage position."
                    )
                changed = True
            if changed:
                self.runtime.records.save(self.runtime.run)

    def _feedback_progress(self, operation):
        value = operation.get("feedback_recovery")
        if not value:
            return
        identity = operation["id"]
        with self.runtime.manager.lock:
            changed = False
            for index, row in enumerate(operation.get("feedback_recovery_history") or []):
                key = (identity, row.get("sequence", index))
                if key in self.feedback_events:
                    continue
                self.feedback_events.add(key)
                event = row.get("event", "waiting")
                append_log(
                    self.runtime.run,
                    "info"
                    if event == "recovered"
                    else "error"
                    if event == "timeout"
                    else "warning",
                    "stage_feedback_" + ("wait" if event == "waiting" else event),
                    row.get("message") or value.get("message") or "Checking stage feedback.",
                    details={"operation_id": identity, **copy.deepcopy(row)},
                )
                changed = True
            self.runtime.run["movement_feedback"] = {
                "operation_id": identity,
                **copy.deepcopy(value),
            }
            if value.get("active"):
                self.runtime.run.update(
                    phase="waiting_for_readings", message=value.get("message", "")
                )
            elif value.get("status") == "recovered" and not self.active:
                self.runtime.run.update(phase="moving", message=operation.get("message", ""))
            # Publish every poll in memory; persist at most once per elapsed second
            # unless an incident starts, ends, or adds evidence to the event log.
            signature = (
                identity,
                value.get("incident_id"),
                value.get("status"),
                bool(value.get("active")),
                int(value.get("elapsed_s", 0)),
            )
            if signature != self.feedback_signature:
                self.feedback_signature = signature
                changed = True
            if changed:
                self.runtime.records.save(self.runtime.run)

    def __call__(self):
        return self.runtime.check()

    def stage_reader(self):
        return self.runtime.check(require_idle=True)[0]

    def microscope_reader(self):
        return self.runtime.check()[1]

    def _read(self, name):
        self.runtime.guard()
        read = getattr(self.runtime.adapter, name)
        remaining = max(0.001, TIMEOUT - (self.clock() - self.started))
        try:
            kwargs = (
                {"timeout": min(1.0, remaining)}
                if "timeout" in inspect.signature(read).parameters
                else {}
            )
            result = read(**kwargs)
            if not isinstance(result, dict):
                return None, "No status object was returned."
            return result, None
        except ServiceError as error:
            if error.status not in {0, 408, 429, 500, 502, 503, 504}:
                raise
            return None, str(error)
        except OSError as error:
            return None, str(error)

    def _publish(self, details, *, event=None, severity="warning"):
        elapsed = max(0.0, self.clock() - self.started)
        value = {
            **copy.deepcopy(details),
            "active": self.active,
            "attempts": self.attempts,
            "elapsed_s": elapsed,
            "remaining_s": max(0.0, TIMEOUT - elapsed),
        }
        with self.runtime.manager.lock:
            self.runtime.run["recovery"] = value
            if self.active:
                self.runtime.run.update(phase="waiting_for_readings", message=value["message"])
            if event:
                append_log(self.runtime.run, severity, event, value["message"], details=value)
                self.runtime.records.save(self.runtime.run)
        return value

    def waiting(self, pending):
        self.stable_since = None
        details = {**pending.details, "reason": "readiness_pending", "message": str(pending)}
        self.details = details
        if not self.active:
            self.previous = {k: self.runtime.run.get(k) for k in ("phase", "message")}
            self.active = True
            self._publish(details, event="readiness_wait")
        else:
            self._publish(details)
        self.expire()

    def expire(self):
        if self.started is not None and self.clock() - self.started >= TIMEOUT:
            if self.details is None:
                self.details = {
                    "axes": {},
                    "reason": "readiness_pending",
                    "message": "Status read exceeded the readiness deadline.",
                }
            self.active = False
            value = self._publish(self.details)
            raise ReadinessTimeout(value)

    def recovered(self):
        if self.active:
            self.active = False
            details = {
                **(self.latest_ready or self.details),
                "reason": "readiness_recovered",
                "message": "Fresh sensor readings recovered. Search continues.",
                "previous_issue": copy.deepcopy(self.details),
            }
            self._publish(details, event="readiness_recovered", severity="info")
            with self.runtime.manager.lock:
                self.runtime.run.update(self.previous)
        self.started = self.stable_since = None
        self.attempts = 0

    def read(self, *, require_idle=False, reports=False):
        # Acquisition polling and the stage retry worker share this stateful
        # readiness timer. Serialize reads so neither resets the other's wait.
        with self.read_lock:
            return self._read_ready(require_idle=require_idle, reports=reports)

    def _read_ready(self, *, require_idle=False, reports=False):
        if self.started is None:
            self.started = self.clock()
        while True:
            self.runtime.guard()
            self.expire()
            self.attempts += 1
            with self.fault_lock:
                stage, stage_error = self._read("stage")
                self.runtime.guard()
                self.expire()
                microscope, microscope_error = self._read("microscope")
                self.runtime.guard()
                faults = self.faults.observe(stage)
                # Hard guards run before retry classification, including partial reads.
                self.faults.context(stage, microscope)
                self.runtime.check_focus(microscope)
                self.expire()
                if faults:
                    if self.runtime.job["moving"]:
                        # Do not race completion or clear before its receipt is known.
                        # Returning here does not admit capture or another command;
                        # the transfer worker owns the outstanding absolute move.
                        return stage, microscope
                    stage = self.faults.recover(stage)
            try:
                details = diagnose(
                    stage,
                    microscope,
                    moving=self.runtime.job["moving"],
                    require_idle=require_idle,
                    reports=reports,
                )
            except ReadinessPending as pending:
                self.gap_revision += 1
                pending.details["read_errors"] = {
                    k: v for k, v in (("stage", stage_error), ("microscope", microscope_error)) if v
                }
                self.waiting(pending)
            else:
                self.latest_ready = copy.deepcopy(details)
                if not self.active:
                    if not self.hold:
                        self.recovered()
                    return stage, microscope
                if self.stable_since is None:
                    self.stable_since = self.clock()
                if self.hold or self.clock() - self.stable_since >= STABLE:
                    if not self.hold:
                        self.recovered()
                    return stage, microscope
                self._publish(
                    {
                        **self.details,
                        "axes": details["axes"],
                        "message": "Readings returned; checking that they stay ready.",
                    }
                )
            delay = min(POLL, max(0.0, TIMEOUT - (self.clock() - self.started)))
            if self.sleep:
                self.sleep(delay)
            else:
                self.runtime.job["cancel"].wait(delay)

    def settlement_progress(self, value):
        report = value.get("settlement", {})
        if report.get("status") == "settled":
            self.expire()
            self.hold = False
            self.recovered()
        elif report.get("status") == "waiting":
            if self.started is None:
                self.started = self.clock()
            stage, _ = self.read(require_idle=True, reports=True)
            details = diagnose(stage, {}, moving=False, reports=True)
            details["issues"] = [value.get("message", "Waiting for settled encoder reports.")]
            self.waiting(ReadinessPending(details))
