"""Pure absolute XY targets; no device dispatch or timed jogs."""

import numpy as np

from stage_controller.protocol import ENCODER_COUNTS_PER_ROTATION, POSITION_LIMIT, target_counts

from .registration import _matrix, vector


def motion_step(run):
    """Use the pinned pixel spacing for travel between scan fields and retries."""
    return run["settings"].get("step_px", 200)


def pixel_step(value):
    if type(value) is not int or not 1 <= value <= 2000:
        raise ValueError("Scan step must be an integer from 1 to 2000 raw pixels.")
    return value


def _short_side(dimensions):
    if (
        not isinstance(dimensions, (list, tuple))
        or len(dimensions) != 2
        or not all(type(value) is int and value > 0 for value in dimensions)
    ):
        raise ValueError("The calibration needs valid raw image width and height.")
    return min(dimensions)


def default_step(dimensions):
    """Round 33% of the shorter raw side to the nearest pixel, matching the UI."""
    side = _short_side(dimensions)
    return min(2000, (33 * side + 50) // 100)


def validate_step(step_px, dimensions):
    """Validate a requested grid step before any capture or motor command."""
    step_px = pixel_step(step_px)
    if step_px > _short_side(dimensions) / 2:
        raise ValueError("Scan step must not exceed half the raw image width or height.")
    return step_px


def positioning_leg(current_rotations, target_rotations, matrix_px_per_rotation):
    """Return a native-quantized absolute XY target without a scan-spacing cap.

    Only the runtime's first-field and best-view positioning paths use this
    helper. Native bounds and all command-admission checks still apply there.
    """
    matrix = _matrix(matrix_px_per_rotation)
    current = np.array(vector([current_rotations[a] for a in ("x", "y")]))
    target = np.array(vector([target_rotations[a] for a in ("x", "y")]))
    if any(abs(value) > POSITION_LIMIT for value in (*current, *target)):
        raise ValueError("The requested coordinates exceed the native encoder range.")
    position = np.array([target_counts(float(value)) for value in target]) / (
        ENCODER_COUNTS_PER_ROTATION
    )
    return {
        "target_rotations": {axis: float(value) for axis, value in zip(("x", "y"), position)},
        "reaches_target": True,
        "fraction": 1.0,
        "path_px": float(np.linalg.norm(matrix, axis=0) @ np.abs(position - current)),
        "remaining_px": 0.0,
    }


def next_leg(current_rotations, target_rotations, matrix_px_per_rotation, *, step_px=200):
    """Return one absolute XY target bounded along the native Y-then-X path.

    The sum of each axis's calibrated pixel travel bounds every point along the
    sequential move, including cross-axis image coupling. After native success
    and stationary feedback, the caller advances from this requested endpoint.
    Measured poses remain capture evidence; they do not replan completed legs.
    Capture at planned grid fields; transit legs do not require images.
    """
    step = pixel_step(step_px)
    matrix = _matrix(matrix_px_per_rotation)
    current = np.array(vector([current_rotations[a] for a in ("x", "y")]))
    target = np.array(vector([target_rotations[a] for a in ("x", "y")]))
    if any(abs(value) > POSITION_LIMIT for value in (*current, *target)):
        raise ValueError("The requested coordinates exceed the native encoder range.")
    counts_per_turn = ENCODER_COUNTS_PER_ROTATION
    start = np.array([target_counts(float(value)) for value in current], dtype=np.int64)
    destination = np.array([target_counts(float(value)) for value in target], dtype=np.int64)
    weights = np.linalg.norm(matrix, axis=0)

    def distance(left, right):
        return float(weights @ np.abs(left - right))

    final = destination / counts_per_turn
    total = distance(current, final)
    if total <= step:
        selected = destination
    else:
        origin = start / counts_per_turn
        # Reserve any rounding distance instead of allowing rounding to exceed
        # the requested bound. Native telemetry normally has exact count values.
        available = max(0.0, step - distance(current, origin))
        delta = destination - start
        cost = distance(origin, final)
        fraction = min(1.0, available / cost) if cost else 0.0
        advance = np.trunc(delta * fraction).astype(np.int64)
        if not np.any(advance):
            # At a small step, one axis can still make a whole-count movement.
            for index in (1, 0):
                if delta[index] and weights[index] / counts_per_turn <= available:
                    advance[index] = 1 if delta[index] > 0 else -1
                    break
            else:
                raise ValueError(
                    "Scan step is below encoder resolution for this move. Increase the pixel step."
                )
        selected = start + advance
    position = selected / counts_per_turn
    travel = distance(current, position)
    if travel > step + 1e-8:
        raise ValueError("The rounded stage target exceeds the configured pixel step.")
    return {
        "target_rotations": {axis: float(value) for axis, value in zip(("x", "y"), position)},
        "reaches_target": bool(np.array_equal(selected, destination)),
        "fraction": min(1.0, travel / total) if total else 1.0,
        "path_px": travel,
        "remaining_px": distance(position, final),
    }
