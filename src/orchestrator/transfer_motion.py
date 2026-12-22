"""Encoder coordinate checks for sequential, firmware-controlled stage moves."""

import math

from stage_controller.protocol import position_reached, target_counts

AXES = {"top": "x", "bottom": "y", "insert": "insert"}
MOVE_ORDER = ("bottom", "top", "insert")
SPEED = 0.25
JOG_ROTATIONS = 0.1
ACTIVE_CALIBRATIONS = {"lower", "upper", "center"}
# Insert Sample stops this far below the Insert upper limit. Auto calibrate sets the upper
# limit where the upper switch closes, so a target at the limit parks the carriage on the
# switch. A driver wake can then turn the shaft up to 2 full steps (0.01 rotation) and
# press it. 0.03 rotation is 0.15 mm at the 5 mm ball screw lead.
INSERT_SWITCH_MARGIN = 0.03


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def motors(state):
    return {item["id"]: item for item in state.get("motors", [])}


def fresh(state, motor):
    return (
        state.get("connected") is True
        and motor.get("telemetry_fresh") is True
        and motor.get("encoder") == "ok"
        and motor.get("fault") in (None, "none")
        and finite(motor.get("position_rotations"))
    )


def idle(motor):
    return motor.get("mode") == "idle" and motor.get("calibration") not in ACTIVE_CALIBRATIONS


def insert_targets(axis):
    """Extract Sample (0) and Insert Sample (upper limit minus the switch margin) targets."""
    upper = axis.get("upper_limit_rotations")
    inserted = round(upper - INSERT_SWITCH_MARGIN, 6) if finite(upper) else None
    return {"fully_out": 0.0, "fully_in": inserted}


def coordinates(state):
    axes = motors(state)
    return {
        axis: axes[motor]["position_rotations"]
        if motor in axes and fresh(state, axes[motor])
        else None
        for motor, axis in AXES.items()
    }


def reached(axis, target, slack_counts=0):
    """Apply the stage service's completion rule to a snapshot axis."""
    if not finite(axis.get("tolerance")) or not finite(axis.get("position_rotations")):
        return False
    return position_reached(
        axis["position_rotations"], target_counts(target), axis["tolerance"], slack_counts
    )


def target_ready(state, motor, target):
    """Use board readiness and bounds; never estimate encoder distance from pulses."""
    axis = motors(state).get(motor, {})
    lower, upper = axis.get("lower_limit_rotations"), axis.get("upper_limit_rotations")
    return (
        finite(target)
        and fresh(state, axis)
        and axis.get("positioning_ready") is True
        and finite(lower)
        and finite(upper)
        and lower <= target <= upper
        and finite(axis.get("tolerance"))
        and axis["tolerance"] > 0
    )


def sequence(position, *, stage_only=False):
    order = MOVE_ORDER[:2] if stage_only else MOVE_ORDER
    if not isinstance(position, dict) or set(position) != {AXES[motor] for motor in order}:
        raise ValueError(
            "A stage position needs X and Y rotations."
            if stage_only
            else "A named position needs X, Y and Insert rotations."
        )
    if not all(finite(value) for value in position.values()):
        raise ValueError("A named position needs finite rotations.")
    return [(motor, position[AXES[motor]]) for motor in order]
