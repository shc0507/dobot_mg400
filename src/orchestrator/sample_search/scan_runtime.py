"""Finite objective-window sweeps through existing guarded device handlers."""

import copy

import numpy as np

from orchestrator.transfer_motion import coordinates, motors

from .acquisition import stationary
from .match_ahead import MatchAhead
from .records import compatibility
from .scan_diagnostics import append_log
from .scan_motion import motion_step, next_leg, positioning_leg
from .scan_readiness import ScanReadiness
from .scan_refinement import CENTER_MODE, marked_target, run_objective, search_method
from .scan_survey import PENDING, best_view, record_view
from .settlement import settle_stage
from .stage_checks import reached
from .wizard import validate_targets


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
        self.readiness = ScanReadiness(self)
        self.direct_motion = None
        self.scan_motion = None
        self.settled = None
        self.objective = run_objective(self.run)
        self.method = search_method(
            self.run.get("search_method", "full_window"), lens=self.objective
        )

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
        initial = self.run.get("prepared_view")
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
        capture_phase = name in {"capturing_current_view", "capturing_alignment_review"}
        self.update(
            phase=name,
            message={
                "moving": "Centering the marked target from the current image."
                if (self.run.get("alignment") or {}).get("phase") == "centering"
                else "Moving to the next fixed grid position.",
                "capturing": "Waiting for a settled raw image.",
                "capturing_current_view": "Capturing the current prepared view.",
                "capturing_alignment_review": "Capturing the alignment result for review.",
            }.get(name, name),
            pending={
                "kind": "capturing" if capture_phase else name,
                **({"purpose": name} if capture_phase else {}),
                **(details or {}),
            },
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
            # The move that ended here already proved a stable window. The capture
            # checks that the stage still stands there instead of waiting again.
            settled, self.settled = self.settled, None
            try:
                observed = self.adapter.capture(
                    self.page,
                    self.readiness,
                    progress=progress,
                    context={
                        "selection": {
                            "xy": {self.objective: self.run["pinned"]["xy"]},
                            "offset": None,
                        },
                        "scan_id": self.run["id"],
                        "assumed_objective": self.objective,
                        "settled": settled,
                        "stage_reader": lambda: self.readiness.read(
                            require_idle=True, reports=True
                        )[0],
                    },
                )
            finally:
                self.readiness.hold = False
            status = compatibility(
                self.run["pinned"]["xy"],
                observed,
                *self.check(),
                self.objective,
                automatic_search=True,
            )
            if not status["compatible"]:
                raise ValueError(
                    f"The raw image and {self.objective} calibration do not match: "
                    + ", ".join(status["mismatches"])
                )
            if observed.get("image_space") != "raw" or observed.get("objective") != self.objective:
                raise ValueError(f"Search requires a fresh raw {self.objective} image.")
            prior = self.run.get("latest_observation")
            if prior and (
                observed["id"] == prior["id"]
                or observed.get("frame_id", 0) <= prior.get("frame_id", -1)
            ):
                raise ValueError("The camera returned an old or repeated frame.")
            source = self.directory / "captures" / (observed["id"] + ".png")
            retained = self.records.retain(self.run, observed, source)
            retained["focus"] = {
                "status": "height_retained",
                "verified": False,
                "source": "operator_prepared",
                "message": "Operator-prepared focus height retained; focus was not checked.",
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
                    self.settled = settle_stage(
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
        return self.settled[0]

    def positioning_leg(self, current, target, purpose):
        """Allow direct travel only to a pinned first field or selected best view."""
        grid = self.run["grid"]
        if purpose == "initial_positioning" and grid["next_index"] == 0:
            expected = grid["points"][0]
        elif purpose == "best_view_return" and grid["remaining"] == 0:
            expected = (self.run.get("selection") or {}).get("target_rotations")
        elif (
            purpose == "alignment_target"
            and self.method == "match_current_view"
            and (self.run.get("alignment") or {}).get("phase") == "centering"
            and not self.run["alignment"].get("fallback_started")
            and self.run.get("winning_view")
        ):
            expected = marked_target(self.run, self.run["winning_view"])["target_rotations"]
        else:
            expected = None
        if expected is None:
            raise ValueError("Direct positioning requires the saved first field or best view.")
        leg = positioning_leg(current, expected, grid["mapping"])
        requested = positioning_leg(current, target, grid["mapping"])
        if requested["target_rotations"] != leg["target_rotations"]:
            raise ValueError("The direct positioning target does not match the saved position.")
        return leg

    def next_step(self, target, *, purpose="scan", origin=None):
        stage, _ = self.check(require_idle=True)
        stationary(stage)
        validate_targets(stage, [target])
        origin = dict(origin if origin is not None else coordinates(stage))
        leg = (
            self.positioning_leg(origin, target, purpose)
            if purpose != "scan"
            else next_leg(
                origin, target, self.run["grid"]["mapping"], step_px=motion_step(self.run)
            )
        )
        return {**leg, "origin_rotations": origin, "destination_rotations": dict(target)}

    def move_step(self, leg, *, purpose="scan"):
        self.boundary()
        stage, _ = self.check(require_idle=True)
        before = stationary(stage)
        target = leg["target_rotations"]
        validate_targets(stage, [target])
        direct = purpose != "scan"
        origin = leg["origin_rotations"]
        delta = np.asarray(self.run["grid"]["mapping"]) @ [
            target[k] - origin[k] for k in ("x", "y")
        ]
        self.update(
            planned_step={
                "pixel_delta": delta.tolist(),
                "path_px": leg["path_px"],
                "target_rotations": {**target, "insert": self.run["context"]["insert"]},
                "origin_rotations": origin,
                "destination_rotations": leg["destination_rotations"],
                "reaches_destination": leg["reaches_target"],
                "measured_start_rotations": before,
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
                self.scan_motion = (
                    None
                    if direct
                    else {
                        "origin": dict(origin),
                        "target": dict(target),
                        "destination": dict(leg["destination_rotations"]),
                    }
                )
                try:
                    self.adapter.move(self.page, target, self.readiness)
                finally:
                    self.direct_motion = None
                    self.scan_motion = None
                # The native operation has a known terminal result. Idle faults
                # can now use the ordinary recovery path; XY may still settle.
                self.job["settling"] = True
                self.job["moving"] = False
                measured = self.settle()
                actual = coordinates(measured)
                validate_targets(measured, [actual])
                if not reached(motors(measured)["insert"], self.run["context"]["insert"]):
                    raise ValueError("Insert changed during the search. Start a new search.")
                context = copy.deepcopy(self.run["context"])
                context["position"] = actual
                self.update(
                    context=context,
                    planned_step={
                        **self.run["planned_step"],
                        "actual_rotations": actual,
                        "arrival_status": "native_completed",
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
        return measured

    def move(self, target, *, purpose="scan"):
        self.boundary()
        stage, _ = self.check(require_idle=True)
        previous = self.run.get("planned_step") or {}
        if previous.get("arrival_status") == "native_completed":
            cursor = {axis: previous["target_rotations"][axis] for axis in ("x", "y")}
            # A pause can occur after native completion and before capture.
            # Resume that field without repeating the completed request.
            if (
                previous.get("purpose") == purpose
                and previous.get("destination_rotations") == target
                and previous.get("reaches_destination") is True
            ):
                return
        else:
            cursor = coordinates(stage)
        while True:
            leg = self.next_step(target, purpose=purpose, origin=cursor)
            self.move_step(leg, purpose=purpose)
            if leg["reaches_target"]:
                return
            # Successful native requests advance the finite plan. Measured
            # coordinates remain evidence, not input to a correction loop.
            cursor = leg["target_rotations"]

    def compare(self, observation, check):
        """Compare a saved image with the reference. Send no device command."""
        result = self.manager.matcher(
            self.directory / "reference.png",
            self.records.artifact(self.run["id"], observation["artifact"]),
            self.run["pinned"]["reference"]["lenses"][self.objective],
            self.directory / "matches",
            check,
            focus_roi=None,
            confidence_threshold=self.run["settings"]["confidence_threshold"],
        )
        result["observation_id"] = observation["id"]
        return result

    def match(self, observation):
        self.boundary()
        self.update(phase="matching", message="Comparing this image with the saved reference.")
        result = self.compare(observation, self.check)
        self.check()
        self.update(latest_match=result)
        return result

    def execute(self, resume):
        self.boundary()
        if self.method == "match_current_view":
            from .scan_alignment import execute

            execute(self)
            raise ValueError("Current-view matching ended without a result. Start a new operation.")
        if self.manager.match_ahead:
            with MatchAhead(self) as ahead:
                while self.run["grid"]["remaining"] != 0:
                    ahead.check()
                    index, observed = self.next_field()
                    record_view(self, observed, {"status": PENDING}, index)
                    ahead.submit(index, observed)
        else:
            while self.run["grid"]["remaining"] != 0:
                index, observed = self.next_field()
                record_view(self, observed, self.match(observed), index)
        self.finish()

    def next_field(self):
        """Move to the next planned field and capture it."""
        self.boundary()
        index = self.run["grid"]["next_index"]
        self.move(
            self.run["grid"]["points"][index],
            purpose="initial_positioning" if index == 0 else "scan",
        )
        self.boundary()
        return index, self.capture()

    def finish(self):
        self.boundary()
        if not self.run["candidates"]:
            self.update(
                result={
                    "status": "no_scored_view",
                    "survey_complete": True,
                    "objective": self.objective,
                }
            )
            raise SearchEnd(
                "completed",
                "no_scored_view",
                "All planned fields were compared. No geometrically valid match supplied "
                "a score; no return move was sent.",
            )
        if not self.run.get("selection"):
            best = copy.deepcopy(best_view(self.run))
            winning = {**best, "footprint_rotations": copy.deepcopy(best["footprint"])}
            centering = (
                marked_target(self.run, best)
                if self.run.get("finish_mode") == CENTER_MODE
                else None
            )
            top = self.run["top_candidates"]
            if all(row["observation_id"] != best["observation_id"] for row in top):
                top = [*top[:4], copy.deepcopy(best)]
            self.update(
                winning_view=winning,
                top_candidates=top,
                selection={
                    "status": "returning",
                    "observation_id": best["observation_id"],
                    "target_rotations": copy.deepcopy(
                        centering["target_rotations"]
                        if centering
                        else best["capture_position_rotations"]
                    ),
                    "centering": centering,
                    "confidence_score": best["confidence_score"],
                },
            )
        target = self.run["selection"]["target_rotations"]
        self.move(target, purpose="best_view_return")
        stage, _ = self.check(require_idle=True)
        selected = {
            **self.run["selection"],
            "status": "positioned",
            "completion_basis": "stage_handler",
            "actual_rotations": coordinates(stage),
        }
        centered = self.run.get("finish_mode") == CENTER_MODE
        result_status = "target_centered" if centered else "best_view_positioned"
        self.update(
            selection=selected,
            result={
                "status": result_status,
                "completion_basis": "stage_handler",
                "survey_complete": True,
                "objective": self.objective,
                "winning_view": self.run["winning_view"],
                "position_rotations": coordinates(stage),
                "confidence_threshold": self.run["settings"]["confidence_threshold"],
            },
        )
        raise SearchEnd(
            "completed",
            result_status,
            "All planned fields were compared. The stage handler completed the move "
            "to center the marked target of the best match."
            if centered
            else "All planned fields were compared. The stage handler completed "
            "the return move to the highest-scoring captured view.",
        )
