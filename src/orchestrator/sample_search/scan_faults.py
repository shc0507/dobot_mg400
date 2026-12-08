"""Clear confirmed native faults through the existing handler during a search."""

import copy
import inspect
from uuid import uuid4

from labkit.errors import ServiceError
from orchestrator.transfer_motion import AXES, finite, idle, motors, reached

from .acquisition import stage_binding
from .match_jobs import now
from .scan_diagnostics import append_log

NATIVE_FAULTS = {"direction", "stall", "tracking", "timeout", "encoder"}
MAX_CLEARS = 10


def fault_axes(stage):
    result = {
        name: axis
        for name, axis in motors(stage or {}).items()
        if axis.get("fault") not in (None, "none")
    }
    if (stage or {}).get("fault"):
        value = stage["fault"]
        result["service"] = {
            "fault": value.get("code", "service_fault") if isinstance(value, dict) else str(value)
        }
    return result


class FaultRecoveryError(ValueError):
    code = "stage_fault_recovery_failed"


class ScanFaultRecovery:
    def __init__(self, readiness):
        self.readiness = readiness
        self.runtime = readiness.runtime
        self.manager = self.runtime.manager
        self.run = self.runtime.run
        self.incidents = {}
        self.deadline = None

    def observe(self, stage):
        if stage is None:
            return {}
        faults = fault_axes(stage)
        for motor in list(self.incidents):
            if motor in motors(stage) and motor not in faults:
                old = self.incidents.pop(motor)
                self.finish(old, "failed", "The fault disappeared before recovery was confirmed.")
        for motor, axis in faults.items():
            if motor in self.incidents and self.incidents[motor]["code"] == axis["fault"]:
                continue
            if motor in self.incidents:
                self.finish(
                    self.incidents[motor],
                    "failed",
                    "The stage fault changed before recovery completed.",
                )
            incident = {
                "id": uuid4().hex,
                "motor": motor,
                "code": axis["fault"],
                "at": now(),
                "outcome": "detected",
                "message": f"Stage {motor} fault: {axis['fault']}.",
                "position_rotations": axis.get("position_rotations"),
                "command": copy.deepcopy(stage.get("last_command")),
            }
            self.manager.fault_statistics.record(incident)
            self.incidents[motor] = incident
            with self.manager.lock:
                append_log(
                    self.run,
                    "warning",
                    "stage_fault_detected",
                    incident["message"],
                    details=incident,
                )
                self.manager.records.save(self.run)
        return faults

    def finish(self, incident, outcome, message, **details):
        if incident["outcome"] in {"recovered", "failed"}:
            return
        incident.update(outcome=outcome, message=message, **details)
        self.manager.fault_statistics.finish(incident, outcome)
        with self.manager.lock:
            append_log(
                self.run,
                "info" if outcome == "recovered" else "error",
                "stage_fault_" + outcome,
                message,
                details=incident,
            )
            self.manager.records.save(self.run)

    def abort(self, message):
        # Stop itself stays immediate; final accounting waits for the bounded
        # recovery callback so it cannot race an incident's completion/removal.
        with self.readiness.fault_lock:
            for incident in list(self.incidents.values()):
                self.finish(incident, "failed", message)

    def publish(self, *, active, status, motor, code, attempt=0, message=""):
        with self.manager.lock:
            self.run["fault_recovery"] = {
                "active": active,
                "status": status,
                "motor": motor,
                "code": code,
                "attempt": attempt,
                "limit": MAX_CLEARS,
                "message": message,
                "remaining_s": max(0, self.deadline - self.manager.clock())
                if active and self.deadline
                else None,
            }
            if active:
                self.run.update(phase="recovering_stage_fault", message=message)
            self.manager.records.save(self.run)

    def context(self, stage, microscope=None, *, expected=None):
        self.runtime.guard()
        for motor, axis in fault_axes(stage).items():
            if motor != "service" and axis["fault"] not in NATIVE_FAULTS:
                raise FaultRecoveryError(
                    f"Stage {motor} has an unsupported fault: {axis['fault']}."
                )
        if expected is not None and list(stage_binding(stage)) != expected:
            raise FaultRecoveryError(
                "Stage identity, reference, or Stop changed during fault recovery."
            )
        self.manager._context(
            self.run,
            self.runtime.page,
            moving=self.runtime.job["moving"] or self.runtime.job.get("settling", False),
            readings=(stage, microscope),
            readiness_only=True,
            allow_axis_faults=True,
        )
        self.runtime.guard()

    def recover(self, stage, *, receipt=None, operation=None):
        # Caller holds the same lock as scan reads and transfer feedback guards.
        faults = self.observe(stage)
        if not faults:
            return stage
        first = next(iter(faults))
        incident = self.incidents[first]
        try:
            self.deadline = self.manager.clock() + 10
            self.context(stage)
            if receipt is not None:
                last = stage.get("last_command") or {}
                if (
                    any(
                        last.get(k) != receipt.get(v)
                        for k, v in (("id", "command_id"), ("client", "client"))
                    )
                    or last.get("action") != "move_to_position_guarded"
                    or last.get("result") not in {"failed", "ok"}
                ):
                    raise FaultRecoveryError(
                        "The failed stage command was not confirmed. No retry was sent."
                    )
            elif (stage.get("last_command") or {}).get("result") not in (
                None,
                "ok",
                "failed",
                "rejected",
            ):
                raise FaultRecoveryError(
                    "The stage command outcome is unknown or stopped. No recovery was sent."
                )
            stage = self.wait_stopped(stage, incident)
            for motor in list(faults):
                incident = self.incidents[motor]
                stage = self.clear_one(stage, motor, incident, operation)
            return stage
        except Exception as error:
            message = str(error)
            self.finish(incident, "failed", message)
            self.publish(
                active=False,
                status="failed",
                motor=incident["motor"],
                code=incident["code"],
                message=message,
            )
            raise

    def wait_stopped(self, stage, incident):
        from .settlement import settle_stage

        binding = list(stage_binding(stage))
        last = stage.get("last_command") or {}
        latest = stage
        first = True

        def read():
            nonlocal latest, first
            while self.manager.clock() < self.deadline:
                if not first:
                    latest = self.read_stage()
                first = False
                self.context(latest, expected=binding)
                current = latest.get("last_command") or {}
                if any(current.get(k) != last.get(k) for k in ("id", "client", "action", "result")):
                    raise FaultRecoveryError(
                        "Another command changed the stage before fault clearing."
                    )
                axes = motors(latest)
                if any(
                    axis.get("encoder") in {"offline", "magnet", "untrusted"}
                    for axis in axes.values()
                ):
                    raise FaultRecoveryError(
                        "Restore trusted encoder feedback before automatic fault recovery."
                    )
                # Mask only latched faults in this validation copy. Original
                # firmware flags and persisted fault evidence remain unchanged.
                value = copy.deepcopy(latest)
                for axis in value.get("motors", []):
                    axis["fault"] = "none"
                if (
                    set(axes) == set(AXES)
                    and latest.get("connected") is True
                    and all(
                        axis.get("telemetry_fresh") is True
                        and axis.get("encoder") == "ok"
                        and finite(axis.get("position_rotations"))
                        for axis in axes.values()
                    )
                ):
                    return value
                self.wait_poll()
            raise FaultRecoveryError(
                "Stage fault recovery did not receive readings within 10 seconds."
            )

        self.publish(
            active=True,
            status="waiting",
            motor=incident["motor"],
            code=incident["code"],
            message="Waiting for the faulted stage to settle before clearing.",
        )
        settle_stage(
            read,
            self.runtime.guard,
            clock=self.manager.clock,
            sleep=self.readiness.sleep or self.runtime.job["cancel"].wait,
        )
        return latest

    def read_stage(self, device="stage"):
        read = getattr(self.runtime.adapter, device)
        options = (
            {"timeout": min(1.0, max(0.001, self.deadline - self.manager.clock()))}
            if "timeout" in inspect.signature(read).parameters
            else {}
        )
        while self.manager.clock() < self.deadline:
            self.runtime.guard()
            try:
                return read(**options)
            except (OSError, ServiceError) as error:
                if isinstance(error, ServiceError) and error.status not in (
                    0,
                    408,
                    429,
                    500,
                    502,
                    503,
                    504,
                ):
                    raise
                self.wait_poll()
        raise FaultRecoveryError("Stage fault recovery did not receive readings within 10 seconds.")

    def clear_one(self, stage, motor, incident, operation):
        axes = motors(stage)
        if incident["code"] not in NATIVE_FAULTS:
            raise FaultRecoveryError(f"Stage {motor} has an unsupported fault: {incident['code']}.")
        for name, axis in axes.items():
            if (
                axis.get("encoder") != "ok"
                or axis.get("telemetry_fresh") is not True
                or not finite(axis.get("position_rotations"))
            ):
                raise FaultRecoveryError(
                    f"Stage {name} needs fresh, trusted encoder feedback before fault recovery."
                )
            if axis.get("calibration") != "done" or not all(
                finite(axis.get(k)) for k in ("lower_limit_rotations", "upper_limit_rotations")
            ):
                raise FaultRecoveryError(
                    f"Stage {name} needs valid calibration and limits before fault recovery."
                )
            if (
                not axis["lower_limit_rotations"]
                <= axis["position_rotations"]
                <= axis["upper_limit_rotations"]
            ):
                raise FaultRecoveryError(
                    f"Stage {name} is outside calibrated bounds. "
                    "Search cannot recover automatically."
                )
        clear = getattr(self.runtime.adapter, "clear_stage_fault", None)
        if clear is None:
            raise FaultRecoveryError("The stage adapter does not support automatic fault clearing.")
        scope = (
            operation["id"]
            if operation
            else str((self.run.get("latest_observation") or {}).get("id", "initial"))
        )
        budget = self.run.setdefault("fault_recovery_budget", {"scope": scope, "attempts": 0})
        if budget["scope"] != scope:
            budget.update(scope=scope, attempts=0)
        if budget["attempts"] >= MAX_CLEARS:
            raise FaultRecoveryError(
                "Stage fault recovery reached 10 clear attempts for this move. Inspect the stage."
            )
        budget["attempts"] += 1
        message = (
            f"Clearing {motor} {incident['code']} fault; "
            f"attempt {budget['attempts']} of {MAX_CLEARS}."
        )
        self.publish(
            active=True,
            status="clearing",
            motor=motor,
            code=incident["code"],
            attempt=budget["attempts"],
            message=message,
        )
        before_binding = list(stage_binding(stage))
        before_limits = {
            name: [axis.get("lower_limit_rotations"), axis.get("upper_limit_rotations")]
            for name, axis in axes.items()
        }
        before_positions = {name: axis["position_rotations"] for name, axis in axes.items()}
        microscope = self.read_stage("microscope")
        self.context(stage, microscope)
        self.runtime.check_focus(microscope)
        accepted = clear(self.runtime.page, motor)
        self.runtime.guard()
        if accepted.get("outcome") != "accepted" or not all(
            isinstance(accepted.get(k), str) and accepted[k]
            for k in ("command_id", "instance", "client")
        ):
            raise FaultRecoveryError(
                accepted.get("error") or "Fault-clear outcome is unknown. Search stopped."
            )
        # clear_fault is synchronous. Verify its receipt with fresh bounded reads.
        deadline = self.deadline
        after = None
        while self.manager.clock() < deadline:
            self.runtime.guard()
            after = self.read_stage()
            self.runtime.guard()
            expected = [*before_binding[:2], before_binding[2] + 1]
            if list(stage_binding(after)) == before_binding and (
                after.get("last_command") or {}
            ).get("id") == (stage.get("last_command") or {}).get("id"):
                self.wait_poll()
                continue
            if list(stage_binding(after)) != expected or accepted["instance"] != expected[0]:
                raise FaultRecoveryError(
                    "An additional Stop or stage reference change occurred during fault clearing."
                )
            last = after.get("last_command") or {}
            if last.get("id") == accepted["command_id"]:
                if (
                    last.get("client") != accepted["client"]
                    or last.get("action") != "clear_fault"
                    or last.get("result") != "ok"
                ):
                    raise FaultRecoveryError("The stage did not confirm the fault-clear command.")
                if all(axis.get("telemetry_fresh") is True for axis in motors(after).values()):
                    break
                self.wait_poll()
                continue
            if last.get("id") != (stage.get("last_command") or {}).get("id"):
                raise FaultRecoveryError("Another command replaced fault recovery. Search stopped.")
            self.wait_poll()
        else:
            raise FaultRecoveryError("Fault clearing was not confirmed within 10 seconds.")
        after_axes = motors(after)
        if (
            set(after_axes) != set(AXES)
            or after.get("busy")
            or after.get("locked")
            or after.get("fault")
        ):
            raise FaultRecoveryError("Stage state is unavailable after fault clearing.")
        for name, axis in after_axes.items():
            if [
                axis.get("lower_limit_rotations"),
                axis.get("upper_limit_rotations"),
            ] != before_limits[name] or axis.get("calibration") != "done":
                raise FaultRecoveryError(
                    "Stage calibration or travel limits changed during fault clearing."
                )
            if (
                not idle(axis)
                or axis.get("encoder") != "ok"
                or axis.get("telemetry_fresh") is not True
                or not reached(axis, before_positions[name])
            ):
                raise FaultRecoveryError(
                    "Stage position or encoder state changed during fault clearing."
                )
        if after_axes[motor].get("fault") != "none":
            raise FaultRecoveryError("The stage fault remains after clearing.")
        # Only this exactly confirmed clear can advance the pinned Stop revision.
        self.runtime.guard()
        with self.manager.lock:
            self.run["context"]["stage"] = expected
            if operation is not None:
                operation["stop_epoch"] = expected[2]
        self.context(after)
        self.finish(
            incident,
            "recovered",
            f"Stage {motor} fault cleared. Search continues.",
            clear_receipt=accepted,
            previous_binding=before_binding,
            next_binding=expected,
        )
        self.incidents.pop(motor, None)
        self.publish(
            active=False,
            status="recovered",
            motor=motor,
            code=incident["code"],
            attempt=budget["attempts"],
            message=f"Stage {motor} fault cleared. Search continues.",
        )
        return after

    def wait_poll(self):
        if self.readiness.sleep:
            self.readiness.sleep(0.1)
        else:
            self.runtime.job["cancel"].wait(0.1)
