"""Fit all human-marked raw-image observations in measured encoder rotations."""

import copy

import numpy as np

from orchestrator.transfer_profiles import _fields, _text, _timestamp

from .registration import number, vector

MAX_POINTS = 128
INSERT_TOLERANCE = 4 / 4096
MAX_CONDITION = 100.0
MAX_RESIDUAL_PX = 2.0


def validate_points(points):
    if not isinstance(points, list) or len(points) > MAX_POINTS:
        raise ValueError("Use at most 128 landmark observations.")
    clean, ids, observations, poses = [], set(), set(), set()
    dimensions, inserts = None, []
    for point in points:
        _fields(
            point,
            (
                "id",
                "observation_id",
                "captured_at",
                "position_rotations",
                "pixel",
                "width",
                "height",
            ),
            "Calibration point",
        )
        result = copy.deepcopy(point)
        for key, seen in (("id", ids), ("observation_id", observations)):
            value = _text(result[key], key, 128)
            if value in seen:
                raise ValueError(
                    "Each calibration point must use a unique point and observation ID."
                )
            seen.add(value)
            result[key] = value
        stamp = result["captured_at"]
        if isinstance(stamp, str):
            _timestamp(stamp)
        elif number(stamp) < 0:
            raise ValueError("Capture time must be a nonnegative Unix timestamp.")
        for key in ("width", "height"):
            if type(result[key]) is not int or not 1 <= result[key] <= 32768:
                raise ValueError("Raw image dimensions must be positive integers.")
        shape = (result["width"], result["height"])
        if dimensions is not None and shape != dimensions:
            raise ValueError("All calibration points must use the same raw image dimensions.")
        dimensions = shape
        _fields(result["position_rotations"], ("x", "y", "insert"), "Measured stage pose")
        pose = {key: number(value) for key, value in result["position_rotations"].items()}
        if any(abs(value) > 1_000_000 for value in pose.values()):
            raise ValueError("Encoder coordinates exceed the supported range.")
        xy = pose["x"], pose["y"]
        if xy in poses:
            raise ValueError(
                "Move to a different measured X/Y pose before recording another point."
            )
        poses.add(xy)
        inserts.append(pose["insert"])
        if max(inserts) - min(inserts) > INSERT_TOLERANCE:
            raise ValueError("Insert changed between observations. Start a new point set.")
        pixel = vector(result["pixel"])
        if not all(0 <= value < bound for value, bound in zip(pixel, shape, strict=True)):
            raise ValueError("Mark the landmark inside the raw image.")
        result.update(position_rotations=pose, pixel=pixel)
        clean.append(result)
    return clean


def fit_points(points):
    """Centered affine least squares; every observation has equal weight."""
    points = validate_points(points)
    result = {
        "matrix_px_per_rotation": None,
        "matrix_rotations_per_px": None,
        "origin_rotations": None,
        "origin_pixel": None,
        "rms_px": None,
        "max_px": None,
        "condition": None,
        "sample_count": len(points),
        "ready": False,
        "message": "",
    }
    if len(points) < 3:
        result["message"] = (
            "Record at least 3 distinct, noncollinear stage poses for an initial estimate."
        )
        return result
    stage = np.array([[p["position_rotations"][axis] for axis in ("x", "y")] for p in points])
    pixels = np.array([p["pixel"] for p in points])
    origin_stage, origin_pixel = stage.mean(axis=0), pixels.mean(axis=0)
    centered_stage, centered_pixels = stage - origin_stage, pixels - origin_pixel
    result.update(origin_rotations=origin_stage.tolist(), origin_pixel=origin_pixel.tolist())
    if np.linalg.matrix_rank(centered_stage) < 2 or np.linalg.cond(centered_stage) > MAX_CONDITION:
        result["message"] = (
            "Move in both X and Y: the recorded poses do not constrain both axes reliably."
        )
        return result
    matrix = np.linalg.lstsq(centered_stage, centered_pixels, rcond=None)[0].T
    condition = float(np.linalg.cond(matrix))
    if not np.isfinite(condition) or condition > MAX_CONDITION:
        result["message"] = (
            "The image mapping is singular or unstable. Check the landmark and axis movements."
        )
        return result
    errors = np.linalg.norm(centered_stage @ matrix.T - centered_pixels, axis=1)
    result.update(
        matrix_px_per_rotation=matrix.tolist(),
        matrix_rotations_per_px=np.linalg.inv(matrix).tolist(),
        rms_px=float(np.sqrt(np.mean(errors**2))),
        max_px=float(errors.max()),
        condition=condition,
    )
    if result["max_px"] > MAX_RESIDUAL_PX:
        result["message"] = (
            "Residual exceeds 2 pixels. Review the marked points; no points were removed."
        )
    elif len(points) < 4:
        result["message"] = (
            "Initial estimate only. Record at least 1 additional pose to check consistency."
        )
    else:
        result.update(ready=True, message="The recorded points support a usable mapping.")
    return result
