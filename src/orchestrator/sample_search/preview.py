"""Explicitly simulated acquisition for the local Console preview."""

import copy
import json
import re
import time
from uuid import uuid4

from .acquisition import LENS_IDS, coordinates, unchanged


class PreviewAcquisition:
    def __init__(
        self,
        root,
        stage_reader=None,
        stage_stopper=None,
        stage_owner=None,
        *,
        stage_mover=None,
        clock=None,
        sleep=None,
    ):
        self.root = root
        self.stage_reader = stage_reader
        self.stage_stopper = stage_stopper
        self.stage_owner = stage_owner
        self.stage_mover = stage_mover
        self.origin = None
        self.objective = "5x"
        self.frame = 0
        self.position = {"x": 2.0, "y": 2.0, "insert": 5.0}
        self.epoch = 0
        self.focus_verified = False
        self.focus_run = None
        self.last_command = None
        self.stage_command = {"id": uuid4().hex, "action": "preview_initial_state", "demo": True}
        self.session = uuid4().hex
        self.stage_seq = 0
        self.clock = clock or time.monotonic
        self.sleep = sleep

    def owns(self, page):
        return self.stage_owner(page) if self.stage_owner is not None else True

    def stage(self):
        if self.stage_reader is not None:
            return self.stage_reader()
        self.stage_seq += 1
        return {
            "instance": self.session,
            "reference_revision": 1,
            "stop_epoch": self.epoch,
            "connected": True,
            "demo": True,
            "last_command": copy.deepcopy(self.stage_command),
            "seq": self.stage_seq,
            "sampled_at": self.clock(),
            "motors": [
                {
                    "id": motor,
                    "position_rotations": self.position[axis],
                    "encoder": "ok",
                    "telemetry_fresh": True,
                    "telemetry_age_ms": 0,
                    "limit_telemetry_age_ms": 0,
                    "mode": "idle",
                    "fault": None,
                    "calibration": None,
                    "positioning_ready": True,
                    "lower_limit_rotations": 0.0,
                    "upper_limit_rotations": 30.0,
                    "tolerance": 4 / 4096,
                    "cooldown": 0,
                }
                for motor, axis in (("top", "x"), ("bottom", "y"), ("insert", "insert"))
            ],
        }

    def microscope(self):
        return {
            "instance": self.session,
            "stop_epoch": self.epoch,
            "camera_session": self.session,
            "objective_id": LENS_IDS[self.objective],
            "busy": False,
            "locked": False,
            "demo": True,
            "focus_position_pulses": 0,
            "last_command": copy.deepcopy(self.last_command),
            "turret_profile": {"id": "preview", "digest": "preview", "ready": True},
            "autofocus_run": {
                "id": self.focus_run,
                "objective_id": LENS_IDS[self.objective],
                "verified": self.focus_verified,
                "demo": True,
            },
        }

    def move(self, page, target, check):
        check()
        if self.stage_mover is not None:
            self.stage_mover(page, target, check)
            self.focus_verified = False
            return
        if self.stage_reader is not None:
            raise ValueError("Move the shared preview stage through the Motion controls.")
        self.position.update(target)
        self.stage_command = {
            "id": uuid4().hex,
            "action": "position",
            "result": "ok",
            "demo": True,
        }
        self.focus_verified = False

    def command(self, page, action, params, check):
        check()
        if action == "select_objective":
            self.objective = next(k for k, v in LENS_IDS.items() if v == params["id"])
            self.focus_verified = False
        elif action == "autofocus":
            self.focus_verified = True
            self.focus_run = uuid4().hex
        self.last_command = {
            "id": uuid4().hex,
            "client": page,
            "action": action,
            "result": "ok",
            "demo": True,
        }
        return {"demo": True, "verified": action == "autofocus"}, self.microscope()

    def capture(self, page, check, *, progress=None, context=None):
        import cv2
        import numpy as np

        from .records import finish_record
        from .settlement import settle_stage

        check()
        stage, settlement = settle_stage(
            self.stage, check, progress=progress, clock=self.clock, sleep=self.sleep
        )
        measured = coordinates(stage)
        if progress is not None:
            progress(
                {
                    "phase": "capturing",
                    "message": "Stage settled. Capturing a simulated raw frame.",
                    "position_rotations": copy.deepcopy(measured),
                    "settlement": copy.deepcopy(settlement),
                }
            )
        check()
        microscope = self.microscope()
        scan_id = (context or {}).get("scan_id")
        if scan_id is not None and (
            not isinstance(scan_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", scan_id)
            or (context or {}).get("assumed_objective") not in ("5x", "20x", "50x")
        ):
            raise ValueError("The search capture context is invalid.")
        self.frame += 1
        ident = uuid4().hex
        objective = context["assumed_objective"] if scan_id else self.objective
        scale = {"5x": 1, "20x": 4, "50x": 10}[self.objective]
        if self.origin is None:
            self.origin = dict(measured)
        dx = measured["x"] - self.origin["x"]
        dy = measured["y"] - self.origin["y"]
        x, y = round(320 + scale * (800 * dx + 80 * dy)), round(240 + scale * (-40 * dx + 750 * dy))
        pixels = np.full((480, 640, 3), (35, 37, 40), dtype=np.uint8)
        for offset in range(-300, 301, 30):
            cv2.line(pixels, (x + offset, 0), (x + offset, 479), (60, 65, 70), 1)
            cv2.line(pixels, (0, y + offset), (639, y + offset), (60, 65, 70), 1)
        cv2.circle(pixels, (x, y), 12, (200, 180, 70), 2)
        cv2.drawMarker(pixels, (x, y), (240, 240, 240), markerSize=18, thickness=1)
        cv2.putText(
            pixels,
            "SIMULATED CHIP LANDMARK",
            (15, 28),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (190, 190, 190),
            1,
        )
        folder = self.root / "scans" / scan_id / "captures" if scan_id else self.root
        folder.mkdir(parents=True, exist_ok=True)
        ok, encoded = cv2.imencode(".png", pixels)
        if not ok:
            raise ValueError("The simulated image could not be encoded.")
        (folder / f"{ident}.png").write_bytes(encoded.tobytes())
        after = self.stage()
        unchanged(stage, after)
        check()
        bindings = {
            "stage_instance": stage["instance"],
            "stage_reference_revision": stage["reference_revision"],
            "camera_session": self.session,
            "microscope_instance": self.session,
            "width": 640,
            "height": 480,
            "image_space": "raw",
            "turret_profile_id": "preview",
            "turret_profile_revision": "preview",
            "camera_settings": {"crop": None, "binning": None},
        }
        settings = {
            "crop": None,
            "binning": None,
            "exposure_us": 10000,
            "gain": 1,
            "auto_exposure": False,
            "preview_stabilization": False,
        }
        result = {
            "id": ident,
            "image_url": f"/api/console/ws/sample-search/image/{ident}",
            "frame_id": self.frame,
            "captured_at": time.time(),
            "timestamp_kind": "frame_received",
            "timestamp_clock": "unix",
            "camera_session": self.session,
            "width": 640,
            "height": 480,
            "image_space": "raw",
            "objective": objective,
            "bindings": bindings,
            "camera_settings": copy.deepcopy(settings),
            "camera_settings_before": copy.deepcopy(settings),
            "camera_settings_after": copy.deepcopy(settings),
            "settings_stable": True,
            "settings_sampling": "around_frame_receipt",
            "position_rotations": copy.deepcopy(measured),
            "stage_before": stage,
            "stage_after": after,
            "settlement": settlement,
            "focus": {"status": "unverified", "verified": False, "source": "simulated"},
            "demo": True,
        }
        finish_record(result, context, microscope, self.microscope())
        if scan_id:
            result.update(
                scan_id=scan_id,
                objective_basis="operator_prepared",
                reported_objective=self.objective,
                reported_objective_id=microscope.get("objective_id"),
            )
        (folder / f"{ident}.json").write_text(json.dumps(result), encoding="utf-8")
        return result

    def stop(self):
        self.epoch += 1
        self.focus_verified = False
        if self.stage_stopper is not None:
            return [
                self.stage_stopper(None),
                {"device": "microscope", "outcome": "confirmed", "demo": True},
            ]
        return [
            {"device": d, "outcome": "confirmed", "demo": True} for d in ("stage", "microscope")
        ]

    def stop_owned(self, page):
        if self.stage_stopper is not None:
            self.epoch += 1
            self.focus_verified = False
            return [
                self.stage_stopper(page),
                {"device": "microscope", "outcome": "confirmed", "demo": True},
            ]
        return self.stop()
