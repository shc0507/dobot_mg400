"""Bounded scan primitives, image candidates and fresh arrival verification."""

import copy
import math

import numpy as np

from orchestrator.transfer_motion import coordinates, motors

from .acquisition import KnownCommandFailure, stationary
from .match_confidence import DEFAULT_CONFIDENCE_THRESHOLD
from .records import compatibility, focus_evidence
from .scan_candidates import accepted_candidates, center_candidate, retain_candidates
from .scan_diagnostics import append_log, arrival_diagnostics
from .scan_motion import next_leg
from .scan_navigation import EdgeTurnback, ScanNavigation, edge_detected, edge_turnback
from .scan_planner import create_plan, next_tile, record_tile, summary
from .scan_readiness import ScanReadiness
from .scan_survey import finish_survey, is_survey, record_view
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
        self.focus = None
        self.focus_failure = None
        self.readiness = ScanReadiness(self)
        self.navigation = ScanNavigation(self)

    def elapsed(self):
        return self.run["elapsed_s"] + max(0, self.manager.clock() - self.job["segment_start"])

    def boundary_progress(self):
        from .scan_frontier import boundary_summary

        missing = boundary_summary(self.run.get("plan") or {})["missing_boundary_sides"]
        return (
            " Inferred edges not observed: " + ", ".join(missing) + "."
            if missing
            else " Edges on all 4 sides were observed; complete coverage is not established."
        )

    def guard(self):
        self.manager.owner._assert_token(self.page, self.job["token"])
        if self.job["cancel"].is_set() or self.manager.closed:
            raise ValueError("Search cancelled. No further steps will run.")
        if self.elapsed() >= self.run["settings"]["max_seconds"]:
            raise SearchEnd(
                "incomplete",
                "time_budget",
                "The search time limit was reached. Window coverage is incomplete."
                + self.boundary_progress(),
                stop=bool(self.run["pending"]),
            )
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
        if self.job["pause"].is_set() and not self.job.get("segment_active"):
            raise SearchEnd(
                "paused",
                "operator_pause",
                "Search paused. No further equipment commands will run until Resume.",
            )

    def update(self, **values):
        with self.manager.lock:
            self.run.update(values)
            self.records.save(self.run)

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
                "moving": "Moving to the next measured XY position.",
                "survey": "Capturing a fresh survey image.",
                "focusing": "Focusing at the current height.",
                "capturing": "Capturing the focused raw image.",
                "verifying": "Checking the current image before resuming.",
                "checking_anchor": "Checking a fresh view at the measured stage position.",
            }.get(name, name),
            pending={"kind": name, **(details or {})},
        )
        # A durable intent must exist before a device command can be sent.
        self.check()
        value = action()
        self.update(pending=None)
        return value

    def capture(self, phase="capturing", *, publish=True):
        pinned = {"xy": {"5x": self.run["pinned"]["xy"]}, "offset": None}

        def capture():
            def progress(value):
                self.readiness.settlement_progress(value)
                if self.readiness.active:
                    return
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
                        "selection": pinned,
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
            if publish:
                self.update(latest_observation=retained, latest_match=None)
            record_view(self, retained, purpose=phase)
            return retained

        return self.primitive(phase, capture)

    def view_capacity(self):
        if self.run.get("views_used", 0) >= self.run["settings"]["max_tiles"]:
            raise SearchEnd(
                "incomplete",
                "view_budget",
                "The view limit was reached. Coverage and target verification are incomplete."
                + self.boundary_progress(),
            )

    def account_view(self, observation):
        if self.run.get("last_counted_observation") != observation["id"]:
            self.update(
                views_used=self.run.get("views_used", 0) + 1,
                last_counted_observation=observation["id"],
            )

    def next_step(self, target):
        stage, _ = self.check()
        stationary(stage)
        validate_targets(stage, [target])
        return next_leg(
            coordinates(stage),
            target,
            self.run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"],
            step_px=self.run["settings"].get("step_px", 200),
        )

    def move_step(self, leg, *, continuation=None, purpose="scan"):
        self.boundary()
        self.view_capacity()
        target = leg["target_rotations"]
        before = coordinates(self.check()[0])
        mapping = self.run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"]
        bounded = next_leg(
            before, target, mapping, step_px=self.run["settings"].get("step_px", 200)
        )
        bounded["reaches_target"] = bounded["reaches_target"] and leg["reaches_target"]
        leg.update(bounded)
        target = leg["target_rotations"]
        matrix = np.asarray(mapping)
        if continuation is not None:
            continuation = copy.deepcopy(continuation)
            continuation["segments"] = continuation.get("segments", 0) + 1
            if leg["reaches_target"]:
                if continuation.get("target_reached"):
                    continuation["corrections"] += 1
                continuation["target_reached"] = True
        delta = matrix @ [target[key] - before[key] for key in ("x", "y")]
        self.update(
            planned_step={
                "pixel_delta": delta.tolist(),
                "path_px": leg["path_px"],
                "target_rotations": {**target, "insert": self.run["context"]["insert"]},
                "reaches_target": leg["reaches_target"],
                "step_px": self.run["settings"].get("step_px", 200),
            }
        )
        self.focus = None

        def motion():
            self.job["moving"] = True
            try:
                self.adapter.move(self.page, target, self.readiness)
                measured, _ = self.check(require_idle=True)
                actual = coordinates(measured)
                validate_targets(measured, [actual])
                if not reached(motors(measured)["insert"], self.run["context"]["insert"]):
                    raise ValueError("Insert changed during the search. Start a new search.")
                diagnostic = arrival_diagnostics(measured, target)
                if not all(axis["within_tolerance"] for axis in diagnostic["axes"].values()):
                    leg["arrival_warning"] = self.warn(
                        "stage_target_mismatch",
                        "The native move completed, but measured X/Y differs from its target. "
                        "Search continues from the measured position.",
                        diagnostic,
                    )
                context = copy.deepcopy(self.run["context"])
                context["position"] = actual
                planned = copy.deepcopy(self.run["planned_step"])
                planned.update(
                    actual_rotations=actual,
                    arrival_status="warning" if leg.get("arrival_warning") else "within_tolerance",
                )
                self.update(context=context, planned_step=planned)
                if continuation is not None:
                    if leg.get("arrival_warning"):
                        continuation["warned_targets"] = [
                            *continuation.get("warned_targets", []),
                            copy.deepcopy(target),
                        ]
                    self.update(continuation=continuation)
            finally:
                self.job["moving"] = False
            self.check()

        # A pause finishes this bounded move and its image inspection. Cancellation,
        # loss of authority, faults and time limits still interrupt immediately.
        self.job["segment_active"] = True
        try:
            self.primitive("moving", motion, {"target_rotations": target})
            observed = self.capture()
            if leg.get("arrival_warning"):
                observed = copy.deepcopy(observed)
                observed["movement_warning"] = leg["arrival_warning"]
                self.update(latest_observation=observed)
            data = self.process_view(observed, movement=before, purpose=purpose)
            observation, visible, usable, result = data
            self.update(
                motion_views=[
                    *self.run.get("motion_views", []),
                    {
                        "observation_id": observation["id"],
                        "artifact": observation["artifact"],
                        "position_rotations": observation["position_rotations"],
                        "purpose": purpose,
                        "focus": observation.get("focus"),
                        "visibility": visible,
                        "usable": usable,
                        "match_status": result["status"],
                        "movement_warning": leg.get("arrival_warning"),
                    },
                ]
            )
        finally:
            self.job["segment_active"] = False
        moved = any(
            abs(observation["position_rotations"][key] - before[key]) >= 0.5 / 4096
            for key in ("x", "y")
        )
        if leg["path_px"] > 0 and not moved and not leg.get("arrival_warning"):
            raise SearchEnd(
                "paused",
                "no_encoder_progress",
                "The stage accepted the target without measured encoder progress. "
                "Increase the pixel step or inspect the native positioning tolerance.",
            )
        if edge_turnback(visible) and purpose != "edge_return":
            raise EdgeTurnback(data)
        return data

    def move(self, target):
        while True:
            leg = self.next_step(target)
            data = self.move_step(leg)
            observation, visible, usable, result = data
            retain_candidates(self, observation, result)
            if (
                not is_survey(self.run)
                and usable
                and result.get("status") == "matched"
                and len(accepted_candidates(result)) == 1
            ):
                uncentered = center_candidate(self, observation, visible, result)
                if uncentered is not None:
                    return uncentered
            if not is_survey(self.run) and result.get("status") == "ambiguous":
                raise SearchEnd(
                    "paused",
                    "ambiguous_match",
                    "Several candidates remain in an intermediate view. Inspect the latest match.",
                )
            if (
                leg.get("arrival_warning")
                or leg["reaches_target"]
                or same_pose(self.check()[0], {**target, "insert": self.run["context"]["insert"]})
            ):
                return data
            if not usable:
                raise SearchEnd(
                    "paused",
                    "transit_image_unusable",
                    "An intermediate view is not usable. No further movement was sent. "
                    "Inspect the image or start a new search with a focused, illuminated view.",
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

    def match(self, observation, visibility, *, reference=None, lens=None):
        self.boundary()
        self.update(
            phase="matching", message="Comparing the captured image with the saved reference."
        )
        result = self.manager.matcher(
            reference or self.directory / "reference.png",
            self.records.artifact(self.run["id"], observation["artifact"]),
            lens or self.run["pinned"]["reference"]["lenses"]["5x"],
            self.directory / "matches",
            self.check,
            focus_roi=None,
            # Resume checks image continuity against a prior capture, independently
            # of the user's target-acceptance setting.
            confidence_threshold=(
                self.run["settings"].get("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)
                if reference is None
                else DEFAULT_CONFIDENCE_THRESHOLD
            ),
        )
        self.check()
        result["observation_id"] = observation["id"]
        if reference is None:
            from .scan_candidates import mark_rim_candidates

            # A geometric match on the rim does not make the compared frame
            # unsearched. Surveys exclude that candidate during ranking instead.
            result = mark_rim_candidates(
                result, visibility, preserve_match_status=is_survey(self.run)
            )
        self.update(latest_match=result)
        return result

    def inspect(self, observation, *, seed=False):
        self.check()
        result = self.manager.visibility(
            self.records.artifact(self.run["id"], observation["artifact"]), observation, seed=seed
        )
        self.check()
        return result

    def resume_check(self):
        if not self.run.get("initial_focus"):
            raise SearchEnd(
                "paused",
                "initial_focus_unavailable",
                "This search has no established initial focus. Start a new search.",
            )
        self.view_capacity()
        old = copy.deepcopy(self.run["latest_observation"])
        observed = self.capture("verifying", publish=False)
        self.account_view(observed)
        matrix = np.asarray(
            self.run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"]
        )
        shift = matrix @ [
            observed["position_rotations"][key] - old["position_rotations"][key]
            for key in ("x", "y")
        ]
        # Pause may finish an XY move before the next capture. Compare only the
        # predicted overlap, including the calibrated image displacement.
        left, top = np.maximum([0, 0], -shift)
        right, bottom = np.minimum(
            [old["width"], old["height"]], np.array([old["width"], old["height"]]) - shift
        )
        if right - left < 64 or bottom - top < 64:
            raise SearchEnd(
                "paused",
                "resume_overlap_unavailable",
                "The saved view does not overlap the current position enough to confirm it. "
                "Inspect the sample and start a new search.",
            )
        center = [float((left + right) / 2), float((top + bottom) / 2)]
        expected = np.array(center) + shift
        lens = {
            "anchor": center,
            "roi": [float(left), float(top), float(right - left), float(bottom - top)],
            "exclusions": [],
        }
        result = self.match(
            observed,
            {},
            reference=self.records.artifact(self.run["id"], old["artifact"]),
            lens=lens,
        )
        candidates = accepted_candidates(result)
        if result.get("status") != "matched" or len(candidates) != 1:
            raise SearchEnd(
                "paused",
                "resume_image_unconfirmed",
                "The saved view could not be confirmed. "
                "Inspect the chip and start a new search if it moved.",
            )
        candidate = candidates[0]
        if (
            candidate.get("inlier_ratio", 1) < 0.4
            or math.dist(candidate["anchor"], expected)
            > self.run["settings"]["centering_tolerance_px"]
            or abs(candidate["scale"] - 1) > 0.02
            or abs(candidate["rotation_deg"]) > 1
        ):
            raise SearchEnd(
                "paused",
                "resume_image_changed",
                "The chip image changed since Pause. Start a new search for this placement.",
            )
        self.update(latest_observation=observed, latest_match=None)
        return observed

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

    def process_view(
        self, observation, *, seed=False, visibility=None, movement=None, purpose="scan"
    ):
        self.account_view(observation)
        visible = visibility if visibility is not None else self.inspect(observation, seed=seed)
        visible = copy.deepcopy(visible)
        visible["edge_decision"] = self.navigation.evaluate(observation, visible, movement)
        if self.run.get("plan") and not (is_survey(self.run) and self.run.get("selection")):
            from .scan_frontier import record_boundary

            plan = copy.deepcopy(self.run["plan"])
            if record_boundary(plan, observation, visible):
                self.update(plan=plan, coverage=summary(plan))
        usable = bool(self.run.get("initial_focus") and visible.get("usable"))
        edge = edge_detected(visible)
        result = (
            self.match(observation, visible)
            if usable
            else {
                "status": "unusable",
                "candidates": [],
                "reason": "image_unusable",
                "message": "This view is not usable at the retained focus height. "
                "Inspect illumination and texture. Changing focus requires a new search.",
            }
        )
        result["observation_id"] = observation["id"]
        if edge:
            for candidate in result.get("candidates", []):
                candidate["edge_observation"] = True
        if edge or purpose in {"edge_return", "interior_route"}:
            retain_candidates(self, observation, result)
        self.update(latest_match=result)
        data = observation, visible, usable, result
        self.navigation.observe(data, movement=movement, purpose="seed" if seed else purpose)
        record_view(self, observation, result, usable=usable, purpose="seed" if seed else purpose)
        return data

    def image_tile(self, *, seed=False, initial=False, purpose="scan"):
        self.view_capacity()
        if not initial:
            if not self.run.get("initial_focus"):
                raise SearchEnd(
                    "paused",
                    "initial_focus_unavailable",
                    "This search has no established initial focus. Start a new search; "
                    "Resume will not run autofocus.",
                )
            phase = "checking_anchor" if purpose == "anchor_recheck" else "capturing"
            data = self.process_view(self.capture(phase), seed=seed, purpose=purpose)
            if edge_turnback(data[1]) and purpose != "edge_return":
                raise EdgeTurnback(data)
            return data
        if self.run.get("initial_view_started"):
            raise SearchEnd(
                "paused",
                "initial_focus_unavailable",
                "Initial focusing was not completed. Start a new search to try it again.",
            )
        survey = self.capture("survey")
        self.update(initial_view_started=True)
        visible = self.inspect(survey, seed=seed)
        assumed = not self.run["settings"].get("initial_autofocus", True)
        if assumed:
            observed = copy.deepcopy(survey)
            observed["focus"] = {
                "status": "operator_assumed",
                "verified": False,
                "source": "operator_initial_view",
                "message": "Initial autofocus is off. The operator supplies the focus height; "
                "the Console has not verified focus.",
            }
            self.update(latest_observation=observed, latest_match=None)
            self.remember_initial_focus(observed)
            return self.process_view(observed, seed=seed, visibility=visible)
        focused = self.autofocus(visible.get("focus_roi"))
        observed = self.capture() if focused else survey
        verified = bool((observed.get("focus") or {}).get("verified"))
        if focused and verified:
            self.remember_initial_focus(observed)
            return self.process_view(observed, seed=seed)
        self.account_view(observed)
        failure = self.focus_failure or {
            "reason": "focus_not_verified",
            "message": "Initial autofocus reported success, but did not verify this capture. "
            "Inspect autofocus status, then start a new search.",
        }
        result = {
            "status": "unusable",
            "candidates": [],
            **failure,
            "observation_id": observed["id"],
        }
        self.update(latest_match=result)
        record_view(self, observed, result, usable=False, purpose="initial_focus")
        return observed, visible, False, result

    def revisit(self, observation, visibility, usable, result):
        from .scan_planner import revisit_tile

        if is_survey(self.run) and self.run.get("selection"):
            return
        plan = copy.deepcopy(self.run["plan"])
        if not usable or not plan or plan["current"] is not None:
            return
        prior = next(
            (
                tile
                for tile in plan["tiles"].values()
                if tile["status"] == "visited"
                and not tile["usable"]
                and same_pose(self.check()[0], tile["position_rotations"])
            ),
            None,
        )
        if prior is None:
            return
        identifier = prior["observation_id"]
        revisit_tile(
            plan,
            prior["id"],
            observation,
            visibility,
            usable=usable,
            match_status=result["status"],
        )
        rows = copy.deepcopy(self.run["tiles"])
        row = next(item for item in rows if item["observation_id"] == identifier)
        earlier = {key: value for key, value in row.items() if key != "previous_observations"}
        row["previous_observations"] = [*row.get("previous_observations", []), earlier]
        row.update(
            observation_id=observation["id"],
            artifact=observation["artifact"],
            position_rotations=observation["position_rotations"],
            visibility=visibility,
            usable=usable,
            focus=copy.deepcopy(observation.get("focus")),
            match_status=result["status"],
        )
        self.update(plan=plan, tiles=rows, coverage=summary(plan))

    def execute(self, resume):
        while True:
            try:
                return self._execute(resume)
            except EdgeTurnback as edge:
                if is_survey(self.run) and self.run.get("selection"):
                    # Returning to the chosen target must not restart exploration
                    # or replace the pinned ranking after an edge interruption.
                    raise SearchEnd(
                        "paused",
                        "best_return_edge",
                        "An edge interrupted the best-candidate return. The measured position "
                        "and rankings are retained. Inspect the image before resuming.",
                    ) from edge
                self.navigation.begin_edge(edge.data)
                self.navigation.return_inside()
                resume = False

    def _execute(self, resume):
        self.boundary()
        if (self.run.get("route_continuation") or {}).get("uncertain"):
            raise SearchEnd(
                "paused",
                "interior_route_uncertain",
                "The route corner was not reached. Start a new search from the inspected view.",
            )
        prepared = None
        if resume:
            checked = self.resume_check()
            observed, visible, usable, result = self.process_view(
                checked, seed=self.run["plan"] is None
            )
            if self.run.get("edge_return"):
                self.navigation.return_inside()
                return self._execute(False)
            if edge_turnback(visible):
                raise EdgeTurnback((observed, visible, usable, result))
            self.revisit(observed, visible, usable, result)
            retain_candidates(self, observed, result)
            if not is_survey(self.run) and (
                self.run.get("continuation")
                or (
                    usable
                    and result["status"] == "matched"
                    and len(accepted_candidates(result)) == 1
                )
            ):
                uncentered = center_candidate(self, observed, visible, result)
                if uncentered is not None:
                    observed, visible, usable, result = uncentered
            if not is_survey(self.run) and result["status"] == "ambiguous":
                raise SearchEnd(
                    "paused",
                    "ambiguous_match",
                    "Several image candidates remain. Inspect their overlays before continuing.",
                )
            prepared = observed, visible, usable, result
        if is_survey(self.run) and self.run.get("selection"):
            return finish_survey(self)
        while True:
            self.boundary()
            plan = copy.deepcopy(self.run["plan"])
            tile = next_tile(plan, self.run["context"]["position"]) if plan else None
            if plan and tile is None:
                coverage = summary(plan)
                self.update(plan=plan, coverage=coverage)
                if is_survey(self.run) and coverage.get("survey_complete"):
                    return finish_survey(self)
                explanation = (
                    "The captured-view budget was reached. "
                    if coverage.get("status") == "tile_budget"
                    else "No supported destination is ready. "
                    "Deferred destinations need new usable route evidence. "
                    if coverage.get("deferred")
                    else "The bounded search has no remaining ready destination. "
                )
                raise SearchEnd(
                    "incomplete",
                    coverage.get("status", "coverage_incomplete"),
                    explanation + f"Searched {coverage['searched']}; ready {coverage['ready']}; "
                    f"deferred {coverage['deferred']}; boundary-deferred "
                    f"{coverage['boundary_excluded']}. Target absence is not established."
                    + self.boundary_progress(),
                )
            if tile:
                self.update(plan=plan)
                routed = self.navigation.route_to(tile)
                if routed is False:
                    prepared = None
                    continue
                if routed is not None:
                    prepared = routed
                if not same_pose(self.check()[0], tile["target_rotations"]):
                    prepared = self.move(tile["target_rotations"])
            if prepared:
                observed, visible, usable, result = prepared
                prepared = None
            else:
                observed, visible, usable, result = self.image_tile(
                    seed=plan is None, initial=plan is None and not resume
                )
            if plan is None:
                plan = create_plan(
                    observed,
                    self.run["pinned"]["xy"],
                    self.run["context"]["limits"],
                    step_px=self.run["settings"].get("step_px", 200),
                    max_tiles=self.run["settings"]["max_tiles"],
                )
                plan["edge_avoidance"] = copy.deepcopy(self.run.get("edge_events", []))
                tile = next_tile(plan, observed["position_rotations"])
            else:
                # Capture may have added support from the actual measured arrival.
                plan = copy.deepcopy(self.run["plan"])
            record_tile(
                plan, tile["id"], observed, visible, usable=usable, match_status=result["status"]
            )
            if observed.get("movement_warning"):
                plan["gaps"]["arrival:" + tile["id"]] = {
                    "grid": tile["grid"],
                    "reason": "stage_target_mismatch",
                    "target_rotations": tile["target_rotations"],
                    "actual_rotations": observed["position_rotations"],
                    "observation_id": observed["id"],
                }
            row = {
                "tile_id": tile["id"],
                "index": len(self.run["tiles"]),
                "position_rotations": observed["position_rotations"],
                "footprint": plan["tiles"][tile["id"]]["footprint"],
                "visibility": visible,
                "usable": usable,
                "focus": copy.deepcopy(observed.get("focus")),
                "observation_id": observed["id"],
                "artifact": observed["artifact"],
                "match_status": result["status"],
                "movement_warning": observed.get("movement_warning"),
            }
            self.update(plan=plan, tiles=[*self.run["tiles"], row], coverage=summary(plan))
            retain_candidates(self, observed, result)
            if (
                not is_survey(self.run)
                and result["status"] == "ambiguous"
                and not edge_turnback(visible)
            ):
                raise SearchEnd(
                    "paused",
                    "ambiguous_match",
                    "Several image candidates remain. Inspect their overlays before continuing.",
                )
            if (
                not is_survey(self.run)
                and usable
                and not edge_turnback(visible)
                and result["status"] == "matched"
                and len(accepted_candidates(result)) == 1
            ):
                center_candidate(self, observed, visible, result)
            if not usable:
                raise SearchEnd(
                    "paused",
                    result.get("reason", "image_unusable"),
                    result.get("message", "The initial image cannot support a focused search."),
                )
