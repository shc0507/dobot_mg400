"""Shared calibration context checks; no automatic stage movement."""

import math

from orchestrator.transfer_motion import AXES, finite, motors, target_ready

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
    axes = motors(stage)
    for target in targets:
        for motor, axis in AXES.items():
            if axis not in target:
                continue
            value = target[axis]
            label = axis.upper() if axis in ("x", "y") else "Insert"
            if not finite(value):
                raise ValueError(f"Stage {label} target must be a finite number of rotations.")
            state = axes.get(motor, {})
            lower = state.get("lower_limit_rotations")
            upper = state.get("upper_limit_rotations")
            if not finite(lower) or not finite(upper) or lower > upper:
                raise ValueError(
                    f"Stage {label} calibrated travel limits are unavailable or invalid."
                )
            if not lower <= value <= upper:
                raise ValueError(
                    f"Stage {label} target {value:.9g} rotations is outside calibrated bounds "
                    f"[{lower:.9g}, {upper:.9g}] rotations."
                )
            if not target_ready(stage, motor, value):
                raise ValueError(
                    f"Stage {label} is not ready for positioning. "
                    "Wait for fresh, healthy feedback and the stage cooldown to finish."
                )


def same_pose(stage, position):
    stationary(stage)
    return all(reached(axis, position[AXES[name]]) for name, axis in motors(stage).items())


def centered(observation, pixel):
    pixel = point(pixel, observation)
    if math.dist(pixel, [observation["width"] / 2, observation["height"] / 2]) > 10:
        raise ValueError("Center the same landmark within 10 raw-image pixels before recording.")
    return [observation["position_rotations"][axis] for axis in ("x", "y")]
