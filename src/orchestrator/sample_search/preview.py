"""Explicitly simulated acquisition for the local Console preview."""

import copy
import json
import time
from uuid import uuid4

from .acquisition import LENS_IDS, coordinates


class PreviewAcquisition:
    def __init__(self, root, stage_reader=None, stage_stopper=None, stage_owner=None):
        self.root = root
        self.stage_reader = stage_reader
        self.stage_stopper = stage_stopper
        self.stage_owner = stage_owner
        self.origin = None
        self.objective = "5x"
        self.frame = 0
        self.position = {"x": 2.0, "y": 2.0, "insert": 5.0}
        self.epoch = 0
        self.focus_verified = False
        self.session = uuid4().hex

    def owns(self, page):
        return self.stage_owner(page) if self.stage_owner is not None else True

    def stage(self):
        if self.stage_reader is not None:
            return self.stage_reader()
        return {
            "instance": self.session,
            "reference_revision": 1,
            "stop_epoch": self.epoch,
            "connected": True,
            "demo": True,
            "motors": [
                {
                    "id": motor,
                    "position_rotations": self.position[axis],
                    "encoder": "ok",
                    "telemetry_fresh": True,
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
            "turret_profile": {"id": "preview", "digest": "preview", "ready": True},
            "autofocus_run": {"verified": self.focus_verified, "demo": True},
        }

    def move(self, page, target, check):
        check()
        if self.stage_reader is not None:
            raise ValueError("Move the shared preview stage through the Motion controls.")
        self.position.update(target)
        self.focus_verified = False

    def command(self, page, action, params, check):
        check()
        if action == "select_objective":
            self.objective = next(k for k, v in LENS_IDS.items() if v == params["id"])
            self.focus_verified = False
        elif action == "autofocus":
            self.focus_verified = True
        return {"demo": True, "verified": action == "autofocus"}, self.microscope()

    def capture(self, page, check):
        import cv2
        import numpy as np

        check()
        self.frame += 1
        ident = uuid4().hex
        scale = {"5x": 1, "20x": 4, "50x": 10}[self.objective]
        measured = coordinates(self.stage())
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
        self.root.mkdir(parents=True, exist_ok=True)
        ok, encoded = cv2.imencode(".png", pixels)
        if not ok:
            raise ValueError("The simulated image could not be encoded.")
        (self.root / f"{ident}.png").write_bytes(encoded.tobytes())
        stage = self.stage()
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
            "camera_session": self.session,
            "width": 640,
            "height": 480,
            "image_space": "raw",
            "objective": self.objective,
            "bindings": bindings,
            "camera_settings": copy.deepcopy(settings),
            "camera_settings_before": copy.deepcopy(settings),
            "camera_settings_after": copy.deepcopy(settings),
            "settings_stable": True,
            "settings_sampling": "around_frame_receipt",
            "position_rotations": copy.deepcopy(coordinates(self.stage())),
            "focus": {"verified": False, "source": "simulated"},
            "demo": True,
        }
        (self.root / f"{ident}.json").write_text(json.dumps(result), encoding="utf-8")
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
