"""Click-assisted lens centering plans and saved assumed-center evidence."""

import copy

from orchestrator.transfer_motion import motors

from .acquisition import point
from .records import compatibility
from .registration import stage_correction


def limits(stage):
    return {
        name: {key: axis.get(key) for key in ("lower_limit_rotations", "upper_limit_rotations")}
        for name, axis in motors(stage).items()
    }


def readiness(profile, observation, stage, microscope):
    lens = observation.get("objective") if observation else None
    result = compatibility(profile, observation, stage, microscope, lens)
    if not observation or observation.get("capture_kind") != "offset":
        result = {"compatible": False, "mismatches": ["fresh_offset_capture_required"]}
    return {
        "ready": result["compatible"],
        "objective": lens,
        "xy_profile_id": profile["id"] if profile else None,
        "xy_profile_revision": profile["revision"] if profile else None,
        "mismatches": result["mismatches"],
        "message": "Center the marked feature. Adjust it manually before recording the position."
        if result["compatible"]
        else "Capture a fresh offset image and select a ready, compatible saved XY "
        "calibration for this objective.",
    }


def plan(profile, observation, pixel):
    pixel = point(pixel, observation)
    center = [observation["width"] / 2, observation["height"] / 2]
    matrix = profile["lenses"][observation["objective"]]["fit"]["matrix_px_per_rotation"]
    correction = stage_correction(matrix, pixel, center)
    return {
        "source_observation_id": observation["id"],
        "objective": observation["objective"],
        "selected_pixel": pixel,
        "image_center": center,
        "source_image": {
            key: copy.deepcopy(observation[key])
            for key in ("captured_at", "width", "height", "bindings", "position_rotations")
        },
        "requested_target_rotations": {
            axis: observation["position_rotations"][axis] + correction[index]
            for index, axis in enumerate(("x", "y"))
        },
        "xy_profile": {
            "id": profile["id"],
            "revision": profile["revision"],
            "pixel_matrix": copy.deepcopy(matrix),
        },
        "centering_assumed": True,
        "visually_verified": False,
    }
