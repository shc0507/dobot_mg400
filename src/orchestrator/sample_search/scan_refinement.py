"""Linked objective scans and marked-point centering; no device dispatch."""

import copy
import math

import numpy as np

from .scan_motion import validate_step
from .scan_planner import COUNTS, MAX_FIELDS

OBJECTIVES = ("5x", "20x", "50x")
PARENT_OBJECTIVES = {"20x": "5x", "50x": "20x"}
CENTER_MODE = "marked_center_v1"
SEARCH_METHODS = ("full_window", "match_current_view")


def search_method(value="full_window", *, lens="5x"):
    if value not in SEARCH_METHODS:
        raise ValueError("Choose full_window or match_current_view as the search method.")
    if value == "match_current_view" and lens not in PARENT_OBJECTIVES:
        raise ValueError("Match current view is available only for 20x and 50x.")
    return value


def completed_alignment(run):
    """A completed local alignment supplies an image footprint, not grid coverage."""
    return bool(
        run.get("search_method") == "match_current_view"
        and run.get("objective") in PARENT_OBJECTIVES
        and (run.get("alignment") or {}).get("phase") == "completed"
        and not (run.get("alignment") or {}).get("fallback_started")
        and (run.get("result") or {}).get("status") == "current_view_aligned"
        and (run.get("selection") or {}).get("status") == "positioned"
    )


def objective(value="5x"):
    if value not in OBJECTIVES:
        raise ValueError("Choose the 5x, 20x, or 50x automatic search.")
    return value


def run_objective(run):
    return objective(run.get("objective", "5x"))


def selected_view(run):
    choice = run.get("target_choice") or {}
    return choice.get("view") if choice.get("status") == "positioned" else run.get("winning_view")


def parent_footprint(run, *, child_objective="20x"):
    parent_objective = PARENT_OBJECTIVES.get(objective(child_objective))
    if parent_objective is None:
        raise ValueError("A 5x search uses its saved window, not a parent search.")
    if (
        run_objective(run) != parent_objective
        or run.get("status") != "completed"
        or run.get("reference_scope") != "search_images"
        or (run.get("grid", {}).get("remaining") != 0 and not completed_alignment(run))
        or not selected_view(run)
    ):
        raise ValueError(f"Complete a {parent_objective} search with a scored winning image first.")
    value = selected_view(run).get("footprint_rotations")
    try:
        polygon = np.array([[point[axis] for axis in ("x", "y")] for point in value], dtype=float)
    except (TypeError, KeyError, ValueError) as error:
        raise ValueError(
            f"The winning {parent_objective} image has no usable coordinate footprint."
        ) from error
    if polygon.shape != (4, 2) or not np.isfinite(polygon).all():
        raise ValueError(f"The winning {parent_objective} image has no finite 4-corner footprint.")
    return polygon


