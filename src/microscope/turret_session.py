"""Manual turret teaching under the microscope service's existing lease."""

import copy
import threading
import uuid
from dataclasses import dataclass, field

from labkit.errors import ServiceError

from .encoder_profile import new_profile, ready, record
from .side_capture import SideCaptureCancelled
from .turret_calibration import TurretProfileStore, validate_profile


@dataclass
class _Session:
    client: str
    cancel: object
    focus_position: int
    reference: tuple
    focus_zeroed: bool


@dataclass
class _Operation:
    action: str
    client: str
    cancel: object
    ident: str = field(default_factory=lambda: uuid.uuid4().hex)
    done: threading.Event = field(default_factory=threading.Event)


class TurretCalibrationMixin:
    def _init_turret_calibration(self, store):
        self._turret_store = store or TurretProfileStore()
        self._turret_session = None
        self._turret_draft = None
        self._turret_draft_context = None
        self._visual_focus = {
            "phase": "unverified",
            "objective_id": None,
            "y_px": None,
            "target_y_px": None,
            "error_px": None,
            "profile_id": None,
        }
        self._visual_origin, self._visual_limits = 0, None

    def _cancel_turret_session_locked(self):
        session = self._turret_session
        if session is not None:
            session.cancel.set()
            self._turret_session = None
            self._objective_id = self._objective_offset = None

    def _turret_compatible(self, profile):
        return bool(ready(profile) and profile.get("simulated") is self.demo)

    def turret_calibration_state(self):
        self.lease.poll()
        with self._lock:
            draft = copy.deepcopy(self._turret_draft)
            session = self._turret_session
            selection_error = None
            try:
                selection = self._turret_store.selection_status()
            except ValueError as error:
                selection = {"profile_id": None, "ever_selected": True}
                selection_error = str(error)
            return {
                "session": {
                    "active": session is not None,
                    "client": session.client if session else None,
                    "focus_position": session.focus_position if session else None,
                    "focus_zeroed": session.focus_zeroed if session else False,
                },
                "draft": draft,
                "profiles": [
                    dict(
                        item,
                        id=item["profile_id"],
                        ready=item["ready"] and item.get("simulated") is self.demo,
                    )
                    for item in self._turret_store.list()
                ],
                "selected_profile": selection["profile_id"],
                "selection_error": selection_error,
                "encoder": self._encoder_summary(),
                "alignment": "encoder_rotations",
                "compatible_for_switch": self._turret_compatible(draft),
            }

    def turret_calibration_profile(self, ident):
        try:
            with self._lock:
                return self._turret_store.export(ident)
        except FileNotFoundError as error:
            raise ServiceError(404, "Turret profile does not exist") from error

    @staticmethod
    def _turret_arguments(action, args):
        allowed = {
            "begin": {"name", "new"},
            "record": {"objective_id"},
            "zero": set(),
            "finish": set(),
            "cancel": set(),
            "save": {"name"},
            "load": {"id"},
            "select": {"id"},
            "delete": {"id"},
            "upload": {"profile"},
        }
        if not isinstance(args, dict) or action not in allowed or set(args) - allowed[action]:
            raise ValueError("Unknown turret calibration action or parameters")
        if (
            action in {"record", "load", "select", "delete", "upload"}
            and set(args) != allowed[action]
        ):
            raise ValueError("Missing turret calibration parameters")
        if action == "record" and (
            type(args["objective_id"]) is not int or args["objective_id"] not in (0, 1, 2, 3)
        ):
            raise ValueError("Objective ID must be 0, 1, 2 or 3")
        if "name" in args and (
            not isinstance(args["name"], str) or not args["name"].strip() or len(args["name"]) > 120
        ):
            raise ValueError("Profile name must contain 1..120 characters")
        if "new" in args and type(args["new"]) is not bool:
            raise ValueError("new must be a boolean")
        if action == "upload" and not isinstance(args["profile"], str):
            raise ValueError("profile must be a JSON string")

    def _reserve_turret_operation(self, action, args, client):
        from .service import _AuthorityCancel

        with self._lease.control(client):
            deadline = self._lease_deadline()
            with self._lock:
                if not self._started or self._closed:
                    raise ServiceError(503, "Microscope is not connected")
                if self._fault:
                    raise ServiceError(409, "Microscope is locked; only stop is allowed")
                if self._monitor_issue:
                    raise ServiceError(503, self._monitor_issue["message"])
                session = self._turret_session
                if session and session.client != client:
                    raise ServiceError(409, "Another client owns turret calibration")
                if self._job is not None or self._stopping or self._recording is not None:
                    raise ServiceError(409, "Microscope is busy")
                session_actions = {"record", "finish", "cancel"}
                if action in session_actions and session is None:
                    raise ServiceError(409, "Begin turret calibration first")
                if session and action not in session_actions | {"zero"}:
                    raise ServiceError(409, "Finish turret calibration first")
                token = session.cancel if session else _AuthorityCancel(self._clock, deadline)
                operation = _Operation("turret_" + action, client, token)
                self._job = operation
                self._seq += 1
                return operation

    def turret_calibration_action(self, action, args, client):
        self._turret_arguments(action, args)
        if action == "cancel":
            with self._lease.control(client):
                with self._lock:
                    session = self._turret_session
                    if session is None or session.client != client:
                        raise ServiceError(409, "No turret calibration belongs to this client")
                    self._cancel_turret_session_locked()
                    self._seq += 1
            return self.turret_calibration_state()
        operation = self._reserve_turret_operation(action, args, client)
        try:
            if action == "begin":
                self._begin_turret(operation, args)
            elif action == "record":
                self._record_turret(operation, args["objective_id"])
            elif action == "zero":
                self._zero_turret(operation)
            else:
                with self._lease.control(client):
                    with self._lock:
                        self._check_job_locked(operation)
                        if action in {"finish", "cancel"}:
                            self._turret_session = None
                        elif action == "save":
                            if self._turret_draft is None:
                                raise ValueError("Record a turret profile first")
                            profile = copy.deepcopy(self._turret_draft)
                            profile["name"] = args.get("name", profile["name"])
                            self._turret_draft = self._turret_store.save(profile)
                        elif action == "select":
                            selected = self._turret_store.load(args["id"])
                            if not self._turret_compatible(selected):
                                raise ValueError("Select a complete encoder turret profile")
                            self._turret_draft = self._turret_store.select(args["id"])
                            self._objective_id = self._objective_offset = None
                            self._turret_draft_context = None
                            self._visual_nudge_reference = None
                            self._focus_verified = None
                        elif action == "load":
                            self._turret_draft = validate_profile(
                                self._turret_store.load(args["id"])
                            )
                            self._turret_draft_context = None
                        elif action == "delete":
                            self._turret_store.delete(args["id"])
                            if (
                                self._turret_draft is not None
                                and self._turret_draft["profile_id"] == args["id"]
                            ):
                                self._turret_draft = None
                                self._turret_draft_context = None
                        elif action == "upload":
                            self._turret_draft = self._turret_store.upload(
                                args["profile"].encode("utf-8")
                            )
                            self._turret_draft_context = None
            return self.turret_calibration_state()
        except SideCaptureCancelled as error:
            raise ServiceError(409, str(error)) from error
        except FileNotFoundError as error:
            raise ServiceError(404, "Turret profile does not exist") from error
        except RuntimeError as error:
            self._sync_motor_fault()
            raise ServiceError(503, str(error)) from error
        finally:
            with self._lock:
                if operation is self._job:
                    self._job = None
                    self._seq += 1
                operation.done.set()

    def _turret_focus(self, status):
        known = bool(
            self._reference == (status.session, status.reference_epoch)
            and status.zeroed
            and status.limited
            and status.microstep == 4
            and status.focus.enabled
            and (status.minimum, status.maximum) == self.config.focus_limits
            and status.minimum <= status.focus.position <= status.maximum
        )
        return status.focus.position if known else None

    def _begin_turret(self, operation, args):
        status = self._fresh_status(operation)
        if status.objective.moving or status.focus.moving or status.homing:
            raise ServiceError(409, "Stop both axes before turret calibration")
        with self._lock:
            context = self._encoder_context(status)
            resume = self._turret_draft is not None and not args.get("new") and "name" not in args
            if resume:
                draft = copy.deepcopy(self._turret_draft)
                if draft.get("schema_version") != 7:
                    raise ServiceError(
                        409,
                        "Create a new encoder profile; image profiles cannot control the turret",
                    )
                draft = validate_profile(draft)
            else:
                draft = new_profile(args.get("name", "Turret calibration"), simulated=self.demo)
            self._objective_id = self._objective_offset = None
        errors = []
        for disable in (self._motor.objective_disable, self._motor.focus_disable):
            try:
                disable(cancel_event=operation.cancel)
            except Exception as error:
                errors.append(error)
        self._reference = None
        self._visual_nudge_reference = None
        self._focus_verified = None
        self._check_job(operation)
        status = self._fresh_status(operation)
        if (
            status.objective.enabled
            or status.focus.enabled
            or status.objective.moving
            or status.focus.moving
            or status.homing
        ):
            raise ServiceError(409, "The turret must be disabled and both axes stationary")
        if errors:
            raise ServiceError(
                503, "Motor release acknowledgement failed; start calibration again"
            ) from errors[0]
        with self._lease.control(operation.client):
            with self._lock:
                self._check_job_locked(operation)
                self._turret_session = _Session(
                    operation.client,
                    operation.cancel,
                    status.focus.position,
                    (status.session, status.reference_epoch),
                    False,
                )
                self._turret_draft = draft
                self._turret_draft_context = context
                self._objective_id = self._objective_offset = None

    def _check_turret_focus(self, operation):
        status = self._fresh_status(operation)
        with self._lock:
            session = self._turret_session
            if session is None or session.client != operation.client:
                raise SideCaptureCancelled("Turret calibration was stopped")
            if (
                status.objective.enabled
                or status.focus.enabled
                or status.objective.moving
                or status.focus.moving
                or status.homing
            ):
                raise ServiceError(409, "Keep both motors released and stationary while recording")
        return status

    def _zero_turret(self, operation):
        status = self._fresh_status(operation)
        if status.objective.moving or status.focus.moving or status.homing:
            raise ServiceError(409, "Stop both axes before setting the 5x reference")
        errors = []
        for disable in (self._motor.objective_disable, self._motor.focus_disable):
            try:
                disable(cancel_event=operation.cancel)
            except Exception as error:
                errors.append(error)
        before = self._fresh_status(operation)
        if before.objective.enabled or before.focus.enabled:
            raise ServiceError(409, "Release both motors before setting the 5x reference")
        if errors:
            raise ServiceError(
                503, "Motor release acknowledgement failed; set 5x zero again"
            ) from errors[0]
        self._motor.objective_zero(cancel_event=operation.cancel)
        status = self._fresh_status(operation)
        encoder = self._require_encoder(status)
        old = before.objective_reference
        if (
            old is None
            or encoder.boot != old.boot
            or encoder.revision != (old.revision + 1) % 2**32
            or encoder.counts != 0
            or status.objective.moving
            or status.focus.moving
        ):
            raise RuntimeError("Firmware did not confirm the new 5x encoder reference")
        with self._lease.control(operation.client):
            with self._lock:
                self._check_job_locked(operation)
                self._objective_id = self._objective_offset = None
                self._encoder_nudge = None
                self._focus_verified = None
                if self._turret_session is not None:
                    draft = copy.deepcopy(self._turret_draft)
                    draft["positions"]["0"] = record(encoder)
                    self._turret_draft = validate_profile(draft)
                    self._turret_draft_context = (status.session, encoder.boot, encoder.revision)

    def _record_turret(self, operation, objective_id):
        if objective_id == 0:
            raise ValueError("Use Set 5x zero to record the 5x reference")
        status = self._check_turret_focus(operation)
        encoder = self._require_encoder(status)
        with self._lease.control(operation.client):
            with self._lock:
                self._check_job_locked(operation)
                draft = copy.deepcopy(self._turret_draft)
                if "0" not in draft["positions"]:
                    raise ValueError("Set the manual 5x zero before recording other lenses")
                context = (status.session, encoder.boot, encoder.revision)
                if self._turret_draft_context != context:
                    raise ValueError("Encoder reference changed; set the manual 5x zero")
                draft["positions"][str(objective_id)] = record(encoder)
                self._turret_draft = validate_profile(draft)
                self._objective_id = self._objective_offset = None

    def _turret_profile_for_switch(self):
        return self._require_visual_profile()
