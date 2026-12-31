"""Settled raw observations through the existing Console device leases."""

import copy
import inspect
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from orchestrator.transfer_motion import AXES, coordinates, fresh, idle, motors

from .stage_checks import reached

LENS_IDS = {"5x": 0, "20x": 2, "50x": 3}


class KnownCommandFailure(ValueError):
    """A failed native command with the exact accepted receipt, not an unknown result."""

    def __init__(self, action, command_id, message):
        super().__init__(message)
        self.action, self.command_id = action, command_id


class StageMoveFailure(ValueError):
    """The owned stage operation failed; retain its cause through stop cleanup."""

    def __init__(self, operation):
        super().__init__(operation.get("message") or "The stage move failed.")
        self.operation = copy.deepcopy(operation)
        code = operation.get("error_code")
        self.code = (
            code
            if code in {"stage_retry_exhausted", "stage_feedback_timeout"}
            else "stage_move_failed"
        )


def camera_geometry(result):
    before, after = result.get("camera_settings_before"), result.get("camera_settings_after")
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("The raw snapshot has no before/after camera configuration evidence.")
    if any(key not in settings for settings in (before, after) for key in ("crop", "binning")):
        raise ValueError("The raw snapshot has no explicit crop/binning configuration.")
    geometry = {key: copy.deepcopy(before[key]) for key in ("crop", "binning")}
    if any(after[key] != value for key, value in geometry.items()):
        raise ValueError("Raw image geometry changed during acquisition.")
    return geometry


def stage_binding(stage):
    instance, revision = stage.get("instance"), stage.get("reference_revision")
    if not isinstance(instance, str) or not instance or type(revision) is not int:
        raise ValueError("The stage has no process identity or reference revision.")
    if type(stage.get("stop_epoch")) is not int:
        raise ValueError("The stage has no Stop revision.")
    return instance, revision, stage["stop_epoch"]


def stationary(stage):
    axes = motors(stage)
    if set(axes) != set(AXES) or not all(fresh(stage, a) and idle(a) for a in axes.values()):
        raise ValueError("Wait for fresh, healthy, stationary stage readings on all axes.")
    stage_binding(stage)
    return coordinates(stage)


def unchanged(before, after, *, check_xy=True):
    stationary(after)
    if stage_binding(before) != stage_binding(after):
        raise ValueError("The stage reference or Stop revision changed. Capture again.")
    old = coordinates(before)
    if not all(
        reached(axis, old[AXES[name]])
        for name, axis in motors(after).items()
        if check_xy or name == "insert"
    ):
        raise ValueError("The stage moved during acquisition. Capture again.")