def footprint_plan(parent, profile, limits, *, step_px, objective="20x"):
    """Sweep the parent frame parallelogram using the next objective's conversion.

    Grid axes follow the parent frame, preserving shear and rotation. A small
    inward margin makes native encoder rounding stay inside that footprint.
    """
    polygon = parent_footprint(parent, child_objective=objective)
    parent_objective = PARENT_OBJECTIVES[objective]
    origin, u, v = polygon[0], polygon[1] - polygon[0], polygon[3] - polygon[0]
    basis = np.column_stack((u, v))
    if not np.allclose(polygon[2], origin + u + v, rtol=1e-9, atol=1e-9):
        raise ValueError(
            f"The winning {parent_objective} footprint is not a calibrated frame parallelogram."
        )
    dimensions = [profile["bindings"][key] for key in ("width", "height")]
    validate_step(step_px, dimensions)
    matrix = np.asarray(profile["lenses"][objective]["fit"]["matrix_px_per_rotation"], dtype=float)
    try:
        inverse, local = np.linalg.inv(matrix), np.linalg.inv(basis)
    except (np.linalg.LinAlgError, ValueError) as error:
        raise ValueError(
            f"The {objective} conversion and winning {parent_objective} footprint "
            "must be invertible."
        ) from error
    if matrix.shape != (2, 2) or not np.isfinite(matrix).all() or not np.isfinite(local).all():
        raise ValueError(
            f"The {objective} conversion and winning {parent_objective} footprint must be finite."
        )
    bounds = {}
    for column, axis in enumerate(("x", "y")):
        low, high = float(polygon[:, column].min()), float(polygon[:, column].max())
        if not limits[axis][0] <= low < high <= limits[axis][1]:
            raise ValueError(
                f"The winning {parent_objective} footprint exceeds current "
                f"{axis.upper()} stage limits."
            )
        bounds[axis] = [low, high]
    margin = np.sum(np.abs(local), axis=1) * (0.500001 / COUNTS)
    if np.any(margin >= 0.5):
        raise ValueError(
            f"The winning {parent_objective} footprint is below native encoder resolution."
        )
    slack = float(np.linalg.norm(matrix, axis=0).sum()) / COUNTS
    if step_px <= slack:
        raise ValueError("Increase the pixel step: its stage travel is below encoder resolution.")
    intervals = [
        max(1, math.ceil(np.linalg.norm(matrix @ axis) * (1 - 2 * inset) / (step_px - slack)))
        for axis, inset in zip((u, v), margin)
    ]
    total = (intervals[0] + 1) * (intervals[1] + 1)
    if total > MAX_FIELDS:
        raise ValueError(
            f"This {objective} window needs {total} fields; the limit is {MAX_FIELDS}. "
            "Increase the pixel step."
        )
    values = [np.linspace(inset, 1 - inset, count + 1) for inset, count in zip(margin, intervals)]
    points = []
    for row, b in enumerate(values[1]):
        for a in values[0] if row % 2 == 0 else values[0][::-1]:
            position = np.round((origin + a * u + b * v) * COUNTS) / COUNTS
            points.append({axis: float(value) for axis, value in zip(("x", "y"), position)})
    if len({(point["x"], point["y"]) for point in points}) != total:
        raise ValueError(
            f"The {objective} grid repeats native encoder positions. Increase the pixel step."
        )
    return {
        "total": total,
        "completed": 0,
        "remaining": total,
        "next_index": 0,
        "rows": intervals[1] + 1,
        "columns": intervals[0] + 1,
        "points": points,
        "bounds": bounds,
        "polygon": copy.deepcopy(selected_view(parent)["footprint_rotations"]),
        "step_px": step_px,
        "dimensions": dimensions,
        "mapping": matrix.tolist(),
        "inverse_mapping": inverse.tolist(),
        "kind": "parent_footprint",
    }


def marked_target(run, view):
    """Matching already expresses the reference anchor in captured raw pixels."""
    anchor = np.asarray((view.get("match") or {}).get("anchor"), dtype=float)
    dimensions = np.asarray([view.get("width"), view.get("height")], dtype=float)
    inverse = np.asarray(run["grid"]["inverse_mapping"], dtype=float)
    if anchor.shape != (2,) or not np.isfinite(anchor).all():
        raise ValueError("The winning match has no finite marked target position.")
    if dimensions.shape != (2,) or not np.isfinite(dimensions).all() or np.any(dimensions <= 0):
        raise ValueError("The winning image dimensions are unavailable.")
    delta = dimensions / 2 - anchor
    pose = view["capture_position_rotations"]
    target = np.asarray([pose[axis] for axis in ("x", "y")]) + inverse @ delta
    if not np.isfinite(target).all():
        raise ValueError("The marked target cannot be converted to finite stage coordinates.")
    return {
        "target_rotations": {**pose, **dict(zip(("x", "y"), map(float, target)))},
        "matched_anchor_px": anchor.tolist(),
        "image_center_px": (dimensions / 2).tolist(),
        "pixel_delta": delta.tolist(),
        "capture_position_rotations": copy.deepcopy(pose),
    }
