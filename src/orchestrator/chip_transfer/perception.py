"""Cameras of the chip transfer.

TrayVision finds tray chips through the vision service (``labctl vision locate chips``) and
the wrist camera model in config/cameras/wrist.json.

The trench camera (camera4 over the crucible) measures the trench, a chip in it, the cup and
a held chip. Its measurement code is still a bench module. load_trench_camera() loads it from
the directory in ``[paths] trench_camera`` and refuses when that is empty, or when this process
runs as root and the directory is writable by another user (root must not run unreviewed code).
"""

import importlib
import math
import os
import stat
import subprocess
import sys
from pathlib import Path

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


def _unsafe_for_root(directory):
    """Paths under directory that a non-root user can change, when this process is root."""
    if os.geteuid() != 0:
        return []
    bad = []
    for path in [directory, *directory.glob("*.py")]:
        st = path.stat()
        if st.st_uid != 0 or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            bad.append(str(path))
    return bad


def load_trench_camera(cfg, bench):
    """The trench camera of the bench, or a refusal."""
    entry = str(cfg.paths.get("trench_camera") or "").strip()
    if not entry:
        raise refuse(
            "TRENCH_CAMERA_NOT_INSTALLED",
            "[paths] trench_camera is empty: the trench camera module is not installed",
        )
    dirs = [Path(p) for p in entry.split(os.pathsep)]
    for directory in dirs:
        if not directory.is_dir():
            raise refuse("TRENCH_CAMERA_NOT_INSTALLED", f"{directory} is not a directory")
        bad = _unsafe_for_root(directory)
        if bad:
            raise refuse(
                "TRENCH_CAMERA_UNSAFE", f"root does not run code others can change: {bad[:3]}"
            )
    for directory in reversed(dirs):
        if str(directory) not in sys.path:
            sys.path.insert(0, str(directory))
    modules = {m: importlib.import_module(m) for m in MODULES}
    return BenchTrenchCamera(bench, cfg, modules, dirs)


MODULES = ("detect", "tcam", "camcal", "reg")


class BenchTrenchCamera:
    """Adapter over the bench modules: detect (trench fit), tcam (camera4 stream, cup and held
    chip), camcal (camera turn check and correction), reg (wrist registration of the trench)."""

    def __init__(self, bench, cfg, modules, dirs=()):
        self.bench, self.cfg, self.dirs = bench, cfg, list(dirs)
        self.detect_mod, self.tcam = modules["detect"], modules["tcam"]
        self.camcal, self.reg = modules["camcal"], modules["reg"]
        self.view = self.camcal.load_view() or self.camcal.seed_view()
        self.rows = tuple(self.detect_mod.ROWS)
        self.last_raw = self.last_path = None

    def open(self, note):
        for directory in self.dirs:  # camera4 low light off: the references are taken without it
            ctl = directory / "ctl.py"
            if ctl.exists():
                subprocess.run(["python3", "-I", str(ctl), "0"], capture_output=True, timeout=10)
        for attempt in range(2):
            try:
                self.tcam.cam_open()
                return
            except RuntimeError as error:
                note("camera4 open failed", attempt=attempt, error=str(error)[:200])
        raise Stop("CAMERA4", "camera4 stream does not start")

    def close(self):
        self.tcam.cam_close()

    def capture(self, path):
        """Camera4 frame warped into the base view; the raw frame is kept as *_raw.jpg."""
        import cv2

        raw_path = str(path)[:-4] + "_raw.jpg"
        try:
            raw = self.tcam.capture(raw_path)
        except RuntimeError:
            self.tcam.cam_close()
            self.tcam.cam_open()
            try:
                raw = self.tcam.capture(raw_path)
            except RuntimeError as error:
                raise Stop("CAMERA4", f"camera4 frame failed after a reopen: {error}") from error
        if raw.shape[1] != 3840:
            raw = cv2.resize(raw, (3840, 2160), interpolation=cv2.INTER_CUBIC)
        image = self.camcal.warp(raw, self.view["H"])
        cv2.imwrite(str(path), image)
        self.last_raw, self.last_path = raw, str(path)
        return image

    def drift_check(self, note, tag, auto=True):
        """Check the last frame against the base view. A turn is corrected (unless auto is off);
        a moved camera or another scene stops the run. Return the (re-warped) frame."""
        import cv2

        r = self.camcal.check_frame(self.last_raw, self.view)
        note("camera4 drift check", tag=tag, verdict=r["verdict"], why=r.get("why"))
        if r["verdict"] == "ok":
            return cv2.imread(self.last_path)
        if r["verdict"] == "turned":
            if not auto:
                raise Stop("CAMERA_TURNED", f"{r['why']}; recalibrate camera4")
            self.view, name, _ = self.camcal.apply(self.last_raw, r, f"chip transfer ({tag})")
            note("camera4 turn corrected, previous view archived", archived=name)
            image = self.camcal.warp(self.last_raw, self.view["H"])
            cv2.imwrite(self.last_path, image)
            return image
        code = "CAMERA_MOVED" if r["verdict"] == "moved" else "CAMERA_VIEW"
        raise Stop(code, f"{r['why']}; check camera4 with the stage out and the arm at PARK")

    def shift(self, previous_path, image):
        import cv2

        return self.camcal.crucible_shift(cv2.imread(previous_path), image)

    def detect(self, image, prefix, shift, ref_ends=None):
        return self.detect_mod.detect(image, prefix, shift=shift, ref_ends=ref_ends)

    def consistent(self, det):
        base = self.camcal.base_det()
        return self.camcal.trench_consistent(det, base) if base else None

    def _ref(self, ref):
        import cv2

        return cv2.imread(ref["path"]), ref["det"]

    def cup(self, path, ref):
        image = self.capture(path)
        rim, rdet = self._ref(ref)
        return self.tcam.cup(image, rim, rdet, str(path).replace("t_", "c_"))

    def held_chip(self, path, ref):
        image = self.capture(path)
        rim, rdet = self._ref(ref)
        return self.tcam.held_chip(image, rim, rdet, str(path).replace("t_", "h_"))

    def floor_chip_gone(self, path, ref):
        image = self.capture(path)
        rim, rdet = self._ref(ref)
        return self.tcam.floor_chip_gone(image, rim, rdet)

    def verify(self, path, ref):
        import cv2

        after = self.detect_mod.detect(
            cv2.imread(str(path)), str(path)[:-4], shift=tuple(ref["det"]["shift_px"])
        )
        keys = (
            "centre_arm",
            "length",
            "width",
            "yaw_to_arm_x_deg",
            "offset_from_trench_centre",
            "gap_to_rims_mm",
            "gap_to_step_mm",
            "gap_to_near_end_mm",
        )
        return {k: (after.get("chip") or {}).get(k) for k in keys}

    def register(self, frames, pose):
        result, _ = self.reg.register(frames, pose)
        return result
