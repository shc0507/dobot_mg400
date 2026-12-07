"""Human calibration drafts and explicit acquisition through existing device leases."""

import copy
import inspect
import threading
import time

from orchestrator.transfer_motion import coordinates, fresh, idle, motors
from orchestrator.transfer_profiles import _text

from .acquisition import LENS_IDS, point, stage_binding, stationary
from .calibration_profiles import (
    CalibrationProfileStore,
    calculate_profile,
    calibration_compatibility,
    import_legacy,
    new_calibration,
    separate_objective,
    set_offset_pairs,
    set_points,
)
from .paired_calibration import paired_progress
from .records import (
    compatibility,
    evidence,
    finish_record,
    focus_evidence,
    selection_ids,
    selections,
)
from .registration import LENSES
from .stage_checks import reached
from .wizard import centered, microscope_identity, objective, same_pose, validate_targets

MAX_PAGES = 32
MAX_CAPTURES = 128
OPERATION_TIMEOUT = 600
BACKGROUND = {"capture", "autofocus", "objective"}
KINDS = ("xy", "offset")


def kind_of(data):
    kind = data.get("kind")
    if kind not in KINDS:
        raise ValueError("Choose XY calibration or lens offsets.")
    return kind


def section(kind, draft=None, saved=False, objective="5x"):
    draft = draft or new_calibration(kind, objective=objective)
    return {
        "draft": draft,
        "loaded_revision": draft["revision"] if saved else None,
        "context": None,
        "center": None,
    }


def bindings_for(observation):
    return {
        **copy.deepcopy(observation["bindings"]),
        "insert_rotations": observation["position_rotations"]["insert"],
    }


def require_editable_xy(profile):
    if profile["schema_version"] == 3:
        raise ValueError(
            "This paired XY mapping is read only. "
            "Select New 4-point calibration to collect points or calculate a new mapping."
        )