class LiveAcquisition:
    def __init__(self, service, *, clock=None, sleep=None, microscope_reader=None):
        self.service = service
        self.clock = clock
        self.sleep = sleep
        self.microscope_reader = microscope_reader

    def owns(self, page):
        return all(self.service.console._owned(device, page) for device in ("stage", "microscope"))

    def stage(self, *, timeout=None):
        options = {"timeout": timeout} if timeout is not None else {}
        return self.service.console.read("stage", "api/state", **options)

    def clear_stage_fault(self, page, motor):
        # Tracking can fail between the search's last observation and serial dispatch.
        # A scan must never reset the coordinate system under its saved grid.
        return self.service.console.command(
            "stage", page, "clear_fault", {"motor": motor, "preserve_reference": True}
        )

    def microscope(self, *, timeout=None):
        if self.microscope_reader is not None:
            options = (
                {"timeout": timeout}
                if timeout is not None
                and "timeout" in inspect.signature(self.microscope_reader).parameters
                else {}
            )
            return self.microscope_reader(**options)
        options = {"timeout": timeout} if timeout is not None else {}
        return self.service.console.read("microscope", "api/state", **options)

    def stop(self):
        def stop_one(device):
            try:
                return self.service.console.stop(device)
            except Exception:
                return {"device": device, "outcome": "unknown"}

        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(stop_one, ("stage", "microscope")))

    def stop_owned(self, page):
        def stop_one(device):
            try:
                item = self.service.console._owned(device, page)
                if item is not None and item.adapter.owned(item.adapter.state()):
                    return self.service.console.stop(device)
                return {"device": device, "outcome": "not-owned"}
            except Exception:
                # An uncertain lease must not authorize Stop on another holder.
                return {"device": device, "outcome": "unknown"}

        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(stop_one, ("stage", "microscope")))

    def command(self, page, action, params, check):
        read_microscope = getattr(check, "microscope_reader", self.microscope)
        check()
        before = read_microscope()
        if before.get("busy"):
            raise ValueError("Wait for the microscope operation to finish.")
        instance, epoch = before.get("instance"), before.get("stop_epoch")
        if not isinstance(instance, str) or not instance or type(epoch) is not int or epoch < 0:
            raise ValueError("The microscope has no process identity or Stop revision.")
        params = dict(params)
        if "expected_instance" in params and params["expected_instance"] != instance:
            raise ValueError("The microscope process changed before command admission.")
        params.update(expected_instance=instance, expected_stop_epoch=epoch)
        check()
        accepted = self.service.console.command("microscope", page, action, params)
        if accepted.get("outcome") != "accepted":
            raise ValueError(accepted.get("error") or "Microscope command outcome is unknown.")
        ident, instance, client = (accepted.get(k) for k in ("command_id", "instance", "client"))
        if not all(isinstance(x, str) and x for x in (ident, instance, client)):
            raise ValueError("The microscope returned no verifiable command receipt.")
        while True:
            check()
            state = read_microscope()
            if state.get("instance") != instance:
                raise ValueError("The microscope restarted during this operation.")
            last = state.get("last_command") or {}
            if last.get("id") == ident:
                if last.get("client") != client or last.get("action") != action:
                    raise ValueError("The microscope command identity changed.")
                if last.get("result") == "failed":
                    raise KnownCommandFailure(
                        action, ident, last.get("message") or "The microscope command failed."
                    )
                if last.get("result") != "ok":
                    raise ValueError(last.get("message") or "The microscope command failed.")
                return state.get("last_result") or {}, state
            time.sleep(0.05)

    def move(self, page, target, check):
        from orchestrator.web.sample_transfer import get_sample_transfer

        transfer = get_sample_transfer(self.service)
        if "stop_epoch" not in inspect.signature(transfer.start_coordinates).parameters:
            raise ValueError("Update Sample Transfer to support caller-supplied Stop revisions.")
        retry_limit = getattr(check, "position_retries", 0)
        options = {}
        guard_failure = []

        def operation_guard():
            try:
                return check.stage_operation_guard()
            except Exception as error:
                guard_failure.append(error)
                raise

        def retry_guard():
            try:
                return check.stage_retry_guard(target)
            except Exception as error:
                guard_failure.append(error)
                raise

        def feedback_guard(stage):
            try:
                return check.stage_feedback_guard(stage)
            except Exception as error:
                guard_failure.append(error)
                raise

        def fault_recovery(stage, *, receipt, operation):
            try:
                return check.stage_fault_recovery(stage, receipt=receipt, operation=operation)
            except Exception as error:
                guard_failure.append(error)
                raise

        def failed(operation):
            if operation.get("status") == "failed":
                if guard_failure:
                    raise guard_failure[0]
                raise StageMoveFailure(operation)

        if retry_limit:
            parameters = inspect.signature(transfer.start_coordinates).parameters
            if not {
                "position_retries",
                "retry_guard",
                "feedback_guard",
                "native_completion",
            }.issubset(parameters):
                raise ValueError("Update Sample Transfer to support bounded position retries.")
            # Trust a successful native result for X/Y arrival. Only a native position miss
            # or a cooldown refusal can use the retry budget, never a settled-reading check.
            options = {
                "position_retries": retry_limit,
                "retry_guard": retry_guard,
                "feedback_guard": feedback_guard,
                "native_completion": True,
            }
            if callable(getattr(check, "stage_fault_recovery", None)):
                if "fault_recovery" not in parameters:
                    raise ValueError("Update Sample Transfer to support stage fault recovery.")
                options["fault_recovery"] = fault_recovery
        if callable(getattr(check, "stage_operation_guard", None)):
            if not {"operation_guard", "native_completion"}.issubset(
                inspect.signature(transfer.start_coordinates).parameters
            ):
                raise ValueError("Update Sample Transfer to support the calibration context guard.")
            options["operation_guard"] = operation_guard
            options["native_completion"] = True
        check()
        before = getattr(check, "stage_reader", self.stage)()
        if callable(getattr(check, "stage_fault_recovery", None)) and (
            before.get("fault")
            or any(axis.get("fault") not in (None, "none") for axis in before.get("motors", []))
        ):
            before = fault_recovery(before, receipt=None, operation=None)
            check()
        stationary(before)
        if getattr(check, "microscope_reader", self.microscope)().get("busy"):
            raise ValueError("Wait for the microscope to stop before moving the stage.")
        check()
        result = transfer.start_coordinates(
            page, target, stop_epoch=before["stop_epoch"], **options
        )
        ident = result["id"]
        while True:
            state = transfer.operation_state(page)
            if state.get("id") != ident:
                raise ValueError("Another stage operation replaced this calibration move.")
            progress = getattr(check, "stage_move_progress", None)
            if progress is not None:
                progress(state)
            # Failure cleanup can invalidate the search token. Preserve the
            # already-recorded operation failure before checking that token.
            # This path only reports failure; it cannot authorize another move.
            failed(state)
            try:
                check()
            except Exception:
                # Cleanup can cancel between the status read and the guard.
                # Re-read only this operation to retain its completed failure.
                latest = transfer.operation_state(page)
                if latest.get("id") == ident:
                    if progress is not None:
                        progress(latest)
                    failed(latest)
                raise
            if not state.get("settling"):
                if state.get("status") != "completed":
                    raise ValueError(state.get("message") or "The stage move failed.")
                return
            time.sleep(0.05)

    def capture(self, page, check, *, progress=None, context=None):
        from .records import finish_record
        from .settlement import settle_stage

        scan_id = (context or {}).get("scan_id")
        if scan_id is not None and (
            not isinstance(scan_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", scan_id)
            or (context or {}).get("assumed_objective") not in ("5x", "20x", "50x")
        ):
            raise ValueError("The search capture context is invalid.")
        read_stage = (context or {}).get("stage_reader", self.stage)
        read_microscope = getattr(check, "microscope_reader", self.microscope)
        check()
        settled = (context or {}).get("settled")
        if settled is not None:
            try:
                unchanged(settled[0], read_stage())
            except ValueError:
                settled = None  # The stage no longer stands there. Wait for a new window.
        before, settlement = settled or settle_stage(
            read_stage, check, progress=progress, clock=self.clock, sleep=self.sleep
        )
        position = stationary(before)
        if progress is not None:
            progress(
                {
                    "phase": "capturing",
                    "message": "Stage settled. Capturing a fresh raw frame.",
                    "position_rotations": copy.deepcopy(position),
                    "settlement": copy.deepcopy(settlement),
                }
            )
        check()
        # Frames are received after settlement, not hardware exposure timestamps.
        unchanged(before, read_stage(), check_xy=scan_id is None)
        from .microscope_reference import encoder_reference

        microscope = read_microscope()
        reference = encoder_reference(microscope)
        reported_id = microscope.get("objective_id")
        reported_objective = next(
            (k for k, v in LENS_IDS.items() if v == microscope.get("objective_id")), None
        )
        objective = context["assumed_objective"] if scan_id else reported_objective
        if objective is None:
            raise ValueError("Select the 5x, 20x, or 50x objective before capturing.")
        instance, session = microscope.get("instance"), microscope.get("camera_session")
        if not all(isinstance(v, str) and v for v in (instance, session)):
            raise ValueError("The microscope has no process or camera session identity.")
        initial_profile = microscope.get("turret_profile") or {}
        if not initial_profile.get("ready") or not all(
            isinstance(initial_profile.get(k), str) and initial_profile[k] for k in ("id", "digest")
        ):
            raise ValueError("Select a complete turret calibration profile first.")
        folder = f"sample-search/scans/{scan_id}/captures" if scan_id else "sample-search"
        relative = f"{folder}/{uuid4().hex}.png"
        result, completed = self.command(
            page,
            "snapshot",
            {
                "raw": True,
                "path": relative,
                "expected_instance": instance,
                "expected_camera_session": session,
            },
            check,
        )
        check()
        after = read_stage()
        unchanged(before, after, check_xy=scan_id is None)
        if result.get("image_space") != "raw" or result.get("objective_id") != reported_id:
            raise ValueError("The snapshot objective or raw coordinate space changed.")
        if any(
            state.get("instance") != instance or state.get("camera_session") != session
            for state in (result, completed)
        ):
            raise ValueError("The microscope process or camera session changed during acquisition.")
        if encoder_reference(completed) != reference:
            raise ValueError("The microscope encoder reference changed during acquisition.")
        if (
            completed.get("objective_id") != reported_id
            or result.get("objective_id_after") != reported_id
        ):
            raise ValueError("The objective changed during acquisition.")
        frame_id, fence = result.get("frame_id"), result.get("sequence_fence")
        if type(frame_id) is not int or type(fence) is not int or not frame_id > fence >= -1:
            raise ValueError("The microscope returned no verifiable fresh frame fence.")
        received = result.get("captured_at")
        if (
            type(received) not in (int, float)
            or not math.isfinite(received)
            or result.get("timestamp_kind") != "frame_received"
            or result.get("timestamp_clock") != "unix"
        ):
            raise ValueError("The microscope returned invalid frame receipt metadata.")
        width, height = result.get("width"), result.get("height")
        if not all(type(v) is int and v > 0 for v in (width, height)):
            raise ValueError("The microscope returned no raw image dimensions.")
        turret = completed.get("turret_profile") or {}
        if not turret.get("ready") or any(
            turret.get(k) != initial_profile.get(k) for k in ("id", "digest")
        ):
            raise ValueError("The turret calibration profile changed during acquisition.")
        binding = {
            "stage_instance": after["instance"],
            "stage_reference_revision": after["reference_revision"],
            "camera_session": result.get("camera_session"),
            "microscope_instance": completed.get("instance"),
            "width": width,
            "height": height,
            "image_space": "raw",
            "turret_profile_id": turret.get("id"),
            "turret_profile_revision": turret.get("digest"),
            "camera_settings": camera_geometry(result),
        }
        ident = Path(relative).stem
        observation = {
            **copy.deepcopy(result),
            "id": ident,
            "objective": objective,
            "position_rotations": position,
            "bindings": binding,
            "turret_encoder_reference": reference,
            "stage_before": before,
            "stage_after": after,
            "settlement": settlement,
            "focus": {
                "status": "unverified",
                "source": "prior_operation",
                "prior_operation": copy.deepcopy(completed.get("autofocus_run")),
            },
            "image_url": f"/api/console/ws/sample-search/image/{ident}",
        }
        finish_record(observation, context, microscope, completed)
        if scan_id:
            observation.update(
                scan_id=scan_id,
                objective_basis="operator_prepared",
                reported_objective=reported_objective,
                reported_objective_id=reported_id,
            )
            observation["focus"] = {
                "status": "height_retained",
                "verified": False,
                "source": "operator_prepared",
                "message": "Operator-prepared focus height retained; focus was not checked.",
            }
        from microscope.paths import private_open, run_path

        with private_open(run_path(relative).with_suffix(".json"), "xb") as handle:
            handle.write(json.dumps(observation, allow_nan=False).encode())
        return observation


def point(value, observation):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("Click the landmark in the raw image.")
    for v, bound in zip(value, (observation["width"], observation["height"]), strict=True):
        if type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v < bound:
            raise ValueError("The landmark must be inside the raw image.")
    return list(value)
