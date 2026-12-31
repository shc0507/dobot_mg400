"""Human-started objective searches through existing device handlers and leases."""

import copy
import math
import threading
import time
from uuid import uuid4

from orchestrator.transfer_motion import coordinates, fresh, motors

from .acquisition import StageMoveFailure, stage_binding, stationary
from .calibration_profiles import calibration_complete
from .match_confidence import CONFIDENCE_VERSION, DEFAULT_CONFIDENCE_THRESHOLD, confidence_threshold
from .match_jobs import now
from .scan_alignment import LEGACY_FALLBACK_MESSAGE, legacy_fallback
from .scan_diagnostics import append_log
from .scan_motion import default_step
from .scan_planner import create_plan
from .scan_records import ScanRecords, StorageLimitError
from .scan_refinement import (
    CENTER_MODE,
    OBJECTIVES,
    PARENT_OBJECTIVES,
    footprint_plan,
    objective,
    parent_footprint,
    run_objective,
    search_method,
    selected_view,
)
from .scan_survey import WORKFLOW
from .stage_checks import reached
from .wizard import microscope_identity, validate_targets

DEFAULTS = {
    "step_px": default_step((2592, 1944)),
    "max_seconds": 1800,
    "confidence_threshold": DEFAULT_CONFIDENCE_THRESHOLD,
}


