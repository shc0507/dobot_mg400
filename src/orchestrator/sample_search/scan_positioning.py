"""Explicit moves to saved image targets, independent of automatic scanning."""

import copy
import math
import threading
import time
from uuid import uuid4

from orchestrator.transfer_motion import coordinates, fresh, motors

from .acquisition import stage_binding, stationary
from .calibration_profiles import calibration_compatibility, calibration_complete
from .match_jobs import now
from .offset_center import limits
from .offset_positions import current_bindings, offset_between
from .records import selection_ids, selections
from .scan_refinement import PARENT_OBJECTIVES, marked_target, run_objective, selected_view
from .settlement import settle_stage
from .stage_checks import reached
from .wizard import microscope_identity, validate_targets


class ResultPositioning:
    def __init__(self, scanner):
        self.scanner, self.owner, self.adapter = scanner, scanner.owner, scanner.adapter
        self.active = None
        self.latest = None
        for run in scanner.records.all():
            value = run.get("positioning")
            if value and value.get("status") == "running":
                value.update(
                    status="interrupted",
                    message="Console restarted during positioning. "
                    "Inspect the stage before another move.",
                )
                scanner.records.save(run)
                if scanner.current and scanner.current["id"] == run["id"]:
                    scanner.current = run
            if value and (self.latest is None or value["started_at"] > self.latest["started_at"]):
                self.latest = copy.deepcopy(value)

    def source(self, identifier=None, *, objective="5x"):
        run = self.scanner._objective_runs()[objective]
        if run is None or (identifier is not None and run["id"] != identifier):
            raise ValueError(f"Select the current {objective} search result first.")
        if (
            run.get("workflow") != "fixed_window_v1"
            or run.get("reference_scope") != "search_images"
        ):
            raise ValueError("Use a fixed-window search with an Operation image profile.")
        if run.get("pending") or run["status"] in {"running", "pausing"}:
            raise ValueError("Wait for the search operation to finish before positioning.")
        return run

    @staticmethod
    def target(run, observation_id=None):
        if observation_id is None:
            view = selected_view(run)
        else:
            view = next(
                (
                    row
                    for row in run.get("top_candidates", [])
                    if row["observation_id"] == observation_id
                ),
                None,
            )
        score = (view or {}).get("confidence_score")
        if type(score) not in (int, float) or not math.isfinite(score):
            raise ValueError(
                f"Choose a captured {run_objective(run)} view with a valid geometric match."
            )
        value = marked_target(run, view)
        return copy.deepcopy(view), {axis: value["target_rotations"][axis] for axis in ("x", "y")}

    def readiness(self):
        result = {}
        for lens, parent_lens in PARENT_OBJECTIVES.items():
            value = {
                "ready": False,
                "source_objective": parent_lens,
                "source_run_id": None,
                "observation_id": None,
            }
            try:
                run = self.source(objective=parent_lens)
                self.scanner._parent_choice(run)
                view, target = self.target(run)
                value.update(source_run_id=run["id"], observation_id=view["observation_id"])
                profile = self.owner.stores["offset"].selected()
                if profile is None or not calibration_complete(profile):
                    raise ValueError(
                        "Select a ready Lens Offsets profile to return "
                        f"to the {parent_lens} target."
                    )
                offset = self.offset_delta(profile, parent_lens, lens)
                value.update(
                    ready=True,
                    base_target_rotations=target,
                    offset_delta_rotations=dict(zip(("x", "y"), offset, strict=True)),
                    target_rotations={
                        axis: target[axis] + offset[i] for i, axis in enumerate(("x", "y"))
                    },
                    message=f"Set {lens}, then return to the selected {parent_lens} target "
                    "with the saved lens-offset difference.",
                )
            except (ValueError, KeyError, TypeError) as error:
                value["message"] = str(error)
            result[lens] = value
        return result

    @staticmethod
    def offset_delta(profile, source, destination):
        return offset_between(profile, source, destination)

    def state(self):
        return copy.deepcopy(self.latest)

    def _save(self, job, **changes):
        with self.scanner.lock:
            run = self.scanner.records.load(job["source_run_id"])
            previous = run.get("positioning")
            if previous and previous["id"] != job["record"]["id"]:
                run.setdefault("positioning_history", []).append(copy.deepcopy(previous))
            if run["status"] in {"paused", "interrupted"}:
                run.update(
                    status="cancelled",
                    reason="manual_positioning",
                    message="Manual positioning replaced this paused search. "
                    "Start a new search to scan again.",
                )
            job["record"].update(changes)
            run["positioning"] = copy.deepcopy(job["record"])
            self.scanner.records.save(run)
            if self.scanner.current and self.scanner.current["id"] == run["id"]:
                self.scanner.current = run
            self.latest = copy.deepcopy(job["record"])

    def start(self, page, data, *, offset=False, parent=False):
        fields = (
            {"id", "objective", "offset_profile_id", "offset_profile_revision"}
            if offset
            else {"id", "observation_id"}
        )
        if not isinstance(data, dict) or set(data) != fields:
            raise ValueError(
                "Send only the saved search, target image, and required lens profile identities."
            )
        self.scanner.records.directory(data["id"])
        lens = data.get("objective", "5x")
        if offset and lens not in ("20x", "50x"):
            raise ValueError("Choose 20x or 50x for lens-offset positioning.")
        token = self.owner._token(page)
        with self.owner.lock, self.scanner.lock:
            stage, microscope, identity = self.scanner._admission(page)
            if offset:
                source_lens = PARENT_OBJECTIVES[lens] if parent else "5x"
            else:
                source_lens = run_objective(self.scanner.records.load(data["id"]))
                if source_lens not in ("5x", "20x", "50x"):
                    raise ValueError(
                        "Choose a captured view from the current 5x, 20x, or 50x search."
                    )
            run = self.source(data["id"], objective=source_lens)
            if parent:
                self.scanner._parent_choice(run)
            if not offset:
                lens = source_lens
            view, target = self.target(run, None if offset else data["observation_id"])
            context = run["context"]
            if list(stage_binding(stage))[:2] != context["stage"][:2]:
                raise ValueError(
                    "The stage reference changed since this search. "
                    "Start a new search before positioning."
                )
            if not reached(motors(stage)["insert"], context["insert"]):
                raise ValueError(
                    "Insert changed since this search. Start a new search before positioning."
                )
            if list(identity)[2:4] != context["microscope"][2:4]:
                raise ValueError("The turret calibration changed since this search.")
            profile = None
            base = dict(target)
            if offset:
                profile = self.owner.stores["offset"].selected()
                if profile is None or any(
                    profile[key] != data["offset_profile_" + key] for key in ("id", "revision")
                ):
                    raise ValueError(
                        "The selected Lens Offsets profile changed. Refresh before positioning."
                    )
                bindings = {
                    **(run["pinned"]["xy"].get("bindings") or {}),
                    **current_bindings(stage, microscope, coordinates(stage)),
                }
                compatible = calibration_compatibility(profile, bindings)
                if not calibration_complete(profile) or not compatible["compatible"]:
                    raise ValueError("Select a ready, compatible Lens Offsets profile.")
                delta = self.offset_delta(profile, source_lens, lens)
                target = {axis: base[axis] + delta[i] for i, axis in enumerate(("x", "y"))}
            validate_targets(stage, [target])
            record = {
                "id": uuid4().hex,
                "status": "running",
                "action": "center_parent"
                if parent
                else "center_5x"
                if offset
                else "center_candidate",
                "objective": lens,
                "source_objective": source_lens,
                "source_run_id": run["id"],
                "observation_id": view["observation_id"],
                "started_at": now(),
                "base_target_rotations": base,
                "target_rotations": target,
                "offset_profile": {key: profile[key] for key in ("id", "revision", "name")}
                if profile
                else None,
                "offset_delta_rotations": dict(zip(("x", "y"), delta, strict=True))
                if offset
                else None,
                "message": "Moving to the saved target center.",
                "optical_alignment_verified": False,
            }
            job = {
                "page": page,
                "token": token,
                "cancel": threading.Event(),
                "deadline": time.monotonic() + 240,
                "source_run_id": run["id"],
                "view": view,
                "record": record,
                "stage": stage_binding(stage),
                "microscope": identity,
                "objective": microscope.get("objective_id"),
                "insert": coordinates(stage)["insert"],
                "limits": limits(stage),
                "profiles": selection_ids(selections(self.owner.stores)),
            }
            worker = threading.Thread(target=self._run, args=(job,), daemon=True)
            job["thread"] = worker
            self._save(job)
            try:
                with self.owner.fence:
                    self.owner._assert_token(page, token)
                    self.owner.active = self.active = job
                    worker.start()
            except Exception:
                self.owner.active = self.active = None
                self._save(
                    job, status="cancelled", message="Positioning was cancelled before dispatch."
                )
                raise
        return self.scanner.state(page)

    def _check(self, job):
        self.owner._assert_token(job["page"], job["token"])
        if job["cancel"].is_set() or self.owner.closed or self.scanner.closed:
            raise ValueError("Positioning was cancelled. No further steps will run.")
        if time.monotonic() >= job["deadline"]:
            raise ValueError("Positioning timed out.")
        if not self.adapter.owns(job["page"]):
            raise ValueError("Stage or microscope control was lost.")
        stage, microscope = self.adapter.stage(), self.adapter.microscope()
        if (
            stage_binding(stage) != job["stage"]
            or microscope_identity(microscope) != job["microscope"]
        ):
            raise ValueError(
                "A device identity, reference, or Stop revision changed during positioning."
            )
        if microscope.get("objective_id") != job["objective"] or limits(stage) != job["limits"]:
            raise ValueError("The objective or stage limits changed during positioning.")
        if microscope.get("busy") or microscope.get("locked") or microscope.get("fault"):
            raise ValueError("The microscope became busy, locked, or faulted.")
        if (
            stage.get("locked")
            or stage.get("fault")
            or not all(fresh(stage, axis) for axis in motors(stage).values())
        ):
            raise ValueError("Fresh, healthy encoder feedback is unavailable.")
        if not reached(motors(stage)["insert"], job["insert"]):
            raise ValueError("Insert moved during positioning.")
        if selection_ids(selections(self.owner.stores)) != job["profiles"]:
            raise ValueError("A selected calibration profile changed during positioning.")
        return stage, microscope

    def _run(self, job):
        try:

            def check():
                return self._check(job)

            check.stage_operation_guard = check
            check.stage_move_progress = lambda operation: self._save(
                job, native_operation=copy.deepcopy(operation)
            )
            self.adapter.move(job["page"], job["record"]["target_rotations"], check)
            stage, settlement = settle_stage(
                self.adapter.stage,
                check,
                clock=getattr(self.adapter, "clock", None),
                sleep=getattr(self.adapter, "sleep", None),
            )
            self._check(job)
            actual = stationary(stage)
            with self.owner.lock, self.scanner.lock:
                self.owner._assert_token(job["page"], job["token"])
                run = self.scanner.records.load(job["source_run_id"])
                if job["record"]["action"] == "center_candidate":
                    run["target_choice"] = {
                        "status": "positioned",
                        "operation_id": job["record"]["id"],
                        "observation_id": job["view"]["observation_id"],
                        "view": {
                            **copy.deepcopy(job["view"]),
                            "footprint_rotations": copy.deepcopy(job["view"]["footprint"]),
                        },
                        "target_rotations": copy.deepcopy(job["record"]["target_rotations"]),
                        "actual_rotations": actual,
                    }
                if run["status"] in {"paused", "interrupted"}:
                    run.update(
                        status="cancelled",
                        reason="manual_positioning",
                        message="Manual positioning replaced this paused search. "
                        "Start a new search to scan again.",
                    )
                self.scanner.records.save(run)
                self._save(
                    job,
                    status="completed",
                    message="Target-center move completed.",
                    actual_rotations=actual,
                    settlement=settlement,
                    completion_basis="stage_handler",
                    finished_at=now(),
                )
        except Exception as error:
            try:
                stops = self.adapter.stop_owned(job["page"])
            except Exception:
                stops = [{"outcome": "unknown"}]
            self._save(
                job,
                status="cancelled" if job["cancel"].is_set() else "failed",
                message=str(error),
                stop_results=stops,
                finished_at=now(),
            )
        finally:
            with self.owner.lock, self.scanner.lock:
                if self.owner.active is job:
                    self.owner.active = None
                if self.active is job:
                    self.active = None

    def cancel(self, page=None):
        job = self.active
        if job and (page is None or job["page"] == page):
            job["cancel"].set()
