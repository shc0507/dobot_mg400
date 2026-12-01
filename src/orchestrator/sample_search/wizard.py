"""Shared calibration context checks; no automatic stage movement."""

import math

from orchestrator.transfer_motion import AXES, motors, target_ready

from .acquisition import point, stationary
from .stage_checks import reached


def objective(state):
    return {0: "5x", 2: "20x", 3: "50x"}.get(state.get("objective_id"))


def microscope_identity(state):
    profile = state.get("turret_profile") or {}
    values = (
        state.get("instance"),
        state.get("camera_session"),
        profile.get("id"),
        profile.get("digest"),
    )
    if not all(isinstance(item, str) and item for item in values) or not profile.get("ready"):
        raise ValueError("Select a ready turret profile and wait for microscope/camera identities.")
    epoch = state.get("stop_epoch")
    if type(epoch) is not int or epoch < 0:
        raise ValueError("The microscope has no valid Stop revision.")
    return (*values, epoch)


def validate_targets(stage, targets):
    for target in targets:
        if not all(
            target_ready(stage, motor, target[axis])
            for motor, axis in AXES.items()
            if axis in target
        ):
            raise ValueError("The requested calibration move exceeds calibrated stage bounds.")


def same_pose(stage, position):
    stationary(stage)
    return all(reached(axis, position[AXES[name]]) for name, axis in motors(stage).items())


def centered(observation, pixel):
    pixel = point(pixel, observation)
    if math.dist(pixel, [observation["width"] / 2, observation["height"] / 2]) > 10:
        raise ValueError("Center the same landmark within 10 raw-image pixels before recording.")
    return [observation["position_rotations"][axis] for axis in ("x", "y")]