def settings(data, *, dimensions=None):
    if "scan_pace" in data:
        raise ValueError("scan_pace is no longer supported. Send constant step_px spacing.")
    result = {key: data.get(key, value) for key, value in DEFAULTS.items()}
    if "step_px" not in data:
        if data.get("search_method") == "match_current_view":
            result["step_px"] = 200  # Retain the unused alignment grid's original spacing.
        elif dimensions is not None:
            result["step_px"] = default_step(dimensions)
    if type(result["step_px"]) is not int or not 1 <= result["step_px"] <= 2000:
        raise ValueError("step_px must be an integer from 1 to 2000 raw-image pixels.")
    result["confidence_threshold"] = confidence_threshold(result["confidence_threshold"])
    if "initial_autofocus" in data and type(data["initial_autofocus"]) is not bool:
        raise ValueError("initial_autofocus must be true or false.")
    for key, low, high in (("max_seconds", 30, 14400),):
        value = result[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{key} must be a finite number from {low} to {high}.")
    return result


def _xy_summary(profile):
    bindings = profile.get("bindings") or {}
    return {
        **{key: profile[key] for key in ("id", "revision", "name")},
        "width": bindings.get("width"),
        "height": bindings.get("height"),
    }


def _saved(store):
    """The selected profile of a store, or None when none can be read."""
    try:
        return store.selected()
    except (OSError, ValueError):
        return None


def resumable(run):
    return bool(
        run
        and run.get("workflow") == WORKFLOW
        and run["status"] in {"paused", "interrupted"}
        and not run.get("pending")
        and run.get("reference_scope") == "search_images"
        and run.get("prepared_view")
        and not legacy_fallback(run)
    )


class ScanManager:
    def __init__(self, owner, root, references, *, matcher=None, clock=None):
        from .scan_matching import match_pair

        self.owner, self.adapter, self.references = owner, owner.adapter, references
        self.records = ScanRecords(root)
        from .scan_fault_statistics import FaultStatistics

        self.fault_statistics = FaultStatistics(self.records.root)
        self.matcher = matcher or match_pair
        # The private worker process can run beside a stage move.
        self.match_ahead = matcher is None
        self.clock = clock or time.monotonic
        self.lock = threading.RLock()
        self.active, self.current, self.closed = None, None, False
        saved = self.records.all()
        for run in saved:
            if run["status"] in {"running", "pausing"}:
                run.update(
                    status="interrupted",
                    phase="interrupted",
                    message="Console restarted. Inspect the saved search before resuming.",
                )
                self.records.save(run)
        selected = self.records.current_id()
        if selected is not None:
            self.current = next((row for row in saved if row["id"] == selected), None)
        elif saved and not self.records.panel_path.exists() and not saved[0].get("panel_cleared"):
            self.current = saved[0]
            self.records.select(self.current["id"])
        self._timing = {}
        for run in self._objective_runs().values():
            if run:
                self._count_timing(run)
        from .scan_positioning import ResultPositioning

        self.positioning = ResultPositioning(self)

    @property
    def busy(self):
        return self.active is not None or self.positioning.active is not None

    def center_candidate(self, page, data):
        return self.positioning.start(page, data)

    def center_5x(self, page, data):
        return self.positioning.start(page, data, offset=True)

    def center_parent(self, page, data):
        return self.positioning.start(page, data, offset=True, parent=True)

    def _parent_choice(self, parent):
        if run_objective(parent) != "20x":
            return
        base = self._objective_runs()["5x"]
        pinned = (parent.get("pinned") or {}).get("parent") or {}
        if (
            base is None
            or parent.get("parent_run_id") != base["id"]
            or not selected_view(base)
            or (pinned.get("winning_view") or {}).get("observation_id")
            != selected_view(base).get("observation_id")
        ):
            raise ValueError("Run 20x for the currently selected 5x target before starting 50x.")

    def _count_timing(self, run):
        """Keep only totals needed for the slider estimate, never an archive of scans."""
        count = (run.get("grid") or {}).get("completed")
        seconds = run.get("elapsed_s")
        if (
            run.get("workflow") == WORKFLOW
            and run.get("status") == "completed"
            and run.get("search_method", "full_window") == "full_window"
            and type(count) is int
            and count > 0
            and type(seconds) in (float, int)
            and math.isfinite(seconds)
            and seconds > 0
        ):
            lens = run_objective(run)
            elapsed, captures = self._timing.get(lens, (0, 0))
            self._timing[lens] = elapsed + seconds, captures + count

    def history(self):
        """Kept for clients that still request the retired history endpoint."""
        return []

    def _objective_runs(self):
        selected = self.records.panel_selection()["objectives"]
        runs = dict.fromkeys(OBJECTIVES)
        for lens, identifier in selected.items():
            if identifier is not None:
                try:
                    runs[lens] = self.records.load(identifier)
                except ValueError:
                    pass  # Cleared or retention-pruned records do not reappear.
        if self.current is not None:
            runs[run_objective(self.current)] = self.current
        return runs

    def _refinement(self, parent, objective="20x"):
        parent_objective = PARENT_OBJECTIVES[objective]
        result = {"ready": False, "parent_run_id": None, "footprint_rotations": None}
        try:
            if parent is None:
                raise ValueError(
                    f"Complete a {parent_objective} search with a scored winning image first."
                )
            parent_footprint(parent, child_objective=objective)
            self._parent_choice(parent)
        except ValueError as error:
            return {**result, "message": str(error)}
        return {
            **result,
            "ready": True,
            "parent_run_id": parent["id"],
            "footprint_rotations": copy.deepcopy(selected_view(parent)["footprint_rotations"]),
            "message": (
                f"Ready to search the winning {parent_objective} image window at {objective}."
            ),
        }

    def state(self, page):
        with self.lock:

            def public(value):
                run = copy.deepcopy(value)
                if run is None:
                    return None
                if run.get("workflow") == WORKFLOW:
                    run["settings"].setdefault("step_px", 200)
                run["settings"].setdefault("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)
                run["can_resume"] = resumable(run)
                if run.get("workflow") != WORKFLOW:
                    run["resume_blocked_reason"] = (
                        "This saved search used a retired workflow. "
                        "Start a new search with constant spacing."
                    )
                elif run.get("reference_scope") != "search_images":
                    run["resume_blocked_reason"] = (
                        "This saved search used calibration test images. "
                        "Start a new search with an Operation image profile."
                    )
                elif legacy_fallback(run):
                    run["resume_blocked_reason"] = LEGACY_FALLBACK_MESSAGE
                if self.active and run["id"] == self.active["run"]["id"]:
                    run["elapsed_s"] = run.get("elapsed_s", 0) + max(
                        0, self.clock() - self.active["segment_start"]
                    )
                for key in ("pinned", "context", "pending", "plan"):
                    run.pop(key, None)
                run.setdefault("objective", "5x")
                run.setdefault("search_method", "full_window")
                return run

            objective_runs = self._objective_runs()
            run = public(self.current)
            runs = {lens: public(value) for lens, value in objective_runs.items()}
            refinements = {
                lens: self._refinement(objective_runs[parent], lens)
                for lens, parent in PARENT_OBJECTIVES.items()
            }
            profiles = {}
            for lens in OBJECTIVES:
                profile = self.owner.stores["xy"].selected(lens)
                profiles[lens] = _xy_summary(profile) if profile else None
            timing = {lens: elapsed / count for lens, (elapsed, count) in self._timing.items()}
            window = _saved(self.owner.window_profiles)
            offsets = _saved(self.owner.stores["offset"])
        return {
            "busy": self.busy,
            "has_control": self.adapter.owns(page),
            "defaults": dict(DEFAULTS),
            "run": run,
            "runs_by_objective": runs,
            "refinement": refinements["20x"],
            "refinements_by_objective": refinements,
            "selected_xy_profiles": profiles,
            "search_setup": {
                "window_profile": {
                    key: copy.deepcopy(window[key]) for key in ("id", "revision", "name", "bounds")
                }
                if window and window["bounds"]
                else None,
                "offset_profile": {
                    **{key: offsets[key] for key in ("id", "revision", "name")},
                    "ready": calibration_complete(offsets),
                }
                if offsets
                else None,
            },
            "history": self.history(),
            "seconds_per_capture_by_objective": timing,
            "fault_statistics": self.fault_statistics.snapshot(),
            "positioning": self.positioning.state(),
            "centering_by_objective": self.positioning.readiness(),
        }

    def reset_fault_statistics(self, page):
        """Reset display counters only. Run logs and recovery limits are unchanged."""
        self.fault_statistics.reset()
        return self.state(page)

    def artifact(self, identifier, name):
        return self.records.artifact(identifier, name)

    def _check_capture_writer(self, target, microscope=None):
        # Cancellation can end the worker before the native writer drains.
        if (target.get("pending") or {}).get("kind") != "capturing":
            return
        if microscope is None:
            microscope = self.adapter.microscope()
        if (
            microscope.get("busy") is not False
            or not isinstance(microscope.get("instance"), str)
            or not microscope["instance"]
        ):
            raise ValueError(
                "Wait for the microscope capture to finish before clearing this search."
            )

    def _forget(self, identifier):
        if self.current and self.current["id"] == identifier:
            self.current = None
        if (self.positioning.latest or {}).get("source_run_id") == identifier:
            self.positioning.latest = None

    def _reload_after_cleanup_error(self, identifier):
        # A partial deletion leaves a non-resumable checkpoint for an explicit retry.
        if self.current and self.current["id"] == identifier:
            try:
                self.current = self.records.load(identifier)
            except (OSError, ValueError):
                self._forget(identifier)

    def clear(self, page, identifier):
        """Delete only the displayed inactive run and its owned temporary evidence."""
        with self.lock:
            if self.closed:
                raise ValueError("Sample Search is closed.")
            if self.busy:
                raise ValueError(
                    "Stop the current search and wait for it to finish before clearing."
                )
            selected = [
                run for run in self._objective_runs().values() if run and run["id"] == identifier
            ]
            if not selected:
                if self.current is None:
                    return self.state(page)
                raise ValueError("The displayed search changed. Refresh before clearing it.")
            self._check_capture_writer(selected[0])
            try:
                self.records.delete(identifier)
            except OSError:
                self._reload_after_cleanup_error(identifier)
                raise
            self._forget(identifier)
        return self.state(page)

    def _admission(self, page):
        if self.closed:
            raise ValueError("Sample Search is closed.")
        self.owner._available(self.adapter.owns(page))
        if self.busy:
            raise ValueError("Pause or stop the current search first.")
        stage, microscope = self.adapter.stage(), self.adapter.microscope()
        stationary(stage)
        validate_targets(stage, [coordinates(stage)])
        identity = microscope_identity(microscope)
        if microscope.get("busy") or microscope.get("locked") or microscope.get("fault"):
            raise ValueError("Wait for a ready microscope before searching.")
        return stage, microscope, identity

    def start(self, page, data):
        token = self.owner._token(page)
        if not isinstance(data, dict) or set(data) - {
            *DEFAULTS,
            "initial_autofocus",  # Legacy clients: accepted but never enables autofocus.
            "reference_id",
            "reference_revision",
            "window_profile_id",
            "window_profile_revision",
            "objective",
            "parent_run_id",
            "search_method",
        }:
            raise ValueError("Send only the supported automatic search fields.")
        config = settings(data)
        lens = objective(data.get("objective", "5x"))
        method = search_method(data.get("search_method", "full_window"), lens=lens)
        with self.owner.lock, self.lock, self.references.lock:
            stage, microscope, identity = self._admission(page)
            reference = self.references.load(data.get("reference_id"))
            if reference["revision"] != data.get("reference_revision"):
                raise ValueError("The reference set changed. Refresh it before starting.")
            if lens not in reference["lenses"]:
                raise ValueError(f"Save a {lens} reference image before starting.")
            profile, window, grid = self._plan(data, stage)
            config["step_px"] = grid["step_px"]
            parent = self._parent(data) if lens in PARENT_OBJECTIVES else None
            if parent and reference["id"] != parent["reference"]["id"]:
                raise ValueError(
                    "Use the same search image profile as the completed "
                    f"{PARENT_OBJECTIVES[lens]} search."
                )
            axes = motors(stage)
            run = {
                "schema_version": 1,
                "workflow": WORKFLOW,
                "objective": lens,
                "search_method": method,
                "alignment": {"phase": "pending", "fallback_started": False}
                if method == "match_current_view"
                else None,
                "finish_mode": CENTER_MODE,
                "parent_run_id": parent["id"] if parent else None,
                "confidence_version": CONFIDENCE_VERSION,
                "id": uuid4().hex,
                "status": "running",
                "phase": "preparing",
                "message": f"Preparing the {lens} search. Insert stays fixed.",
                "reason": None,
                "started_at": now(),
                "elapsed_s": 0,
                "settings": config,
                "reference_scope": "search_images",
                "prepared_view": {
                    "objective": lens,
                    "objective_basis": "operator_prepared",
                    "reported_objective_id": microscope.get("objective_id"),
                    "verified": False,
                    "focus_position_pulses": microscope.get("focus_position_pulses"),
                    "autofocus_run": copy.deepcopy(microscope.get("autofocus_run")),
                    "visual_focus": copy.deepcopy(microscope.get("visual_focus")),
                },
                "demo": self.owner.demo,
                "reference": {key: reference[key] for key in ("id", "revision", "name")},
                "xy_profile": _xy_summary(profile),
                "window_profile": {
                    key: copy.deepcopy(window[key]) for key in ("id", "revision", "name", "bounds")
                },
                "pinned": {
                    "reference": copy.deepcopy(reference),
                    "xy": copy.deepcopy(profile),
                    "window": copy.deepcopy(window),
                    "parent": {
                        "id": parent["id"],
                        "winning_view": copy.deepcopy(selected_view(parent)),
                        "reference": copy.deepcopy(parent["reference"]),
                    }
                    if parent
                    else None,
                },
                "context": {
                    "stage": list(stage_binding(stage)),
                    "microscope": list(identity),
                    "insert": coordinates(stage)["insert"],
                    "position": coordinates(stage),
                    "limits": {
                        axis: [
                            axes[motor]["lower_limit_rotations"],
                            axes[motor]["upper_limit_rotations"],
                        ]
                        for motor, axis in (("top", "x"), ("bottom", "y"))
                    },
                },
                "tiles": [],
                "candidates": [],
                "observations": [],
                "top_candidates": [],
                "selection": None,
                "latest_observation": None,
                "latest_match": None,
                "grid": grid,
                "winning_view": None,
                "pending": None,
                "result": None,
                "stop_results": None,
                "log": [],
                "log_dropped": 0,
            }
            previous = self._objective_runs()[lens]
            if previous:
                self._check_capture_writer(previous, microscope)
            try:
                self.records.create(
                    run,
                    self.references.image_path(reference["lenses"][lens]["image_id"]),
                    before_replace=self._supersede,
                )
            except OSError:
                if previous:
                    self._reload_after_cleanup_error(previous["id"])
                raise
            if previous:
                self._forget(previous["id"])
            self._launch(page, run, resume=False, token=token)
        return self.state(page)

    def _plan(self, data, stage):
        from .window_profiles import complete

        lens = objective(data.get("objective", "5x"))
        search_method(data.get("search_method", "full_window"), lens=lens)
        profile = self.owner.stores["xy"].selected(lens)
        if not profile or not calibration_complete(profile, lens):
            raise ValueError(f"Select a ready {lens} XY calibration profile first.")
        axes = motors(stage)
        limits = {
            axis: [axes[motor]["lower_limit_rotations"], axes[motor]["upper_limit_rotations"]]
            for axis, motor in (("x", "top"), ("y", "bottom"))
        }
        config = settings(
            data, dimensions=(profile["bindings"]["width"], profile["bindings"]["height"])
        )
        if lens in PARENT_OBJECTIVES:
            parent = self._parent(data)
            grid = footprint_plan(
                parent, profile, limits, step_px=config["step_px"], objective=lens
            )
            window = {
                "id": parent["id"],
                "revision": parent["updated_at"],
                "name": f"Winning {PARENT_OBJECTIVES[lens]} image window",
                "bounds": grid["bounds"],
                "footprint_rotations": copy.deepcopy(grid["polygon"]),
            }
        else:
            if data.get("parent_run_id") is not None:
                raise ValueError("A 5x search uses its saved window, not a parent search.")
            window = self.owner.window_profiles.load(data.get("window_profile_id"))
            if window["revision"] != data.get("window_profile_revision"):
                raise ValueError("The search window profile changed. Reload it before starting.")
            if not complete(window):
                raise ValueError("Record both diagonal corners in the search window profile first.")
            grid = create_plan(
                window["bounds"], profile, limits, step_px=config["step_px"], objective=lens
            )
        return profile, window, grid

    def _parent(self, data):
        lens = objective(data.get("objective", "5x"))
        parent_objective = PARENT_OBJECTIVES[lens]
        parent = self._objective_runs()[parent_objective]
        if parent is None or data.get("parent_run_id") != parent["id"]:
            raise ValueError(
                f"Choose the current completed {parent_objective} search as the {lens} parent."
            )
        parent_footprint(parent, child_objective=lens)
        self._parent_choice(parent)
        return parent

    def plan(self, page, data):
        """Read-only preview; starting motion still requires normal admission."""
        if not isinstance(data, dict) or set(data) - {
            "window_profile_id",
            "window_profile_revision",
            "step_px",
            "objective",
            "parent_run_id",
            "search_method",
        }:
            raise ValueError("Send only window identity and constant step_px spacing.")
        with self.owner.lock, self.lock:
            stage = self.adapter.stage()
            stationary(stage)
            validate_targets(stage, [coordinates(stage)])
            profile, window, grid = self._plan(data, stage)
            return {
                "objective": objective(data.get("objective", "5x")),
                "search_method": data.get("search_method", "full_window"),
                "parent_run_id": data.get("parent_run_id"),
                "grid": grid,
                "window_profile": {
                    key: copy.deepcopy(window[key]) for key in ("id", "revision", "name", "bounds")
                },
                "xy_profile": _xy_summary(profile),
            }

    def _supersede(self, lens):
        # Another objective's results stay visible, but a paused continuation
        # must not survive a new search with a different target or setup.
        for objective_id, previous in self._objective_runs().items():
            if (
                objective_id == lens
                or not previous
                or previous["status"] not in {"paused", "interrupted"}
            ):
                continue
            previous = dict(
                previous,
                status="cancelled",
                phase="cancelled",
                reason="superseded",
                message="A new search cancelled this inactive search.",
            )
            self.records.save(previous)
            if self.current and self.current["id"] == previous["id"]:
                self.current = previous

    def _launch(self, page, run, *, resume, token):
        run.pop("panel_cleared", None)
        run["settings"].pop("initial_autofocus", None)
        run["settings"].setdefault("step_px", 200)
        run["settings"].setdefault("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)
        job = {
            "page": page,
            "token": token,
            "cancel": threading.Event(),
            "pause": threading.Event(),
            "segment_start": self.clock(),
            "moving": False,
            "run": run,
        }
        run.update(status="running", phase="resuming" if resume else "preparing", reason=None)
        self.records.save(run)
        self.records.select(run["id"])
        worker = threading.Thread(target=self._run, args=(job, resume), daemon=True)
        job["thread"] = worker
        try:
            with self.owner.fence:
                self.owner._assert_token(page, token)
                self.current, self.active = run, job
                worker.start()
        except ValueError:
            # Stop must not wait for a checkpoint write. Close the rejected
            # durable intent after releasing its short launch fence.
            run.update(
                status="cancelled",
                phase="cancelled",
                reason="cancelled_before_start",
                message="Stop cancelled this request before the search worker started.",
            )
            self.records.save(run)
            self.current = run
            raise

    def pause(self, page, identifier):
        with self.lock:
            job = self.active
            if not job or job["run"]["id"] != identifier or job["page"] != page:
                raise ValueError("Only the page running this search can pause it.")
            job["pause"].set()
            job["run"].update(
                status="pausing", message="Pause requested. Finishing the current bounded action."
            )
            self.records.save(job["run"])
        return self.state(page)

    def resume(self, page, identifier):
        token = self.owner._token(page)
        with self.owner.lock, self.lock:
            self._admission(page)
            run = self.records.load(identifier)
            if run.get("workflow") != WORKFLOW:
                raise ValueError(
                    "This saved search cannot resume because its workflow is retired. "
                    "Start a new search with constant spacing."
                )
            if run.get("reference_scope") != "search_images":
                raise ValueError("Start a new search with an Operation image profile.")
            if legacy_fallback(run):
                raise ValueError(LEGACY_FALLBACK_MESSAGE)
            if not resumable(run):
                raise ValueError(
                    "This search cannot resume. "
                    "An unfinished command or final result requires a new search."
                )
            self._context(run, page)
            self._launch(page, run, resume=True, token=token)
        return self.state(page)

    def _context(
        self,
        run,
        page,
        *,
        moving=False,
        readings=None,
        readiness_only=False,
        allow_axis_faults=False,
    ):
        if not self.adapter.owns(page):
            raise ValueError("Stage or microscope control was lost.")
        stage, microscope = (
            readings if readings is not None else (self.adapter.stage(), self.adapter.microscope())
        )
        context = run["context"]
        if stage is not None and (stage.get("fault") or stage.get("locked")):
            raise ValueError("The stage became faulted or locked. Inspect its status.")
        if (stage is not None and list(stage_binding(stage)) != context["stage"]) or (
            microscope is not None
            and list(microscope_identity(microscope)) != context["microscope"]
        ):
            raise ValueError(
                "A device, reference, camera, turret profile, or Stop revision changed. "
                "Start a new search."
            )
        if microscope is not None and (microscope.get("locked") or microscope.get("fault")):
            raise ValueError("The microscope became unavailable or faulted.")
        if microscope is not None and microscope.get("objective_id") != (
            run.get("prepared_view") or {}
        ).get("reported_objective_id"):
            raise ValueError(
                "The reported objective changed during this search. Start a new search."
            )
        axes = motors(stage or {})
        for name, axis in axes.items():
            if not allow_axis_faults and axis.get("fault") not in (None, "none"):
                raise ValueError(f"Stage {name} axis fault: {axis['fault']}.")
        if not readiness_only and not all(
            fresh(stage, axes.get(name, {})) for name in ("top", "bottom", "insert")
        ):
            raise ValueError("Stage feedback became unavailable or faulted.")
        if not moving and not readiness_only:
            stationary(stage)
        observed_axes = {
            name: {**axis, "fault": "none"} if allow_axis_faults else axis
            for name, axis in axes.items()
        }
        if fresh(stage or {}, observed_axes.get("insert", {})) and not reached(
            axes["insert"], context["insert"]
        ):
            raise ValueError("Insert changed during the search. Start a new search.")
        # The operator keeps X/Y undisturbed. Saved measured positions are
        # evidence, not an admission check during capture or Resume.
        for motor, axis in (("top", "x"), ("bottom", "y")):
            if (
                motor in axes
                and [
                    axes[motor].get("lower_limit_rotations"),
                    axes[motor].get("upper_limit_rotations"),
                ]
                != context["limits"][axis]
            ):
                raise ValueError("The stage travel limits changed. Start a new search.")
        lens = run_objective(run)
        current = self.owner.stores["xy"].selected(lens)
        if not current or any(current[key] != run["xy_profile"][key] for key in ("id", "revision")):
            raise ValueError(f"The selected {lens} XY calibration changed. Start a new search.")
        reference = self.references.load(run["reference"]["id"])
        if reference["revision"] != run["reference"]["revision"]:
            raise ValueError("The reference set changed. Start a new search.")
        if lens == "5x":
            window = self.owner.window_profiles.load(run["window_profile"]["id"])
            if window["revision"] != run["window_profile"]["revision"]:
                raise ValueError("The search window profile changed. Start a new search.")
        if not readiness_only and (stage is None or microscope is None):
            raise ValueError("Device status is unavailable.")
        return stage, microscope

    def _run(self, job, resume):
        from .scan_readiness import ReadinessTimeout
        from .scan_runtime import ScanRun, SearchEnd

        run = job["run"]
        runtime = None
        try:
            runtime = ScanRun(self, job)
            runtime.execute(resume)
        except SearchEnd as end:
            append_log(
                run,
                "info"
                if end.status in {"completed", "cancelled"} or end.reason == "operator_pause"
                else "warning",
                end.reason,
                str(end),
                details={"status": end.status},
            )
            run.update(status=end.status, phase=end.status, message=str(end), reason=end.reason)
            if end.stop:
                try:
                    run["stop_results"] = self.adapter.stop_owned(job["page"])
                except Exception:
                    run["stop_results"] = [
                        {"device": name, "outcome": "unknown"} for name in ("stage", "microscope")
                    ]
        except StorageLimitError as error:
            append_log(run, "warning", "storage_budget", str(error))
            run.update(
                status="incomplete",
                phase="incomplete",
                reason="storage_budget",
                message=str(error)
                + " Saved results remain available. Export them and start a smaller search.",
            )
            if (run.get("pending") or {}).get("kind") == "moving":
                # A progress checkpoint can fail while an accepted command is
                # still executing. Evidence capacity must not abandon that job.
                try:
                    run["stop_results"] = self.adapter.stop_owned(job["page"])
                except Exception:
                    run["stop_results"] = [
                        {"device": name, "outcome": "unknown"} for name in ("stage", "microscope")
                    ]
        except Exception as error:
            code = (
                getattr(error, "code", None)
                if getattr(error, "code", None)
                else "readiness_timeout"
                if isinstance(error, ReadinessTimeout)
                else "operation_failed"
            )
            details = {"error_type": type(error).__name__, "pending": run.get("pending")}
            if isinstance(error, StageMoveFailure):
                details["stage_operation"] = error.operation
            if isinstance(error, ReadinessTimeout):
                details["recovery"] = error.details
            append_log(
                run,
                "error",
                code,
                str(error),
                details=details,
            )
            run.update(
                status="cancelled"
                if job["cancel"].is_set() and not isinstance(error, StageMoveFailure)
                else "failed",
                phase="stopped",
                message=str(error),
                reason=code,
            )
            try:
                run["stop_results"] = self.adapter.stop_owned(job["page"])
            except Exception:
                run["stop_results"] = [
                    {"device": name, "outcome": "unknown"} for name in ("stage", "microscope")
                ]
        finally:
            if runtime is not None:
                try:
                    runtime.readiness.faults.abort(
                        run.get("message") or "Search ended before fault recovery completed."
                    )
                except (OSError, ValueError):
                    run.update(
                        status="failed",
                        phase="storage_error",
                        reason="storage_error",
                        message="The search ended but its fault statistics could not be saved.",
                    )
            with self.lock:
                if run["status"] != "completed":
                    from .scan_survey import interrupted_selection

                    interrupted_selection(run)
                if run.get("recovery"):
                    run["recovery"]["active"] = False
                if run.get("fault_recovery"):
                    run["fault_recovery"]["active"] = False
                run["elapsed_s"] += max(0, self.clock() - job["segment_start"])
                try:
                    self.records.save(run)
                except (OSError, ValueError):
                    run.update(
                        status="failed",
                        phase="storage_error",
                        message="The search stopped because its checkpoint could not be saved.",
                        reason="storage_error",
                    )
                    append_log(run, "error", "storage_error", run["message"])
                else:
                    self._count_timing(run)
                if self.active is job:
                    self.active = None

    def cancel(self, page=None):
        # Stop cannot wait for disk, image workers, or state locks.
        self.positioning.cancel(page)
        job = self.active
        if job and (page is None or page == job["page"]):
            job["cancel"].set()

    def close(self):
        self.closed = True
        self.cancel()
        job = self.active
        if job and job["thread"] is not threading.current_thread():
            job["thread"].join(timeout=6)
        job = self.positioning.active
        if job and job["thread"] is not threading.current_thread():
            job["thread"].join(timeout=6)