class SampleSearchManager:
    def __init__(self, store, adapter, demo=False):
        self.store, self.adapter, self.demo = store, adapter, demo
        self.stores = {kind: CalibrationProfileStore(store.root / kind, kind) for kind in KINDS}
        self.lock, self.fence = threading.RLock(), threading.RLock()
        self.generation, self.page_generations = 0, {}
        self.stop_results = None
        self.pages, self.active, self.closed = {}, None, False

    def _token(self, page):
        with self.fence:
            return self.generation, self.page_generations.get(page, 0)

    def _assert_token(self, page, token):
        if self.closed or self._token(page) != token:
            raise ValueError("Sample Search was cancelled. No further steps will run.")

    def _session(self, page):
        page = _text(page, "Console page identity", 256)
        if page not in self.pages:
            if len(self.pages) >= MAX_PAGES:
                raise ValueError(
                    "Too many calibration pages are open. Restart the Console session."
                )
            xy_drafts = {lens: section("xy", objective=lens) for lens in LENSES}
            self.pages[page] = {
                "xy_drafts": xy_drafts,
                "calibration": {"xy": xy_drafts["5x"], "offset": section("offset")},
                "observation": None,
                "lens_evidence": {},
                "camera_evidence": None,
                "focus_evidence": None,
                "coordinate_preview": None,
                "captures": {},
                "operation": {"status": "idle", "message": "Ready."},
                "token": self._token(page),
            }
        session = self.pages[page]
        token = self._token(page)
        if session["token"] != token:
            session.update(
                token=token,
                observation=None,
                lens_evidence={},
                camera_evidence=None,
                focus_evidence=None,
                coordinate_preview=None,
            )
            for value in session["calibration"].values():
                value["center"] = None
            session["operation"] = {
                "status": "cancelled",
                "message": "Stopped. Saved calibration points are unchanged.",
                "stop_results": self.stop_results,
            }
        return session

    def _available(self, owned=True):
        if self.closed:
            raise ValueError("Sample Search is closed.")
        if self.active is not None:
            raise ValueError("Wait for the current Sample Search operation or press Stop.")
        scan = getattr(self, "scan", None)
        if scan is not None and scan.busy:
            raise ValueError("Pause or stop automatic search before another operation.")
        if not owned:
            raise ValueError("Take control of both stage and microscope first.")

    def _context_check(self, value, stage, microscope):
        context = value["context"]
        if context is None:
            return
        if stage_binding(stage)[:2] != context["stage"]:
            raise ValueError("The stage reference changed. Start a new calibration profile.")
        if microscope_identity(microscope)[:-1] != context["microscope"]:
            raise ValueError(
                "The microscope, camera, or turret profile changed. "
                "Start a new calibration profile."
            )
        insert = motors(stage).get("insert", {})
        if not fresh(stage, insert) or not reached(insert, context["insert"]):
            raise ValueError(
                "Insert changed or its measurement is unavailable. "
                "Keep Insert fixed during calibration."
            )

    def _compatibility(self, profile, observation, stage, microscope, lens=None):
        return compatibility(profile, observation, stage, microscope, lens)

    def _coordinate_preview(self, session, data, stage, microscope):
        from .coordinates import preview_coordinates

        observation = session["observation"]
        if not observation or data.get("observation_id") != observation["id"]:
            raise ValueError("Capture an image, then mark a point in that image.")
        pinned = observation.get("selection") or {}
        if selection_ids(pinned) != selection_ids(selections(self.stores)):
            raise ValueError("Capture again after changing selected calibration profiles.")
        lens = observation["objective"]
        profile = pinned.get("xy", {}).get(lens)
        status = self._compatibility(profile, observation, stage, microscope, lens)
        if not status["compatible"]:
            raise ValueError(
                "The captured image and XY profile are incompatible: "
                + "; ".join(status["mismatches"])
            )
        result = preview_coordinates(
            observation, data.get("point"), profile, pinned.get("offset"), data.get("destination")
        )
        result["selection_ids"] = observation["selection_ids"]
        result["captured_position_rotations"] = copy.deepcopy(observation["position_rotations"])
        session["coordinate_preview"] = result

    def state(self, page):
        stage, microscope = self.adapter.stage(), self.adapter.microscope()
        stage_message = "Stage coordinates and travel limits are ready."
        try:
            stationary(stage)
            validate_targets(stage, [coordinates(stage)])
            stage_ready = True
        except ValueError:
            stage_ready = False
            stage_message = (
                "Open Motion and check X, Y, and Insert calibration, limits, and faults. "
                "Wait for the stage to stop before capturing calibration points."
            )
        owned, legacy = self.adapter.owns(page), self.store.list()
        saved = {
            kind: {
                "profiles": store.list(),
                "selected": {lens: store.selected(lens) for lens in LENSES}
                if kind == "xy"
                else store.selected(),
            }
            for kind, store in self.stores.items()
        }
        with self.lock:
            session = self._session(page)
            calibration = {}
            for kind in KINDS:
                value, stored = session["calibration"][kind], saved[kind]
                progress = {}
                for lens in LENSES:
                    record = value["draft"]["lenses"].get(lens, {})
                    fit = record.get("fit")
                    progress[lens] = {
                        "points": record.get("points", []),
                        "pairs": paired_progress(record.get("points", []))
                        if kind == "xy" and value["draft"]["schema_version"] == 3
                        else record.get("pairs", []),
                        "method": value["draft"].get(
                            "method",
                            "affine_least_squares" if kind == "xy" else "objective_offsets",
                        ),
                        "required_points": 6 if value["draft"]["schema_version"] == 3 else 4,
                        "fit": fit,
                        "ready": bool(fit and fit.get("ready")),
                        "offset_count": len(record.get("pairs", [])),
                        **{
                            key: (fit or {}).get(key)
                            for key in (
                                "offset_rotations",
                                "repeatability_rms_rotations",
                                "repeatability_max_rotations",
                            )
                        },
                    }
                center = copy.deepcopy(value["center"])
                if center:
                    center["used"] = sorted(center["used"])
                lens = value["draft"].get("objective")
                selected = stored["selected"][lens] if kind == "xy" else stored["selected"]
                calibration[kind] = {
                    "draft": value["draft"],
                    "profiles": stored["profiles"],
                    "selected_id": selected["id"] if selected else None,
                    "loaded_revision": value["loaded_revision"],
                    "progress": progress,
                    "pending_center": center,
                    "compatibility": self._compatibility(
                        selected, session["observation"], stage, microscope, lens
                    ),
                    "draft_compatibility": self._compatibility(
                        value["draft"], session["observation"], stage, microscope, lens
                    ),
                }
                if kind == "xy":
                    calibration[kind].update(
                        objective=lens,
                        method=value["draft"].get("method", "affine_least_squares"),
                        selected_ids={
                            key: profile["id"] if profile else None
                            for key, profile in stored["selected"].items()
                        },
                        compatibility_by_objective={
                            key: compatibility(
                                profile,
                                session["lens_evidence"].get(key),
                                stage,
                                microscope,
                                key,
                                latest=session["camera_evidence"],
                            )
                            for key, profile in stored["selected"].items()
                        },
                    )
            preview = session["coordinate_preview"]
            if preview:
                observed = session["observation"]
                selected_now = {
                    "xy": saved["xy"]["selected"],
                    "offset": saved["offset"]["selected"],
                }
                valid = bool(observed and preview["observation_id"] == observed["id"])
                valid = valid and preview["selection_ids"] == selection_ids(selected_now)
                if valid:
                    valid = self._compatibility(
                        selected_now["xy"].get(observed["objective"]),
                        observed,
                        stage,
                        microscope,
                        observed["objective"],
                    )["compatible"]
                if not valid:
                    session["coordinate_preview"] = None
            return copy.deepcopy(
                {
                    "demo": self.demo,
                    "has_control": owned,
                    "scan_busy": bool(getattr(self, "scan", None) and self.scan.busy),
                    "operation": session["operation"],
                    "position": coordinates(stage),
                    "stage_ready": stage_ready,
                    "stage_message": stage_message,
                    "objective": objective(microscope),
                    "observation": session["observation"],
                    "coordinate_preview": session["coordinate_preview"],
                    "calibration": calibration,
                    "legacy_profiles": legacy,
                    "defaults": {
                        **{kind: new_calibration(kind)["name"] for kind in KINDS},
                        "xy_by_objective": {
                            lens: new_calibration("xy", objective=lens)["name"] for lens in LENSES
                        },
                    },
                }
            )

    def _profile_action(self, session, action, data):
        session["coordinate_preview"] = None
        kind = kind_of(data)
        store, value = self.stores[kind], session["calibration"][kind]
        lens = data.get("objective", value["draft"].get("objective", "5x"))
        if kind == "xy" and lens not in LENSES:
            raise ValueError("Choose 5x, 20x, or 50x for the XY profile.")
        if kind == "xy" and action not in {"profile/select", "profile/delete"}:
            value = session["xy_drafts"][lens]
            if session["calibration"]["xy"] is not value:
                session["observation"] = None
            session["calibration"]["xy"] = value
        if action == "profile/objective":
            if kind != "xy":
                raise ValueError("Independent objective drafts are for XY calibration.")
        elif action == "profile/new":
            session["calibration"][kind] = section(
                kind, new_calibration(kind, data.get("name"), objective=lens)
            )
        elif action == "profile/save":
            draft = copy.deepcopy(value["draft"])
            draft["name"] = _text(data.get("name", draft["name"]), "Profile name", 120)
            expected = data.get("expected_revision", value["loaded_revision"])
            if "as_new" in data and type(data["as_new"]) is not bool:
                raise ValueError("Save copy must be true or false.")
            value["draft"] = store.save(
                draft, expected_revision=expected, as_new=data.get("as_new", False)
            )
            value["loaded_revision"] = value["draft"]["revision"]
        elif action == "profile/load":
            loaded = store.load(data.get("id"))
            draft = separate_objective(loaded, lens) if kind == "xy" else loaded
            session["calibration"][kind] = section(kind, draft, saved=draft["id"] == loaded["id"])
        elif action == "profile/select":
            store.select(data.get("id"), lens)
        elif action == "profile/delete":
            store.delete(data.get("id"))
            if kind == "xy":
                active = value["draft"]["objective"]
                for key, draft_value in session["xy_drafts"].items():
                    if draft_value["draft"]["id"] == data.get("id"):
                        session["xy_drafts"][key] = section(kind, objective=key)
                session["calibration"][kind] = session["xy_drafts"][active]
            elif value["draft"]["id"] == data.get("id"):
                session["calibration"][kind] = section(kind)
        elif action == "profile/upload":
            payload = data.get("profile")
            if not isinstance(payload, str):
                raise ValueError("Upload calibration JSON text.")
            session["calibration"][kind] = section(
                kind, store.upload(payload.encode("utf-8"), lens), saved=True
            )
        elif action == "profile/import-legacy":
            draft = import_legacy(self.store.load(data.get("id")), kind, lens)
            session["calibration"][kind] = section(kind, store.save(draft, as_new=True), saved=True)
        else:
            raise ValueError("Unknown calibration profile action.")
        if kind == "xy" and action not in {"profile/select", "profile/delete"}:
            session["xy_drafts"][lens] = session["calibration"][kind]
        if action in {
            "profile/objective",
            "profile/new",
            "profile/load",
            "profile/delete",
            "profile/upload",
            "profile/import-legacy",
        }:
            session["observation"] = None

    def _observation(self, session, kind, data, stage, microscope):
        observation = session["observation"]
        if (
            not observation
            or observation["id"] != data.get("observation_id")
            or observation.get("capture_kind") != kind
        ):
            raise ValueError(
                "Capture a new image on this calibration page, then mark the same feature."
            )
        value = session["calibration"][kind]
        self._context_check(value, stage, microscope)
        if microscope.get("busy"):
            raise ValueError(
                "Wait for the microscope operation to finish before recording a point."
            )
        validate_targets(stage, [observation["position_rotations"]])
        if (
            not same_pose(stage, observation["position_rotations"])
            or objective(microscope) != observation["objective"]
        ):
            raise ValueError(
                "The stage or objective changed after capture. "
                "Capture again before marking the feature."
            )
        return value, observation

    def _record_point(self, session, data, stage, microscope):
        require_editable_xy(session["calibration"]["xy"]["draft"])
        if "pair_id" in data or "slot" in data:
            raise ValueError(
                "Paired captures cannot be added to a 4-point profile. "
                "Capture again and mark the same chip feature in every image."
            )
        value, observation = self._observation(session, "xy", data, stage, microscope)
        lens = observation["objective"]
        if lens != value["draft"]["objective"]:
            raise ValueError(
                "The captured objective differs from the XY profile. "
                "Choose the matching objective profile and capture again."
            )
        records = value["draft"]["lenses"].get(lens, {}).get("points", [])
        pixel = point(data.get("pixel"), observation)
        record = {
            key: copy.deepcopy(observation[key])
            for key in ("captured_at", "position_rotations", "width", "height")
        }
        record.update(
            id=observation["id"],
            observation_id=observation["id"],
            pixel=pixel,
        )
        value["draft"] = set_points(value["draft"], lens, [*records, record])

    def _edit_point(self, session, action, data):
        value = session["calibration"]["xy"]
        require_editable_xy(value["draft"])
        lens = data.get("objective")
        if lens != value["draft"]["objective"]:
            raise ValueError("Choose the objective assigned to this XY profile.")
        records = copy.deepcopy(value["draft"]["lenses"].get(lens, {}).get("points", []))
        record = next((row for row in records if row["id"] == data.get("id")), None)
        if record is None:
            raise ValueError("Choose a saved calibration point.")
        if action == "calibration/point-delete":
            records.remove(record)
        else:
            record["pixel"] = point(data.get("pixel"), record)
        value["draft"] = set_points(value["draft"], lens, records)

    def _record_center(self, session, data, stage, microscope):
        value, observation = self._observation(session, "offset", data, stage, microscope)
        position, lens = centered(observation, data.get("pixel")), observation["objective"]
        if lens == "5x":
            if value["center"] and value["center"]["id"] == observation["id"]:
                raise ValueError("Capture a new 5x reference for each offset trial.")
            value["center"] = {"id": observation["id"], "position": position, "used": set()}
        else:
            base = value["center"]
            if base is None or lens in base["used"]:
                raise ValueError(
                    "Record a new centered 5x observation for this offset trial first."
                )
            pairs = value["draft"]["lenses"].get(lens, {}).get("pairs", [])
            value["draft"] = set_offset_pairs(
                value["draft"],
                lens,
                [*pairs, {"base_5x_rotations": base["position"], "lens_rotations": position}],
            )
            base["used"].add(lens)

    def mutate(self, page, action, data):
        if action == "stop":
            return self.stop()
        if action in BACKGROUND:
            return self.start(page, action, data)
        if not isinstance(data, dict):
            raise ValueError("Provide a JSON object.")
        token = self._token(page)
        live = action in {"calibration/point", "offset/center"}
        owned = self.adapter.owns(page) if live else True
        stage, microscope = (
            (self.adapter.stage(), self.adapter.microscope())
            if live or action == "coordinates/preview"
            else (None, None)
        )
        with self.lock:
            self._assert_token(page, token)
            session = copy.deepcopy(self._session(page))
            self._available(owned)
            if action.startswith("profile/"):
                self._profile_action(session, action, data)
            elif action == "coordinates/preview":
                self._coordinate_preview(session, data, stage, microscope)
            elif action == "calibration/point":
                self._record_point(session, data, stage, microscope)
            elif action in {"calibration/point-edit", "calibration/point-delete"}:
                self._edit_point(session, action, data)
            elif action == "calibration/fit":
                value = session["calibration"]["xy"]
                require_editable_xy(value["draft"])
                value["draft"] = calculate_profile(value["draft"], data.get("objective"))
            elif action == "offset/center":
                self._record_center(session, data, stage, microscope)
            elif action == "offset/pair-delete":
                value = session["calibration"]["offset"]
                lens, index = data.get("objective"), data.get("index")
                pairs = copy.deepcopy(value["draft"]["lenses"].get(lens, {}).get("pairs", []))
                if type(index) is not int or not 0 <= index < len(pairs):
                    raise ValueError("Choose a recorded lens-offset pair.")
                pairs.pop(index)
                value["draft"] = set_offset_pairs(value["draft"], lens, pairs)
                value["center"] = None
            else:
                raise ValueError("Unknown Sample Search action.")
            session["operation"] = {
                "status": "completed",
                "message": {
                    "coordinates/preview": "Coordinate adjustment calculated. No equipment moved.",
                    "profile/new": "New calibration draft. Record points, then save the profile.",
                    "profile/save": "Calibration profile saved.",
                    "profile/load": "Profile loaded for editing. Save changes when finished.",
                    "profile/select": "Acquisition profile selection updated.",
                    "profile/delete": "Calibration profile deleted.",
                    "profile/upload": "Calibration profile uploaded and saved as a new copy.",
                    "profile/import-legacy": "Previous calibration imported as a new copy.",
                }.get(action, "Calibration updated. Save changes to keep this draft."),
            }
            if action == "calibration/fit":
                fit = session["calibration"]["xy"]["draft"]["lenses"][data["objective"]]["fit"]
                session["operation"] = {
                    "status": "completed" if fit["ready"] else "failed",
                    "message": fit["message"],
                    "error_code": fit["error_code"],
                    "error_type": fit["error_type"],
                    "mitigation": fit["mitigation"],
                    "severity": fit.get("severity", "success" if fit["ready"] else "error"),
                }
            with self.fence:
                self._assert_token(page, token)
                self.pages[page] = session
        return self.state(page)

    def start(self, page, action, data):
        if action not in BACKGROUND or not isinstance(data, dict):
            raise ValueError("Choose a supported acquisition operation.")
        kind = kind_of(data) if action == "capture" and "kind" in data else None
        token = self._token(page)
        owned = self.adapter.owns(page)
        stage, microscope = self.adapter.stage(), self.adapter.microscope()
        with self.lock:
            self._assert_token(page, token)
            session = self._session(page)
            self._available(owned)
            if kind == "xy":
                require_editable_xy(session["calibration"]["xy"]["draft"])
            if action != "capture":
                stationary(stage)
            else:
                stage_binding(stage)
                if (
                    not all(fresh(stage, axis) for axis in motors(stage).values())
                    or len(motors(stage)) != 3
                ):
                    raise ValueError("Wait for fresh, healthy stage readings before capture.")
            identity = microscope_identity(microscope)
            if microscope.get("busy"):
                raise ValueError("Wait for the microscope operation to finish.")
            if (
                kind == "xy"
                and objective(microscope) != session["calibration"]["xy"]["draft"]["objective"]
            ):
                raise ValueError(
                    "The microscope objective differs from the XY profile. "
                    "Select the matching lens or change the editing objective before capture."
                )
            if kind:
                self._context_check(session["calibration"][kind], stage, microscope)
                if all(idle(axis) for axis in motors(stage).values()):
                    validate_targets(stage, [coordinates(stage)])
            if action == "objective" and data.get("objective") not in LENSES:
                raise ValueError("Choose 5x, 20x, or 50x.")
            job = {
                "page": page,
                "settling": action == "capture",
                "selection": selections(self.stores),
                "focus_evidence": copy.deepcopy(session["focus_evidence"]),
                "kind": kind,
                "cancel": threading.Event(),
                "deadline": time.monotonic() + OPERATION_TIMEOUT,
                "stage": stage_binding(stage),
                "microscope": identity,
                "insert": coordinates(stage)["insert"],
                "objective": objective(microscope),
                "position": coordinates(stage),
                "token": token,
            }
            worker = threading.Thread(
                target=self._run, args=(job, action, copy.deepcopy(data)), daemon=True
            )
            job["thread"] = worker
            with self.fence:
                self._assert_token(page, token)
                self.active = job
                session["coordinate_preview"] = None
                session["operation"] = {"status": "running", "message": action}
                worker.start()
        return self.state(page)

    def _check(self, job, *, changing_objective=False):
        self._assert_token(job["page"], job["token"])
        if job["cancel"].is_set() or self.closed:
            raise ValueError("Sample Search was cancelled. No further steps will run.")
        if time.monotonic() >= job["deadline"]:
            raise ValueError("The Sample Search operation timed out.")
        if not self.adapter.owns(job["page"]):
            raise ValueError("Stage or microscope control was lost.")
        stage, microscope = self.adapter.stage(), self.adapter.microscope()
        if (
            stage_binding(stage) != job["stage"]
            or microscope_identity(microscope) != job["microscope"]
        ):
            raise ValueError("A device identity, stage reference, or Stop revision changed.")
        axes = motors(stage)
        if not all(fresh(stage, axes.get(name, {})) for name in ("top", "bottom", "insert")):
            raise ValueError("Stage measurements became unavailable or faulted.")
        if not reached(axes["insert"], job["insert"]):
            raise ValueError("Insert moved during acquisition.")
        if not job.get("settling") and not all(
            reached(axes[name], job["position"][axis])
            for name, axis in (("top", "x"), ("bottom", "y"))
        ):
            raise ValueError("The stage moved during the microscope operation.")
        if not changing_objective and objective(microscope) != job["objective"]:
            raise ValueError("The microscope objective changed during acquisition.")
        self._assert_token(job["page"], job["token"])
        return stage, microscope

    def _remember(self, session, observation, job):
        identifier = observation.get("id")
        if not isinstance(identifier, str) or not identifier or identifier in session["captures"]:
            raise ValueError("The camera returned a missing or repeated observation identity.")
        observation = copy.deepcopy(observation)
        observation["capture_kind"] = job["kind"]
        if (
            job["kind"] == "xy"
            and observation.get("objective") != session["calibration"]["xy"]["draft"]["objective"]
        ):
            raise ValueError(
                "The captured objective differs from the XY profile. "
                "Capture again with the matching objective."
            )
        if job["kind"]:
            value = session["calibration"][job["kind"]]
            bindings = bindings_for(observation)
            if value["draft"]["bindings"] is None:
                value["draft"]["bindings"] = bindings
            elif not calibration_compatibility(value["draft"], bindings, allow_stage_reuse=False)[
                "compatible"
            ]:
                raise ValueError(
                    "This calibration belongs to a different setup. "
                    "Create a new profile before recording points."
                )
            if value["context"] is None:
                value["context"] = {
                    "stage": job["stage"][:2],
                    "microscope": job["microscope"][:-1],
                    "insert": observation["position_rotations"]["insert"],
                }
        session["observation"] = observation
        session["lens_evidence"][observation["objective"]] = evidence(observation)
        session["camera_evidence"] = evidence(observation)
        session["coordinate_preview"] = None
        session["captures"][identifier] = copy.deepcopy(observation)
        while len(session["captures"]) > MAX_CAPTURES:
            del session["captures"][next(iter(session["captures"]))]

    def _run(self, job, action, data):
        session = self.pages[job["page"]]
        try:

            def check():
                return self._check(job, changing_objective=action == "objective")

            check()
            observation = None
            if action == "capture":

                def progress(value):
                    with self.lock:
                        self._assert_token(job["page"], job["token"])
                        if value.get("phase") == "capturing":
                            job["position"] = dict(value["position_rotations"])
                            job["settling"] = False
                            if job["kind"]:
                                stage, _ = self._check(job)
                                validate_targets(stage, [coordinates(stage)])
                        session["operation"]["progress"] = copy.deepcopy(value)

                context = {key: copy.deepcopy(job[key]) for key in ("selection", "focus_evidence")}
                before_capture = self.adapter.microscope()
                if "context" in inspect.signature(self.adapter.capture).parameters:
                    observation = self.adapter.capture(
                        job["page"], check, progress=progress, context=context
                    )
                else:
                    job["settling"] = False
                    observation = self.adapter.capture(job["page"], check)
                    finish_record(observation, context, before_capture, self.adapter.microscope())
                job["position"] = dict(observation["position_rotations"])
                job["settling"] = False
            else:
                params = (
                    {"id": LENS_IDS[data["objective"]]}
                    if action == "objective"
                    else {"mode": "local", "current_height": True}
                )
                if action == "autofocus" and "focus_roi" in data:
                    params["focus_roi"] = data["focus_roi"]
                _, state = self.adapter.command(
                    job["page"],
                    "select_objective" if action == "objective" else "autofocus",
                    params,
                    check,
                )
                if action == "objective" and objective(state) != data["objective"]:
                    raise ValueError("The requested objective was not verified.")
                if action == "autofocus" and not (state.get("autofocus_run") or {}).get("verified"):
                    raise ValueError("Autofocus completed without verified focus evidence.")
            check()
            with self.lock, self.fence:
                self._assert_token(job["page"], job["token"])
                if action == "autofocus":
                    session["focus_evidence"] = focus_evidence(self.adapter.stage(), state)
                elif action == "objective":
                    session["focus_evidence"] = None
                if observation:
                    self._remember(session, observation, job)
                session["operation"] = {
                    "status": "completed",
                    "message": "Image captured. Mark the same feature."
                    if observation and job["kind"]
                    else "Operation completed.",
                }
        except Exception as error:
            try:
                results = self.adapter.stop_owned(job["page"])
            except Exception as stop_error:
                results = [{"error": str(stop_error)}]
            with self.lock:
                session["focus_evidence"] = None
                for value in session["calibration"].values():
                    value["center"] = None
                session["operation"] = {
                    "status": "cancelled" if job["cancel"].is_set() else "failed",
                    "message": str(error),
                    "stop_results": results,
                }
        finally:
            with self.lock:
                if self.active is job:
                    self.active = None

    def cancel(self, page=None):
        scan = getattr(self, "scan", None)
        if scan is not None:
            scan.cancel(page)
        matching = getattr(self, "matching", None)
        if matching is not None:
            matching.cancel(page)
        with self.fence:
            if page is None:
                self.generation += 1
            else:
                self.page_generations[page] = self.page_generations.get(page, 0) + 1
            if self.active and (page is None or self.active["page"] == page):
                self.active["cancel"].set()

    def stop(self):
        self.cancel()
        results = self.adapter.stop()
        self.stop_results = results
        return {"status": "cancelled", "stop_results": results}

    def close(self):
        self.closed = True
        self.cancel()
        scan = getattr(self, "scan", None)
        if scan is not None:
            scan.close()
        matching = getattr(self, "matching", None)
        if matching is not None:
            matching.close()
