"""Read-only encoder coordinate predictions from bound raw-image observations."""

import numpy as np

from orchestrator.transfer_profiles import _fields, _text

from .calibration_profiles import (
    calibration_compatibility,
    calibration_complete,
    validate_calibration,
)
from .profiles import validate_bindings
from .registration import LENSES, number, vector


def _observation(value):
    if not isinstance(value, dict):
        raise ValueError("Use a captured raw-image observation.")
    identifier = _text(value.get("id"), "Observation ID", 128)
    objective = value.get("objective")
    if objective not in LENSES:
        raise ValueError("The observation must use 5x, 20x, or 50x.")
    bindings = validate_bindings(value.get("bindings"))
    if value.get("image_space") != "raw":
        raise ValueError("Coordinate preview requires a raw-image observation.")
    for key in ("width", "height"):
        if type(value.get(key)) is not int or value[key] != bindings[key]:
            raise ValueError("Observation dimensions differ from its raw image bindings.")
    pose = value.get("position_rotations")
    _fields(pose, ("x", "y", "insert"), "Captured encoder position")
    pose = {key: number(item) for key, item in pose.items()}
    if any(abs(item) > 1_000_000 for item in pose.values()):
        raise ValueError("Encoder coordinates exceed the supported range.")
    if "insert_rotations" in bindings and bindings["insert_rotations"] != pose["insert"]:
        raise ValueError("The captured Insert coordinate differs from its observation binding.")
    bindings["insert_rotations"] = pose["insert"]
    return identifier, objective, bindings, pose


def _profile(value, kind, bindings, objective=None):
    profile = validate_calibration(value)
    label = "XY calibration" if kind == "xy" else "Lens offsets"
    if profile["kind"] != kind:
        raise ValueError(f"Choose a {label.lower()} profile.")
    if not calibration_complete(profile, objective):
        raise ValueError(f"{label} is not ready for coordinate preview.")
    compatibility = calibration_compatibility(profile, bindings)
    if not compatibility["compatible"]:
        changed = ", ".join(compatibility["mismatches"])
        raise ValueError(f"{label} is incompatible with the captured observation: {changed}.")
    return profile


def _xy(values):
    # Native floats and finite checks keep every result valid for strict JSON encoding.
    return {key: number(float(value)) for key, value in zip(("x", "y"), values, strict=True)}


def _correction(matrix, pixel, center):
    try:
        correction = np.linalg.solve(matrix, np.subtract(center, pixel))
    except np.linalg.LinAlgError as error:
        raise ValueError(
            "The calibrated image mapping cannot define a stage correction."
        ) from error
    return np.array(list(_xy(correction).values()))


def _offset(profile, objective):
    # 5x defines the common frame, including profiles that omit its zero-offset record.
    if objective == "5x":
        return np.zeros(2)
    return np.array(vector(profile["lenses"][objective]["fit"]["offset_rotations"]))


def preview_coordinates(observation, pixel, xy_profile, offset_profile=None, destination=None):
    """Predict centering poses in the observation's encoder reference; dispatch nothing.

    The caller checks current identities and pinned profile revisions. This calculation
    uses the captured pose, never a later stage position. A fit maps stage displacement
    to feature displacement: correction = inverse(J) * (image center - marked pixel).
    The affine origin cancels for this relative correction.

    Footprint corners are predicted centering poses for raw frame boundaries, ordered
    top-left, top-right, bottom-right, bottom-left. The spans are axis-aligned extents,
    not image-edge lengths. No coordinate here measures millimeters or clearance.
    """
    identifier, objective, bindings, pose = _observation(observation)
    pixel = vector(pixel)
    if not all(
        0 <= value < bindings[key] for value, key in zip(pixel, ("width", "height"), strict=True)
    ):
        raise ValueError("Mark the feature inside the raw image.")
    if destination is not None and destination not in LENSES:
        raise ValueError("Choose 5x, 20x, or 50x as the destination objective.")
    profile = _profile(xy_profile, "xy", bindings, objective)
    fit = profile["lenses"][objective]["fit"]
    matrix = np.array([vector(row) for row in fit["matrix_px_per_rotation"]])
    center = [bindings["width"] / 2, bindings["height"] / 2]
    stage = np.array([pose["x"], pose["y"]])
    correction = _correction(matrix, pixel, center)
    target = stage + correction
    width, height = bindings["width"], bindings["height"]
    corners = [
        _xy(stage + _correction(matrix, corner, center))
        for corner in ([0, 0], [width, 0], [width, height], [0, height])
    ]
    warnings = []
    if fit.get("severity") == "warning":
        warnings.append(f"XY calibration: {fit['message']}")
    result = {
        "read_only": True,
        "units": "encoder_rotations",
        "observation_id": identifier,
        "objective": objective,
        "bindings": bindings,
        "pixel": pixel,
        "image_center_px": center,
        "xy_profile": {key: profile[key] for key in ("id", "revision")},
        "delta_rotations": _xy(correction),
        "target_rotations": {**_xy(target), "insert": pose["insert"]},
        "image_footprint_rotations": {
            "corners": corners,
            **{
                f"{axis}_span": number(
                    max(p[axis] for p in corners) - min(p[axis] for p in corners)
                )
                for axis in ("x", "y")
            },
        },
        "warnings": warnings,
    }
    if offset_profile is None:
        if destination is not None:
            raise ValueError("Select compatible, ready lens offsets for a destination objective.")
        return result
    try:
        offsets = _profile(offset_profile, "offset", bindings)
    except ValueError as error:
        if destination is not None:
            raise
        warnings.append(f"Common 5x coordinates unavailable: {error}")
        return result
    common = target - _offset(offsets, objective)
    result.update(
        offset_profile={key: offsets[key] for key in ("id", "revision")},
        common_5x_rotations={**_xy(common), "insert": pose["insert"]},
    )
    if destination is not None:
        result.update(
            destination=destination,
            destination_target_rotations={
                **_xy(common + _offset(offsets, destination)),
                "insert": pose["insert"],
            },
        )
    return result
