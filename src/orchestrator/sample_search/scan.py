"""Human-started 5x searches through existing device handlers and leases."""

import copy
import math
import threading
import time
from uuid import uuid4

from orchestrator.transfer_motion import coordinates, fresh, idle, motors

from .acquisition import StageMoveFailure, stage_binding, stationary
from .calibration_profiles import calibration_complete
from .match_confidence import CONFIDENCE_VERSION, DEFAULT_CONFIDENCE_THRESHOLD, confidence_threshold
from .match_jobs import now
from .scan_diagnostics import PositionContextError, append_log, arrival_diagnostics
from .scan_planner import create_plan
from .scan_records import ScanRecords, StorageLimitError
from .scan_survey import WORKFLOW
from .stage_checks import reached
from .wizard import microscope_identity, objective, validate_targets

DEFAULTS = {
    "step_px": 200,
    "max_seconds": 1800,
    "initial_autofocus": True,
    "confidence_threshold": DEFAULT_CONFIDENCE_THRESHOLD,
}


def settings(data):
    if "scan_pace" in data:
        raise ValueError("scan_pace is no longer supported. Send constant step_px spacing.")
    result = {key: data.get(key, value) for key, value in DEFAULTS.items()}
    if type(result["step_px"]) is not int or not 1 <= result["step_px"] <= 2000:
        raise ValueError("step_px must be an integer from 1 to 2000 raw-image pixels.")
    result["confidence_threshold"] = confidence_threshold(result["confidence_threshold"])
    if type(result["initial_autofocus"]) is not bool:
        raise ValueError("initial_autofocus must be true or false.")
    for key, low, high in (("max_seconds", 30, 14400),):
        value = result[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{key} must be a finite number from {low} to {high}.")
    return result


def resumable(run):
    return bool(
        run
        and run.get("workflow") == WORKFLOW
        and run["status"] in {"paused", "interrupted"}
        and not run.get("pending")
        and run.get("latest_observation")
        and run.get("initial_focus")
    )


class ScanManager:
    def __init__(self, owner, root, references, *, matcher=None, clock=None):
        from .scan_matching import match_pair

        self.owner, self.adapter, self.references = owner, owner.adapter, references
        self.records = ScanRecords(root)
        from .scan_fault_statistics import FaultStatistics

        self.fault_statistics = FaultStatistics(self.records.root)
        self.matcher = matcher or match_pair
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
        if saved and not saved[0].get("panel_cleared"):
            self.current = saved[0]

    @property
    def busy(self):
        return self.active is not None

    def _summary(self, run):
        return {
            **{
                key: run.get(key) for key in ("id", "status", "started_at", "updated_at", "message")
            },
            "tiles": len(run.get("tiles", [])),
            "can_resume": resumable(run),
        }

    def history(self):
        return [self._summary(run) for run in self.records.all()]

    def state(self, page):
        with self.lock:
            run = copy.deepcopy(self.current)
            if run:
                run["settings"].setdefault("initial_autofocus", True)
                if run.get("workflow") == WORKFLOW:
                    run["settings"].setdefault("step_px", 200)
                run["settings"].setdefault("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)
                run["can_resume"] = resumable(run)
                if run.get("workflow") != WORKFLOW:
                    run["resume_blocked_reason"] = (
                        "This saved search used a retired workflow. "
                        "Start a new search with constant spacing."
                    )
                elif run["status"] in {"paused", "interrupted"} and not run.get("initial_focus"):
                    run["resume_blocked_reason"] = (
                        "Initial focus was not established. Start a new search."
                    )
                if self.active:
                    run["elapsed_s"] = run.get("elapsed_s", 0) + max(
                        0, self.clock() - self.active["segment_start"]
                    )
                for key in ("pinned", "context", "pending", "plan"):
                    run.pop(key, None)
        return {
            "busy": self.busy,
            "has_control": self.adapter.owns(page),
            "defaults": dict(DEFAULTS),
            "run": run,
            "history": self.history(),
            "fault_statistics": self.fault_statistics.snapshot(),
        }

    def reset_fault_statistics(self, page):
        """Reset display counters only. Run logs and recovery limits are unchanged."""
        self.fault_statistics.reset()
        return self.state(page)

    def artifact(self, identifier, name):
        return self.records.artifact(identifier, name)

    def clear(self, page, identifier):
        """Clear inactive search presentation, retaining its report and image evidence."""
        with self.lock:
            if self.closed:
                raise ValueError("Sample Search is closed.")
            if self.busy:
                raise ValueError(
                    "Stop the current search and wait for it to finish before clearing."
                )
            if self.current is None:
                return self.state(page)
            if self.current["id"] != identifier:
                raise ValueError("The displayed search changed. Refresh before clearing it.")
            cleared = copy.deepcopy(self.current)
            cleared["panel_cleared"] = True
            if cleared["status"] in {"paused", "interrupted"}:
                cleared.update(
                    status="cancelled",
                    phase="cancelled",
                    reason="cleared",
                    message="Search cleared. Saved evidence is retained. "
                    "Start a new search to continue.",
                )
            self.records.save(cleared)
            self.current = None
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
        if objective(microscope) != "5x":
            raise ValueError("Select the 5x objective before starting or resuming a search.")
        return stage, microscope, identity

    def start(self, page, data):
        token = self.owner._token(page)
        if not isinstance(data, dict) or set(data) - {
            *DEFAULTS,
            "reference_id",
            "reference_revision",
            "window_profile_id",
            "window_profile_revision",
        }:
            raise ValueError("Send only the supported automatic search fields.")
        config = settings(data)
        with self.owner.lock, self.lock, self.references.lock:
            stage, _, identity = self._admission(page)
            reference = self.references.load(data.get("reference_id"))
            if reference["revision"] != data.get("reference_revision"):
                raise ValueError("The reference set changed. Refresh it before starting.")
            if "5x" not in reference["lenses"]:
                raise ValueError("Save a 5x reference image before starting.")
            profile, window, grid = self._plan(data, stage)
            axes = motors(stage)
            run = {
                "schema_version": 1,
                "workflow": WORKFLOW,
                "confidence_version": CONFIDENCE_VERSION,
                "id": uuid4().hex,
                "status": "running",
                "phase": "preparing",
                "message": "Preparing the 5x search. Insert stays fixed.",
                "reason": None,
                "started_at": now(),
                "elapsed_s": 0,
                "settings": config,
                "initial_view_started": False,
                "demo": self.owner.demo,
                "reference": {key: reference[key] for key in ("id", "revision", "name")},
                "xy_profile": {key: profile[key] for key in ("id", "revision", "name")},
                "window_profile": {
                    key: copy.deepcopy(window[key]) for key in ("id", "revision", "name", "bounds")
                },
                "pinned": {
                    "reference": copy.deepcopy(reference),
                    "xy": copy.deepcopy(profile),
                    "window": copy.deepcopy(window),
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
            self._supersede()
            self.records.create(
                run, self.references.image_path(reference["lenses"]["5x"]["image_id"])
            )
            self._launch(page, run, resume=False, token=token)
        return self.state(page)

    def _plan(self, data, stage):
        from .window_profiles import complete

        profile = self.owner.stores["xy"].selected("5x")
        if not profile or not calibration_complete(profile, "5x"):
            raise ValueError("Select a ready 5x XY calibration profile first.")
        window = self.owner.window_profiles.load(data.get("window_profile_id"))
        if window["revision"] != data.get("window_profile_revision"):
            raise ValueError("The search window profile changed. Reload it before starting.")
        if not complete(window):
            raise ValueError("Record both diagonal corners in the search window profile first.")
        axes = motors(stage)
        limits = {
            axis: [axes[motor]["lower_limit_rotations"], axes[motor]["upper_limit_rotations"]]
            for axis, motor in (("x", "top"), ("y", "bottom"))
        }
        config = settings(data)
        grid = create_plan(window["bounds"], profile, limits, step_px=config["step_px"])
        return profile, window, grid

    def plan(self, page, data):
        """Read-only preview; starting motion still requires normal admission."""
        if not isinstance(data, dict) or set(data) - {
            "window_profile_id",
            "window_profile_revision",
            "step_px",
        }:
            raise ValueError("Send only window identity and constant step_px spacing.")
        with self.owner.lock, self.lock:
            stage = self.adapter.stage()
            stationary(stage)
            validate_targets(stage, [coordinates(stage)])
            profile, window, grid = self._plan(data, stage)
            return {
                "grid": grid,
                "window_profile": {
                    key: copy.deepcopy(window[key]) for key in ("id", "revision", "name", "bounds")
                },
                "xy_profile": {key: profile[key] for key in ("id", "revision", "name")},
            }

    def _supersede(self):
        # New search is an explicit replacement of inactive continuations. Keep
        # their evidence under the normal terminal-record retention policy.
        for previous in self.records.all():
            if previous["status"] not in {"paused", "interrupted"}:
                continue
            previous.update(
                status="cancelled",
                phase="cancelled",
                reason="superseded",
                message="A new search replaced this inactive search. Saved evidence is retained.",
            )
            self.records.save(previous)
            if self.current and self.current["id"] == previous["id"]:
                self.current = previous

    def _launch(self, page, run, *, resume, token):
        run.pop("panel_cleared", None)
        run["settings"].setdefault("initial_autofocus", True)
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
        if microscope is not None and (
            objective(microscope) != "5x" or microscope.get("locked") or microscope.get("fault")
        ):
            raise ValueError("The 5x microscope became unavailable or faulted.")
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
        if not moving and any(
            fresh(stage or {}, observed_axes.get(motor, {}))
            and idle(axes[motor])
            and not reached(axes[motor], context["position"][axis])
            for motor, axis in (("top", "x"), ("bottom", "y"))
        ):
            raise PositionContextError(arrival_diagnostics(stage, context["position"]))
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
        current = self.owner.stores["xy"].selected("5x")
        if not current or any(current[key] != run["xy_profile"][key] for key in ("id", "revision")):
            raise ValueError("The selected 5x XY calibration changed. Start a new search.")
        reference = self.references.load(run["reference"]["id"])
        if reference["revision"] != run["reference"]["revision"]:
            raise ValueError("The reference set changed. Start a new search.")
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
            if (run.get("pending") or {}).get("kind") in {"moving", "focusing"}:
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
            if isinstance(error, PositionContextError):
                details["position_comparison"] = error.details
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
                if self.active is job:
                    self.active = None

    def cancel(self, page=None):
        # Stop cannot wait for disk, image workers, or state locks.
        job = self.active
        if job and (page is None or page == job["page"]):
            job["cancel"].set()

    def close(self):
        self.closed = True
        self.cancel()
        job = self.active
        if job and job["thread"] is not threading.current_thread():
            job["thread"].join(timeout=6)
