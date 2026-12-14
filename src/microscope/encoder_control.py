"""Measured non-wrapping objective positions through the native v3 controller."""

import time

from .encoder_profile import counts_for_rotations


class EncoderTurretMixin:
    @staticmethod
    def _encoder_context(status):
        encoder = status.objective_reference
        return (status.session, encoder.boot, encoder.revision) if encoder else None

    def _observe_encoder(self, status):
        context = self._encoder_context(status)
        if context != getattr(self, "_encoder_context_seen", None):
            self._objective_id = self._objective_offset = None
            self._encoder_nudge = None
            self._focus_verified = None
        self._encoder_context_seen = context
        encoder = status.objective_reference
        if (
            encoder is None
            or not encoder.referenced
            or encoder.encoder != "ok"
            or encoder.fault != "none"
            or status.objective.moving
        ):
            self._objective_id = self._objective_offset = None
            self._encoder_nudge = None

        elif getattr(self, "_job", None) is None:
            try:
                profile = self._turret_store.selected()
                objective = (
                    self._encoder_objective(status, profile)
                    if self._turret_compatible(profile)
                    else None
                )
            except ValueError:
                objective = None
            self._objective_id = objective
            if objective is None:
                self._objective_offset = None
            elif not getattr(self, "_encoder_nudge", None):
                self._objective_offset = 0

    def _encoder_summary(self):
        status = self._status
        encoder = status.objective_reference if status else None
        available = bool(
            encoder and self._motor and self._motor.connected and not self._motor.fault
        )
        age = (time.monotonic() - status.observed_at + encoder.age_ms / 1000) if encoder else None
        healthy = bool(
            available and encoder.encoder == "ok" and encoder.fault == "none" and age <= 3
        )
        return {
            "available": available,
            "boot_id": encoder.boot if encoder else None,
            "reference_revision": encoder.revision if encoder else None,
            "referenced": bool(available and encoder.referenced),
            "position_rotations": encoder.counts / 4096
            if available and encoder.referenced
            else None,
            "target_rotations": encoder.target_counts / 4096
            if available and encoder.referenced
            else None,
            "raw_counts": encoder.raw if available else None,
            "moving": status.objective.moving if available else None,
            "health": encoder.encoder if available else "unavailable",
            "healthy": healthy,
            "sample_age_s": age,
            "session": status.session if available else None,
            "error": encoder.fault if encoder and encoder.fault != "none" else None,
            "ready": bool(healthy and encoder.referenced and not status.objective.moving),
        }

    @staticmethod
    def _require_encoder(status):
        encoder = status.objective_reference
        if encoder is None:
            raise ValueError("Objective positioning requires encoder firmware version 3")
        if encoder.encoder != "ok" or encoder.fault != "none" or encoder.age_ms > 250:
            raise ValueError("Objective encoder feedback is unavailable or unhealthy")
        if not encoder.referenced:
            raise ValueError("Turn to 5x by hand and set the 5x encoder zero")
        return encoder

    def _encoder_objective(self, status, profile):
        encoder = self._require_encoder(status)
        if status.objective.moving:
            return None
        candidates = [
            int(ident)
            for ident, position in profile["positions"].items()
            if abs(encoder.counts - counts_for_rotations(position["rotations"]))
            <= encoder.tolerance_counts
        ]
        if len(candidates) == 1:
            return candidates[0]
        nudge = getattr(self, "_encoder_nudge", None)
        if (
            nudge
            and nudge[:2] == (self._encoder_context(status), profile["profile_id"])
            and abs(nudge[3] - encoder.counts) <= encoder.tolerance_counts
        ):
            return nudge[2]
        return None

    def _encoder_prepare(self, job):
        status = self._fresh_status(job)
        self._require_encoder(status)
        if status.objective.moving or status.focus.moving or status.homing:
            raise ValueError("Stop both microscope axes before starting focus work")
        job.encoder_reference = self._encoder_context(status)
        objective = self._encoder_objective(status, job.turret_profile)
        if objective is None and job.action != "select_objective":
            raise ValueError("The encoder is between recorded lenses; select an objective")
        self._objective_id = objective
        if objective is not None:
            expected = counts_for_rotations(
                job.turret_profile["positions"][str(objective)]["rotations"]
            )
            if (
                abs(status.objective_reference.counts - expected)
                <= status.objective_reference.tolerance_counts
            ):
                self._objective_offset = 0
        else:
            self._objective_offset = None
        return objective

    def _encoder_guard(self, job, status):
        self._require_encoder(status)
        if self._encoder_context(status) != job.encoder_reference:
            self._objective_id = self._objective_offset = None
            raise ValueError("Objective encoder reference changed during the operation")

    def _switch(self, job, motor, locator=None, *, target=None):
        target = job.args["id"] if target is None else target
        status = self._guard_reference(job, clearance=True)
        self._encoder_guard(job, status)
        rotations = job.turret_profile["positions"][str(target)]["rotations"]
        self._objective_id = self._objective_offset = None
        self._encoder_nudge = None
        self._motor.objective_speed(400, cancel_event=job.cancel)
        self._motor.objective_enable(cancel_event=job.cancel)
        self._guard_reference(job, clearance=True)
        receipt = self._motor.objective_goto(rotations, cancel_event=job.cancel)
        status = self._guard_reference(job, clearance=True)
        self._encoder_guard(job, status)
        if status.objective.moving:
            raise RuntimeError("Objective completion did not leave the axis stationary")
        self._motor.objective_disable(cancel_event=job.cancel)
        status = self._fresh_status(job)
        self._encoder_guard(job, status)
        self._objective_id, self._objective_offset = target, 0
        return {
            "objective_id": target,
            "switches": [
                {
                    "target_id": target,
                    "requested_rotations": rotations,
                    "measured_rotations": status.objective_reference.counts / 4096,
                    "reference_revision": status.objective_reference.revision,
                    "boot_id": status.objective_reference.boot,
                    "receipt": receipt,
                }
            ],
        }

    def _nudge(self, job):
        self._check_nudge(job.args["steps"])
        status = self._guard_reference(job)
        self._encoder_guard(job, status)
        if status.objective.moving or status.focus.moving:
            raise ValueError("Stop both axes before a turret nudge")
        objective, offset = self._objective_id, self._objective_offset + job.args["steps"]
        target = status.objective_reference.counts / 4096 + job.args["steps"] / 200
        self._objective_id = self._objective_offset = None
        self._motor.objective_speed(40, cancel_event=job.cancel)
        self._motor.objective_enable(cancel_event=job.cancel)
        receipt = self._motor.objective_goto(target, cancel_event=job.cancel)
        self._motor.objective_disable(cancel_event=job.cancel)
        status = self._fresh_status(job)
        self._encoder_guard(job, status)
        self._objective_id, self._objective_offset = objective, offset
        self._encoder_nudge = (
            self._encoder_context(status),
            job.turret_profile["profile_id"],
            objective,
            status.objective_reference.counts,
        )
        return {"objective_id": objective, "objective_offset_steps": offset, "receipt": receipt}
