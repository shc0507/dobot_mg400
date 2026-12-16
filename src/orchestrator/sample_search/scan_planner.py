"""Finite stage-axis rectangle sweeps with calibrated pixel spacing."""

import math

import numpy as np

from .scan_motion import default_step, validate_step

MAX_FIELDS = 10000
COUNTS = 4096


def create_plan(bounds, xy_profile, limits, *, step_px=None, objective="5x"):
    """Include both rectangle boundaries and traverse alternate rows backwards.

    The full affine matrix converts stage-axis displacement to image displacement.
    The old calibration offset is deliberately not used to place this rectangle.
    """
    dimensions = [xy_profile["bindings"][key] for key in ("width", "height")]
    if step_px is None:
        step_px = default_step(dimensions)
    validate_step(step_px, dimensions)
    matrix = np.asarray(
        xy_profile["lenses"][objective]["fit"]["matrix_px_per_rotation"], dtype=float
    )
    if matrix.shape != (2, 2) or not np.isfinite(matrix).all():
        raise ValueError(f"The {objective} calibration has no finite 2 by 2 conversion.")
    try:
        inverse = np.linalg.inv(matrix)
    except np.linalg.LinAlgError as error:
        raise ValueError(f"The {objective} calibration conversion is not invertible.") from error
    axes, counts = {}, {}
    for column, axis in enumerate(("x", "y")):
        low, high = bounds[axis]
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (low, high)):
            raise ValueError("Search window coordinates must be finite rotations.")
        if low >= high or not limits[axis][0] <= low < high <= limits[axis][1]:
            raise ValueError(
                f"The search window {axis.upper()} bounds exceed current stage limits."
            )
        weight = float(np.linalg.norm(matrix[:, column]))
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError(f"The {objective} calibration has no defined stage-axis scale.")
        spacing_counts = math.floor(step_px * COUNTS / weight)
        if spacing_counts < 1:
            raise ValueError(
                "Increase the pixel step: its stage travel is below encoder resolution."
            )
        first, last = math.ceil(low * COUNTS), math.floor(high * COUNTS)
        if first >= last:
            raise ValueError("The search window needs distinct encoder coordinates on both axes.")
        intervals = math.ceil((last - first) / spacing_counts)
        counts[axis] = intervals + 1
        axes[axis] = (first, last, intervals)
    total = counts["x"] * counts["y"]
    if total > MAX_FIELDS:
        raise ValueError(
            f"This rectangle needs {total} fields; the limit is {MAX_FIELDS}. "
            "Increase the pixel step or record a smaller window."
        )
    coordinates = {
        axis: [round(first + (last - first) * i / n) / COUNTS for i in range(n + 1)]
        for axis, (first, last, n) in axes.items()
    }
    points = [
        {"x": x, "y": y}
        for row, y in enumerate(coordinates["y"])
        for x in (coordinates["x"] if row % 2 == 0 else coordinates["x"][::-1])
    ]
    return {
        "total": total,
        "completed": 0,
        "remaining": total,
        "next_index": 0,
        "rows": counts["y"],
        "columns": counts["x"],
        "points": points,
        "bounds": bounds,
        "step_px": step_px,
        "dimensions": dimensions,
        "mapping": matrix.tolist(),
        "inverse_mapping": inverse.tolist(),
    }


def footprint(plan, position):
    """Full captured frame, in stage rotations; preserve shear and rotation."""
    origin = np.array([position[axis] for axis in ("x", "y")])
    inverse = np.asarray(plan["inverse_mapping"])
    width, height = plan["dimensions"]
    center = np.array([width / 2, height / 2])
    return [
        {axis: float(value) for axis, value in zip(("x", "y"), origin + inverse @ (center - p))}
        for p in np.array([[0, 0], [width, 0], [width, height], [0, height]])
    ]
