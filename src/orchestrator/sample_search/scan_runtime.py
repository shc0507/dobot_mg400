"""A finite 5x rectangle sweep through the existing guarded device handlers."""

import copy

import numpy as np

from orchestrator.transfer_motion import coordinates, motors

from .acquisition import KnownCommandFailure, stationary
from .records import compatibility, focus_evidence
from .scan_diagnostics import append_log, arrival_diagnostics
from .scan_motion import motion_step, next_leg, positioning_leg
from .scan_readiness import ScanReadiness
from .scan_survey import record_view
from .settlement import settle_stage
from .stage_checks import reached
from .wizard import same_pose, validate_targets


class SearchEnd(Exception):
    def __init__(self, status, reason, message, *, stop=False):
        super().__init__(message)
        self.status, self.reason, self.stop = status, reason, stop


class ScanRun:
    def __init__(self, manager, job):
        self.manager, self.job, self.run = manager, job, job["run"]
        self.adapter, self.page = manager.adapter, job["page"]
        self.records = manager.records
        self.directory = self.records.directory(self.run["id"])
        self.focus = self.focus_failure = None
        self.readiness = ScanReadiness(self)
        self.direct_motion = None

    def elapsed(self):
        return self.run["elapsed_s"] + max(0, self.manager.clock() - self.job["segment_start"])

    def guard(self):
        self.manager.owner._assert_token(self.page, self.job["token"])
        if self.job["cancel"].is_set() or self.manager.closed:
            raise ValueError("Search cancelled. No further steps will run.")
        if not self.adapter.owns(self.page):
            raise ValueError("Stage or microscope control was lost.")

    def check(self, *, require_idle=False):
        stage, microscope = self.readiness.read(require_idle=require_idle)
        self.check_focus(microscope)
        return stage, microscope

    def check_focus(self, microscope):
        if microscope is None:
            return
        initial = self.run.get("initial_focus")
        if (
            initial
            and initial.get("focus_position_pulses") is not None
            and (microscope.get("focus_position_pulses") != initial["focus_position_pulses"])
        ):
            raise ValueError("The focus height changed during this search. Start a new search.")
        if initial and any(
            microscope.get(key) != initial.get(key) for key in ("autofocus_run", "visual_focus")
        ):
            raise ValueError("The microscope focus state changed. Start a new search.")

    def boundary(self):
        self.check()
        if self.job.get("segment_active"):
            return
        if self.job["pause"].is_set():
            raise SearchEnd(
                "paused", "operator_pause", "Search paused. Resume continues the saved grid."
            )
        if self.manager.clock() - self.job["segment_start"] >= self.run["settings"]["max_seconds"]:
            raise SearchEnd(
                "paused",
                "time_budget",
                "The search time allowance was reached. Resume continues "
                "the remaining grid with a new time allowance; saved results are retained.",
            )

    def update(self, **values):
        with self.manager.lock:
            updated = {**self.run, **values}
            self.records.save(updated)
            self.run.update(updated)

    def warn(self, code, message, details):
        with self.manager.lock:
            entry = append_log(self.run, "warning", code, message, details=details)
            self.records.save(self.run)
            return entry

    def primitive(self, name, action, details=None):
        self.boundary()
        self.update(
            phase=name,
            message={
                "moving": "Moving to the next fixed grid position.",
                "focusing": "Focusing once at the starting height.",
                "capturing": "Waiting for a settled raw image.",
            }.get(name, name),
            pending={"kind": name, **(details or {})},
        )
        self.check()
        value = action()
        self.update(pending=None)
        return value

    def capture(self, phase="capturing"):
        def capture():
            def progress(value):
                self.readiness.settlement_progress(value)
                if not self.readiness.active:
                    self.update(
                        phase=value.get("phase", phase),
                        message=value.get("message", "Waiting for a settled image."),
                    )

            self.readiness.hold = True
            try:
                observed = self.adapter.capture(
                    self.page,
                    self.readiness,
                    progress=progress,
                    context={
                        "selection": {"xy": {"5x": self.run["pinned"]["xy"]}, "offset": None},
                        "focus_evidence": self.focus,
                        "stage_reader": lambda: self.readiness.read(
                            require_idle=True, reports=True
                        )[0],
                    },
                )
            finally:
                self.readiness.hold = False
            status = compatibility(self.run["pinned"]["xy"], observed, *self.check(), "5x")
            if not status["compatible"]:
                raise ValueError(
                    "The raw image and 5x calibration do not match: "
                    + ", ".join(status["mismatches"])
                )
            if observed.get("image_space") != "raw" or observed.get("objective") != "5x":
                raise ValueError("Search requires a fresh raw 5x image.")
            prior = self.run.get("latest_observation")
            if prior and (
                observed["id"] == prior["id"]
                or observed.get("frame_id", 0) <= prior.get("frame_id", -1)
            ):
                raise ValueError("The camera returned an old or repeated frame.")
            source = self.manager.owner.evidence_root / (observed["id"] + ".png")
            retained = self.records.retain(self.run, observed, source)
            if self.run.get("initial_focus"):
                retained["focus"] = {
                    "status": "height_retained",
                    "verified": False,
                    "source": "initial_focus_height",
                    "initial_observation_id": self.run["initial_focus"]["observation_id"],
                    "initial_status": self.run["initial_focus"]["status"],
                    "message": "Initial focus height retained. This image was not autofocused.",
                }
            self.update(latest_observation=retained, latest_match=None)
            return retained

        return self.primitive(phase, capture)

    def settle(self):
        revision = self.readiness.gap_revision
        binding = list(self.run["context"]["stage"])

        class ResetWindow(Exception):
            pass

        def read():
            nonlocal revision, binding
            stage = self.readiness.read(require_idle=True, reports=True)[0]
            if binding != self.run["context"]["stage"]:
                # Only verified fault clearing can update this pinned context.
                # It changes Stop epoch, so collect a new stable sample window.
                binding = list(self.run["context"]["stage"])
                raise ResetWindow
            if revision != self.readiness.gap_revision:
                revision = self.readiness.gap_revision
                # A read may wait through a feedback gap. Do not count the time
                # hidden inside that wait as continuously stationary evidence.
                stage = {**stage, "busy": True}
            return stage

        self.readiness.hold = True
        try:
            while True:
                try:
                    stage, _ = settle_stage(
                        read,
                        self.guard,
                        progress=self.readiness.settlement_progress,
                        clock=self.manager.clock,
                        sleep=self.readiness.sleep,
                    )
                    break
                except ResetWindow:
                    self.readiness.expire()
        finally:
            self.readiness.hold = False
        return stage

    def positioning_leg(self, current, target, purpose):
        """Allow direct travel only to a pinned first field or selected best view."""
        grid = self.run["grid"]
        if purpose == "initial_positioning" and grid["next_index"] == 0:
            expected = grid["points"][0]
        elif purpose == "best_view_return" and grid["remaining"] == 0:
            expected = (self.run.get("selection") or {}).get("target_rotations")
        else:
            expected = None
        if expected is None:
            raise ValueError("Direct positioning requires the saved first field or best view.")
        leg = positioning_leg(current, expected, grid["mapping"])
        requested = positioning_leg(current, target, grid["mapping"])
        if requested["target_rotations"] != leg["target_rotations"]:
            raise ValueError("The direct positioning target does not match the saved position.")
        return leg

    def next_step(self, target, *, purpose="scan"):
        stage, _ = self.check(require_idle=True)
        stationary(stage)
        validate_targets(stage, [target])
        if purpose != "scan":
            return self.positioning_leg(coordinates(stage), target, purpose)
        return next_leg(
            coordinates(stage),
            target,
            self.run["grid"]["mapping"],
            step_px=motion_step(self.run),
        )

    def move_step(self, leg, *, purpose="scan"):
        self.boundary()
        stage, _ = self.check(require_idle=True)
        before = stationary(stage)
        target = leg["target_rotations"]
        validate_targets(stage, [target])
        direct = purpose != "scan"
        leg.update(
            self.positioning_leg(before, target, purpose)
            if direct
            else next_leg(
                before, target, self.run["grid"]["mapping"], step_px=motion_step(self.run)
            )
        )
        target = leg["target_rotations"]
        delta = np.asarray(self.run["grid"]["mapping"]) @ [
            target[k] - before[k] for k in ("x", "y")
        ]
        self.update(
            planned_step={
                "pixel_delta": delta.tolist(),
                "path_px": leg["path_px"],
                "target_rotations": {**target, "insert": self.run["context"]["insert"]},
                "step_px": None if direct else motion_step(self.run),
                "motion_mode": "direct" if direct else "scan_step",
                "purpose": purpose,
            }
        )

        def motion():
            self.job["moving"] = True
            try:
                # This scope exists only during this adapter request. Report
                # fields and request flags cannot authorize a direct retry.
                self.direct_motion = (
                    {"purpose": purpose, "target": dict(target)} if direct else None
                )
                try:
                    self.adapter.move(self.page, target, self.readiness)
                finally:
                    self.direct_motion = None
                # The native operation has a known terminal result. Idle faults
                # can now use the ordinary recovery path; XY may still settle.
                self.job["settling"] = True
                self.job["moving"] = False
                measured = self.settle()
                actual = coordinates(measured)
                validate_targets(measured, [actual])
                if not reached(motors(measured)["insert"], self.run["context"]["insert"]):
                    raise ValueError("Insert changed during the search. Start a new search.")
                diagnostic = arrival_diagnostics(measured, target)
                if not all(row["within_tolerance"] for row in diagnostic["axes"].values()):
                    leg["arrival_warning"] = self.warn(
                        "stage_target_mismatch",
                        "The native move completed away from its target. "
                        "This field uses the measured coordinates.",
                        diagnostic,
                    )
                context = copy.deepcopy(self.run["context"])
                context["position"] = actual
                self.update(
                    context=context,
                    planned_step={
                        **self.run["planned_step"],
                        "actual_rotations": actual,
                        "arrival_status": "warning"
                        if leg.get("arrival_warning")
                        else "within_tolerance",
                    },
                )
            finally:
                self.job["moving"] = False
                self.job["settling"] = False
            return measured

        self.job["segment_active"] = True
        try:
            measured = self.primitive("moving", motion, {"target_rotations": target})
        finally:
            self.job["segment_active"] = False
        actual = coordinates(measured)
        if leg["path_px"] > 0 and not any(
            abs(actual[k] - before[k]) >= 0.5 / 4096 for k in ("x", "y")
        ):
            if not same_pose(measured, {**target, "insert": self.run["context"]["insert"]}):
                raise SearchEnd(
                    "paused",
                    "no_encoder_progress",
                    "The stage made no measured progress. Inspect its position before resuming.",
                )
        return measured

    def move(self, target, *, purpose="scan"):
        warning = None
        while True:
            self.boundary()
            stage, _ = self.check(require_idle=True)
            if same_pose(stage, {**target, "insert": self.run["context"]["insert"]}):
                return warning
            leg = self.next_step(target, purpose=purpose)
            final_leg = leg["reaches_target"]
            before_remaining = leg["remaining_px"]
            self.move_step(leg, purpose=purpose)
            warning = leg.get("arrival_warning") or warning
            if final_leg:
                return warning
            remaining = self.next_step(target, purpose=purpose)["remaining_px"]
            if remaining >= before_remaining:
                raise SearchEnd(
                    "paused",
                    "no_encoder_progress",
                    "The stage did not approach the requested grid position. "
                    "Inspect it before resuming.",
                )

    def match(self, observation):
        self.boundary()
        self.update(phase="matching", message="Comparing this grid image with the saved reference.")
        result = self.manager.matcher(
            self.directory / "reference.png",
            self.records.artifact(self.run["id"], observation["artifact"]),
            self.run["pinned"]["reference"]["lenses"]["5x"],
            self.directory / "matches",
            self.check,
            focus_roi=None,
            confidence_threshold=self.run["settings"]["confidence_threshold"],
        )
        self.check()
        result["observation_id"] = observation["id"]
        self.update(latest_match=result)
        return result

    def prepare_focus(self):
        if self.run.get("initial_view_started"):
            raise SearchEnd(
                "paused",
                "initial_focus_unavailable",
                "Initial focusing was not completed. Start a new search.",
            )
        observed = self.capture()
        self.update(initial_view_started=True)
        if self.run["settings"]["initial_autofocus"]:
            if not self.autofocus({"x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8}):
                raise SearchEnd(
                    "paused", self.focus_failure["reason"], self.focus_failure["message"]
                )
            observed = self.capture()
            if not (observed.get("focus") or {}).get("verified"):
                raise SearchEnd(
                    "paused",
                    "focus_not_verified",
                    "Autofocus did not verify this image. Inspect focus before starting again.",
                )
        else:
            observed["focus"] = {
                "status": "operator_assumed",
                "verified": False,
                "source": "operator_initial_view",
                "message": "The operator supplies the initial focus height.",
            }
            self.update(latest_observation=observed)
        self.remember_initial_focus(observed)

    def execute(self, resume):
        self.boundary()
        if not self.run.get("initial_focus"):
            if resume:
                raise SearchEnd(
                    "paused",
                    "initial_focus_unavailable",
                    "Start a new search to establish initial focus.",
                )
            self.prepare_focus()
        while self.run["grid"]["remaining"] != 0:
            self.boundary()
            index = self.run["grid"]["next_index"]
            warning = self.move(
                self.run["grid"]["points"][index],
                purpose="initial_positioning" if index == 0 else "scan",
            )
            self.boundary()
            observed = self.capture()
            if warning:
                observed["movement_warning"] = warning
                self.update(latest_observation=observed)
            result = self.match(observed)
            record_view(self, observed, result, index)
        self.finish()

    def finish(self):
        self.boundary()
        if not self.run["candidates"]:
            self.update(
                result={"status": "no_scored_view", "survey_complete": True, "objective": "5x"}
            )
            raise SearchEnd(
                "completed",
                "no_scored_view",
                "All planned fields were compared. No geometrically valid match supplied "
                "a score; no return move was sent.",
            )
        if not self.run.get("selection"):
            best = copy.deepcopy(self.run["candidates"][0])
            winning = {**best, "footprint_rotations": copy.deepcopy(best["footprint"])}
            self.update(
                winning_view=winning,
                selection={
                    "status": "returning",
                    "observation_id": best["observation_id"],
                    "target_rotations": copy.deepcopy(best["capture_position_rotations"]),
                    "confidence_score": best["confidence_score"],
                },
            )
        target = self.run["selection"]["target_rotations"]
        self.move(target, purpose="best_view_return")
        stage, _ = self.check(require_idle=True)
        arrived = same_pose(stage, target)
        selected = {
            **self.run["selection"],
            "status": "positioned" if arrived else "unpositioned",
            "actual_rotations": coordinates(stage),
        }
        self.update(
            selection=selected,
            result={
                "status": "best_view_positioned" if arrived else "best_view_unpositioned",
                "survey_complete": True,
                "objective": "5x",
                "winning_view": self.run["winning_view"],
                "position_rotations": coordinates(stage),
                "confidence_threshold": self.run["settings"]["confidence_threshold"],
            },
        )
        raise SearchEnd(
            "completed",
            "best_view_positioned" if arrived else "best_view_unpositioned",
            "All planned fields were compared. Returned to the highest-scoring captured view."
            if arrived
            else "All planned fields were compared, but the stage did not reach the winning "
            "view. Its saved image and coordinates are retained.",
        )

    def autofocus(self, roi):
        self.focus_failure = None
        if not roi:
            self.focus_failure = {
                "reason": "no_focus_region",
                "message": "No usable focus region was found. "
                "Show a textured area inside the opening and check illumination or glare.",
            }
            return False
        self.focus = None

        def focusing():
            try:
                _, state = self.adapter.command(
                    self.page,
                    "autofocus",
                    {"mode": "local", "current_height": True, "focus_roi": roi},
                    self.readiness,
                )
            except KnownCommandFailure as error:
                _, state = self.check()
                # A completed focus search can fail to find a peak without a motor fault.
                last = state.get("last_command") or {}
                if (
                    state.get("busy")
                    or state.get("locked")
                    or state.get("fault")
                    or last.get("action") != "autofocus"
                    or last.get("result") != "failed"
                    or last.get("id") != error.command_id
                    or error.action != "autofocus"
                ):
                    raise
                self.check()
                self.focus_failure = {
                    "reason": "autofocus_failed",
                    "message": "Autofocus finished without finding a verified focus peak. "
                    + str(error),
                }
                return False
            if not (state.get("autofocus_run") or {}).get("verified"):
                self.focus_failure = {
                    "reason": "focus_not_verified",
                    "message": "The autofocus command finished, but the microscope did not "
                    "verify focus. Inspect its autofocus status and the search range.",
                }
                return False
            self.focus = focus_evidence(self.check()[0], state)
            return True

        return self.primitive("focusing", focusing)

    def remember_initial_focus(self, observation):
        focus = copy.deepcopy(observation["focus"])
        _, microscope = self.check()
        self.update(
            initial_focus={
                "status": focus["status"],
                "verified": focus.get("verified", False),
                "observation_id": observation["id"],
                "focus": focus,
                "focus_position_pulses": microscope.get("focus_position_pulses"),
                "autofocus_run": copy.deepcopy(microscope.get("autofocus_run")),
                "visual_focus": copy.deepcopy(microscope.get("visual_focus")),
                "microscope_identity": copy.deepcopy(self.run["context"]["microscope"]),
            }
        )
