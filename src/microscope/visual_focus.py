"""Sharpness-verified focus operations from the operator-prepared height."""

import copy
import hashlib
import json
import math
import statistics
import time

from labkit.errors import ServiceError

from .autofocus import focus_roi_frame, focus_score
from .focus_travel import MAX_FOCUS_TRAVEL

VISUAL_ACTIONS = (
    "select_objective",
    "focus_move",
    "objective_nudge",
    "autofocus",
    "autofocus_sequence",
)


def profile_digest(profile):
    encoded = json.dumps(profile, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


class VisualFocusMixin:
    def _visual_profile_summary(self):
        try:
            profile = self._turret_store.selected()
        except ValueError as error:
            return {
                "id": None,
                "ready": False,
                "error": str(error),
                "needs_initial_focus": False,
                "needs_height_calibration": False,
            }
        ready = bool(profile and self._turret_compatible(profile))
        return {
            "id": profile["profile_id"] if profile else None,
            "name": profile["name"] if profile else None,
            "alignment": "encoder_rotations",
            "digest": profile_digest(profile) if profile else None,
            "ready": ready,
            "needs_initial_focus": False,
            "needs_height_calibration": False,
        }

    def _visual_update(self, **values):
        with self._lock:
            self._visual_focus.update(values)
            self._seq += 1

    def _autofocus_update(self, **values):
        with self._lock:
            self._autofocus_run.update(values)
            self._seq += 1

    def _pin_focus_camera(self, job, evidence=None):
        if hasattr(job, "camera_settings"):
            return
        camera = self._camera
        settings = {"auto": bool(camera.sdk_camera.get_AutoExpoEnable())}
        for name in ("exposure", "gain"):
            getter = getattr(camera, "get_" + name, None)
            if getter is not None:
                settings[name] = getter()
        job.camera_settings = settings
        camera.set_auto_exposure(False)
        if evidence:
            for name, value in evidence["camera"].items():
                if name != "auto":
                    getattr(camera, "set_" + name)(value)
        job.focus_camera_settings = {
            name: getattr(camera, "get_" + name)()
            for name in ("exposure", "gain")
            if hasattr(camera, "get_" + name)
        }
        if not self.demo and job.cancel.wait(0.3):
            self._check_job(job)

    def _restore_focus_camera(self, job):
        settings = getattr(job, "camera_settings", None)
        if settings is None:
            return
        del job.camera_settings
        for name in ("exposure", "gain"):
            if name in settings:
                getattr(self._camera, "set_" + name)(settings[name])
        self._camera.set_auto_exposure(settings["auto"])

    def _sharpness(self, job):
        self._check_job(job)
        not_before = time.time()
        latest = self._camera.get_frame_packet(wait=False, raw=True, copy=False)
        cursor = latest[0] if latest else None
        scores = []
        deadline = time.monotonic() + 5
        while len(scores) < 3 and time.monotonic() < deadline:
            self._check_job(job)
            packet = self._camera.get_frame_packet(
                after_id=cursor, timeout=0.25, raw=True, copy=False
            )
            if packet is None:
                continue
            ident, captured_at, frame = packet
            if cursor is not None and ident <= cursor:
                continue
            cursor = ident
            if captured_at < not_before:
                continue
            value = focus_score(focus_roi_frame(frame, job.args.get("focus_roi")))
            if not math.isfinite(value):
                raise ValueError("The microscope image has an invalid sharpness score")
            scores.append(value)
        if len(scores) != 3:
            raise ValueError("No fresh microscope image for focus verification")
        median = statistics.median(scores)
        return median, 1.4826 * statistics.median(abs(v - median) for v in scores)

    @staticmethod
    def _require_sharpness(reference, current):
        score, noise = reference
        actual, actual_noise = current
        tolerance = max(abs(score) * 0.10, 3 * max(noise, actual_noise), 1e-9)
        if score <= 0 or actual < score - tolerance:
            raise ValueError("Focus sharpness changed; run autofocus before changing the lens")

    def _prepare_visual(self, job):
        self._check_job(job)
        job.focus_prepared = True
        objective = self._encoder_prepare(job) if job.action != "focus_move" else None
        if job.action == "autofocus_sequence" and objective != 0:
            raise ValueError("Seat the 5x lens before starting this operation")
        if job.action == "autofocus":
            scan = job.autofocus_half_ranges[objective]
            job.focus_travel_limit = 16 * scan
        self._visual_update(
            phase="observing",
            target_y_px=None,
            error_px=None,
            travel_used_pulses=0,
            travel_limit_pulses=job.focus_travel_limit,
        )
        self._autofocus_update(
            phase="idle",
            objective_id=objective,
            stage=None,
            score=None,
            position_pulses=None,
            verified=False,
            completed=[],
            error=None,
            sequence=job.action == "autofocus_sequence",
            search_half_range_pulses=None,
        )
        if job.action in {"autofocus", "autofocus_sequence"}:
            self._pin_focus_camera(job)
        status = self._fresh_status(job)
        if status.objective.moving or status.focus.moving or status.homing:
            raise ValueError("Stop both microscope axes before starting focus work")
        self._motor.set_microstep(4, cancel_event=job.cancel)
        self._motor.focus_enable(cancel_event=job.cancel)
        if not self.demo and job.cancel.wait(0.2):
            self._check_job(job)
        self._motor.focus_zero(cancel_event=job.cancel)
        extent = min(MAX_FOCUS_TRAVEL, job.focus_travel_limit)
        limits = (-extent, extent)
        self._motor.focus_limits(*limits, cancel_event=job.cancel)
        status = self._fresh_status(job)
        if not status.zeroed or not status.limited or (status.minimum, status.maximum) != limits:
            raise RuntimeError("Firmware did not confirm the relative command travel guard")
        job.visual_limits = limits
        # Direct selection holds the operator-chosen height. Only the automatic
        # sequence requires verified focus before it advances to another lens.
        job.visual_clearance = 0 if job.action == "select_objective" else None
        job.visual_objective = objective
        with self._lock:
            self._reference = (status.session, status.reference_epoch)
            self._visual_origin, self._visual_limits = 0, limits
            if job.action != "focus_move":
                if self._objective_id != objective:
                    self._objective_offset = None
                self._objective_id = objective
            self._focus_verified = None

    def _remember_autofocus(self, job, result):
        measurement = result["measurement"]
        evidence = {
            "objective_id": self._objective_id,
            "profile": profile_digest(job.turret_profile),
            "quality": (measurement["score"], measurement.get("score_noise", 0)),
            "camera": copy.deepcopy(job.focus_camera_settings),
            "focus_roi": copy.deepcopy(job.args.get("focus_roi")),
        }
        self._require_sharpness(evidence["quality"], self._sharpness(job))
        job.focus_evidence = evidence
        job.visual_clearance = self._guard_reference(job).focus.position
        completed = list(self._autofocus_run["completed"])
        if self._objective_id not in completed:
            completed.append(self._objective_id)
        self._autofocus_update(verified=True, completed=completed)

    def _verify_switch_focus(self, job):
        evidence = getattr(job, "focus_evidence", None)
        if evidence is None or evidence["objective_id"] != self._objective_id:
            raise ValueError("Autofocus must succeed before the next lens turn")
        self._require_sharpness(evidence["quality"], self._sharpness(job))
        job.visual_clearance = self._guard_reference(job).focus.position

    def _finish_visual(self, job, outcome):
        completed = False
        try:
            if outcome == "ok" and not job.cancel.is_set():
                evidence = getattr(job, "focus_evidence", None)
                if evidence and evidence["objective_id"] != self._objective_id:
                    evidence = None
                before = None
                if evidence:
                    self._autofocus_update(phase="verifying_release")
                    before = self._sharpness(job)
                    self._require_sharpness(evidence["quality"], before)
                self._motor.focus_disable(cancel_event=job.cancel)
                if not self.demo and job.cancel.wait(0.2):
                    self._check_job(job)
                if evidence:
                    after = self._sharpness(job)
                    self._require_sharpness(before, after)
                    self._require_sharpness(evidence["quality"], after)
                    evidence["quality"] = after
                    self._focus_verified = copy.deepcopy(evidence)
                else:
                    self._focus_verified = None
                status = self._fresh_status(job)
                if hasattr(job, "encoder_reference"):
                    self._encoder_guard(job, status)
                self._visual_update(phase="idle_released")
                self._autofocus_update(phase="complete", verified=evidence is not None)
                completed = True
        finally:
            job.focus_prepared = False
            with self._lock:
                self._reference = None
                self._visual_origin, self._visual_limits = 0, None
            errors = []
            try:
                self._restore_focus_camera(job)
            except Exception as error:
                errors.append(error)
            if outcome != "ok" or not completed or errors:
                self._focus_verified = None
                self._visual_nudge_reference = None
                self._visual_update(phase="unverified", target_y_px=None)
                self._autofocus_update(
                    phase="stopped" if outcome == "stopped" else "failed",
                    verified=False,
                    error=getattr(job, "failure_message", None),
                )
                self.stop("focus-verification-failure", 0, keep_recording=True)
            if errors and outcome == "ok":
                raise ValueError(f"Focus cleanup failed: {errors[0]}") from errors[0]

    def _require_visual_profile(self):
        try:
            profile = self._turret_store.selected()
        except ValueError as error:
            raise ServiceError(409, str(error)) from error
        if not self._turret_compatible(profile):
            raise ServiceError(409, "Select a complete encoder turret profile")
        return copy.deepcopy(profile)
