"""The trench camera of the chip transfer: frames, drift check, trench reference and readings.

TrenchCamera gives the interface that src/orchestrator/chip_transfer/transfer.py uses:
open, close, capture, drift_check, shift, detect, consistent, cup, held_chip, floor_chip_gone,
verify, register and rows. Every frame is warped into the base view before a measurement.
"""

import hashlib
import os
from pathlib import Path

import cv2
import numpy as np

from . import detect as detect_mod
from . import measure, register, view
from .stream import Stream, StreamError, decode, set_controls


class CameraStop(RuntimeError):
    """End of the run for a camera reason. code: a short upper-case reason."""

    def __init__(self, code, message):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class AssetMissing(RuntimeError):
    """The base frame of the trench camera is not installed or not readable."""


def load_base(path, sha256=None):
    """The base frame; with sha256, only the file that the base view belongs to."""
    path = Path(path)
    data = path.read_bytes() if path.is_file() and os.access(path, os.R_OK) else None
    if data is None:
        raise AssetMissing(
            f"base frame {path} missing or not readable: install the asset trench-camera-base"
        )
    if sha256 and hashlib.sha256(data).hexdigest() != sha256:
        raise AssetMissing(f"base frame {path} is not the frame of config/cameras/trench.json")
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise AssetMissing(f"base frame {path} does not decode")
    return image


def _named(path, prefix):
    """The overlay path of a frame path: t_<tag>.jpg -> <prefix>_<tag>.jpg."""
    path = Path(path)
    name = path.name[2:] if path.name.startswith("t_") else path.name
    return str(path.with_name(f"{prefix}_{name}"))


class TrenchCamera:
    """settings: vision.trench_camera.config.Settings. stop: the exception class raised for a
    camera stop, called as stop(code, message)."""

    def __init__(
        self,
        settings,
        *,
        base=None,
        stream=None,
        controls=set_controls,
        wrist_model=None,
        stop=CameraStop,
        state_dir=None,
    ):
        self.s, self.stop = settings, stop
        cam = settings.camera
        self.base = base
        if base is None:
            sha = settings.base_view.get("base_frame_sha256")
            self.base = load_base(settings.paths["base_frame"], sha)
        self.stream = stream or Stream(
            cam["stream"],
            open_timeout=float(cam["open_timeout_s"]),
            attempts=int(cam["open_attempts"]),
        )
        self.controls = controls
        self._wrist_model = wrist_model
        self.views = view.ViewStore(state_dir or settings.paths["state_dir"], settings.seed_h)
        self.view = self.views.load()
        self.rows = tuple(int(v) for v in settings.detect["rows"])
        self.size = tuple(int(v) for v in cam["size"])
        self.last_raw = self.last_path = None

    # ---- stream
    def open(self, note):
        controls = [tuple(c) for c in self.s.camera.get("controls", [])]
        if controls:
            try:
                note("camera4 controls", **self.controls(self.s.camera["device"], controls))
            except (OSError, KeyError) as error:
                raise self.stop("CAMERA4", f"camera4 controls not set: {error}") from error
        try:
            self.stream.open()
        except StreamError as error:
            raise self.stop("CAMERA4", str(error)) from error

    def close(self):
        self.stream.close()

    def _raw(self):
        import time

        cam = self.s.camera
        data = self.stream.latest(
            time.time() + float(cam["settle_s"]), float(cam["frame_timeout_s"])
        )
        return decode(data, self.size)

    def capture(self, path):
        """Frame warped into the base view, saved at path; the raw frame is kept as *_raw.jpg."""
        quality = [cv2.IMWRITE_JPEG_QUALITY, int(self.s.camera["jpeg_quality"])]
        try:
            raw = self._raw()
        except StreamError:
            self.stream.close()
            try:
                self.stream.open()
                raw = self._raw()
            except StreamError as error:
                raise self.stop(
                    "CAMERA4", f"camera4 frame failed after a reopen: {error}"
                ) from error
        cv2.imwrite(str(path)[:-4] + "_raw.jpg", raw, quality)
        image = view.warp(raw, self.view["H"])
        cv2.imwrite(str(path), image)
        self.last_raw, self.last_path = raw, str(path)
        return image

    # ---- view
    def check(self, raw):
        """Drift of a raw frame against the current view (no change)."""
        return view.check_frame(raw, self.base, self.view["H"], self.s)

    def drift_check(self, note, tag, auto=True):
        """Check the last frame against the current view. A turn is corrected (unless auto is
        off); a moved camera or another scene stops the run. Return the (re-warped) frame."""
        r = self.check(self.last_raw)
        note("camera4 drift check", tag=tag, verdict=r["verdict"], why=r.get("why"))
        if r["verdict"] == "ok":
            return cv2.imread(self.last_path)
        if r["verdict"] == "turned":
            if not auto:
                raise self.stop("CAMERA_TURNED", f"{r['why']}; recalibrate camera4")
            self.view, name = self.views.apply(r, f"chip transfer ({tag})")
            note("camera4 turn corrected, previous view archived", archived=name)
            image = view.warp(self.last_raw, self.view["H"])
            cv2.imwrite(self.last_path, image)
            return image
        code = "CAMERA_MOVED" if r["verdict"] == "moved" else "CAMERA_VIEW"
        raise self.stop(code, f"{r['why']}; check camera4 with the stage out and the arm at PARK")

    def shift(self, previous_path, image):
        previous = cv2.imread(str(previous_path))
        if previous is None:
            raise self.stop("CAMERA_VIEW", f"last reference frame {previous_path} not readable")
        return view.crucible_shift(previous, image, self.s)

    # ---- trench
    def detect(self, image, prefix, shift, ref_ends=None):
        """Trench detection. shift "auto": the crucible shift against the base frame."""
        if shift == "auto":
            dx, dy, _ = view.crucible_shift(self.base, image, self.s)
            bx, by = self.s.base_det["shift_px"]
            shift = (bx + dx, by + dy)
        return detect_mod.detect(image, self.s, shift, ref_ends=ref_ends, out_prefix=prefix)

    def consistent(self, det):
        return view.trench_consistent(det, self.s.base_det, self.s)

    def _ref(self, ref):
        image = cv2.imread(str(ref["path"]))
        if image is None:
            raise self.stop("CAMERA_VIEW", f"reference frame {ref['path']} not readable")
        return image, ref["det"]

    def cup(self, path, ref):
        image = self.capture(path)
        rim, rdet = self._ref(ref)
        return measure.cup(image, rim, rdet, self.s, _named(path, "c"))

    def held_chip(self, path, ref):
        image = self.capture(path)
        rim, rdet = self._ref(ref)
        return measure.held_chip(image, rim, rdet, self.s, _named(path, "h"))

    def floor_chip_gone(self, path, ref):
        image = self.capture(path)
        rim, rdet = self._ref(ref)
        return measure.floor_chip_gone(image, rim, rdet)

    def verify(self, path, ref):
        """Landing check: the chip in a frame taken after the release (path), with the search
        bands of the reference."""
        after = detect_mod.detect(
            cv2.imread(str(path)), self.s, tuple(ref["det"]["shift_px"]), out_prefix=str(path)[:-4]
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
        """Wrist registration of the trench from frames at pose."""
        if self._wrist_model is None:
            from vision import wrist_camera

            self._wrist_model = wrist_camera.load()
        result, _ = register.register(frames, pose, self._wrist_model, self.s)
        return result
