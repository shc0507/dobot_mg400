"""Cameras of the chip transfer.

TrayVision finds tray chips through the vision service (``labctl vision locate chips``) and
the wrist camera model in config/cameras/wrist.json.

The trench camera (camera4 over the crucible) measures the trench, a chip in it, the cup and
a held chip with vision.trench_camera. load_trench_camera() reads its settings file from
``[paths] trench_camera`` and refuses when that is empty or when the base frame asset is missing.
"""

import math
from pathlib import Path

from .config import ROOT
from .plan import chip_yaw
from .stop import Stop, refuse

CHIP_CAMERA = 5  # wrist camera number of `labctl vision locate`


class TrayVision:
    def __init__(self, bench, cfg, model):
        self.bench, self.cfg, self.model = bench, cfg, model

    def locate(self):
        """Chips seen from the tray look pose: [{"xy", "size": [w, l], "yaw_deg"}]."""
        import cv2
        import numpy as np

        from vision import wrist_camera

        top = float(self.cfg.tray["chip_top_z"])
        reply = self.bench.locate_chips(CHIP_CAMERA, top)
        output = (reply.get("last_command") or {}).get("output") or {}
        if not reply.get("ok") or not output.get("calibrated"):
            raise Stop("VISION_LOCATE", f"vision locate failed: {str(reply)[:300]}")
        chips = []
        for d in output.get("detections", []):
            if d.get("label", "Chip") != "Chip":
                continue
            outline = wrist_camera.surface_points(self.model, d["polygon"], self.cfg.look, top)
            (_, (wide, high), angle) = cv2.minAreaRect(np.asarray(outline, np.float32))
            long_axis = math.radians(angle + (90.0 if wide < high else 0.0))
            across = (-math.sin(long_axis), math.cos(long_axis))
            chips.append(
                {
                    "xy": [float(d["robot_mm"]["x"]), float(d["robot_mm"]["y"])],
                    "size": [round(float(min(wide, high)), 2), round(float(max(wide, high)), 2)],
                    "across": list(across),
                    "yaw_deg": round(chip_yaw(across), 2),
                    "conf": d.get("confidence"),
                }
            )
        return chips

    def refine(self, chip, image, pose):
        """Edge fit of one located chip in a wrist frame; None when the fit fails."""
        from vision import chip_fit

        top = float(self.cfg.tray["chip_top_z"])
        half_l, half_w = chip["size"][1] / 2 + 3, chip["size"][0] / 2 + 3
        fitted = chip_fit.fit(
            self.model, image, pose, top, chip["xy"], chip["yaw_deg"], half_l, half_w
        )
        if not fitted or "centre" not in fitted:
            return None
        return fitted

    def frame(self):
        return self.bench.frame("camera5")


def load_trench_camera(cfg, bench):
    """The trench camera of the bench (vision.trench_camera), or a refusal."""
    entry = str(cfg.paths.get("trench_camera") or "").strip()
    if not entry:
        raise refuse(
            "TRENCH_CAMERA_NOT_INSTALLED",
            "[paths] trench_camera is empty: the trench camera is not configured",
        )
    from vision.trench_camera import camera
    from vision.trench_camera import config as camera_config

    path = Path(entry)
    if not path.is_absolute():
        path = ROOT / path
    try:
        settings = camera_config.load(path)
    except (OSError, ValueError, KeyError) as error:
        raise refuse("TRENCH_CAMERA_CONFIG", f"{path}: {error}") from error
    try:
        return camera.TrenchCamera(settings, stop=Stop)
    except camera.AssetMissing as error:
        raise refuse("TRENCH_CAMERA_NOT_INSTALLED", str(error)) from error
