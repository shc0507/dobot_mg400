"""Three manually captured landmark pairs with independent X/Y scale averages."""

import copy
import math

from orchestrator.transfer_profiles import _fields

from .calibration import MAX_RESIDUAL_PX, validate_points

METHOD = "paired_axis_average"
PAIR_IDS = ("pair-1", "pair-2", "pair-3")
SLOTS = ("a", "b")
POINT_FIELDS = (
    "id",
    "observation_id",
    "captured_at",
    "position_rotations",
    "pixel",
    "width",
    "height",
)


def validate_paired_points(points):
    if not isinstance(points, list) or len(points) > 6:
        raise ValueError("Record 3 pairs with 2 captures per pair.")
    slots, raw = set(), []
    for point in points:
        _fields(point, POINT_FIELDS + ("pair_id", "slot"), "Paired calibration point")
        pair_id, slot = point["pair_id"], point["slot"]
        if pair_id not in PAIR_IDS or slot not in SLOTS:
            raise ValueError("Choose pair 1, 2, or 3 and capture A or B.")
        key = pair_id, slot
        if key in slots:
            raise ValueError("This pair capture is already recorded. Delete it before recapturing.")
        slots.add(key)
        raw.append({key: point[key] for key in POINT_FIELDS})
    clean = validate_points(raw, unique_poses=False)
    for point, original in zip(clean, points, strict=True):
        point.update(pair_id=original["pair_id"], slot=original["slot"])
    return sorted(clean, key=lambda point: (point["pair_id"], point["slot"]))


def paired_progress(points):
    points = validate_paired_points(points)
    by_slot = {(point["pair_id"], point["slot"]): point for point in points}
    return [
        {
            "id": pair_id,
            "a": copy.deepcopy(by_slot.get((pair_id, "a"))),
            "b": copy.deepcopy(by_slot.get((pair_id, "b"))),
            "complete": all((pair_id, slot) in by_slot for slot in SLOTS),
        }
        for pair_id in PAIR_IDS
    ]


def fit_pairs(points):
    """Average three signed delta-rotation/delta-pixel estimates per axis.

    This diagonal approximation does not correct camera rotation or cross-axis motion.
    Different pairs may use different features, so absolute image origins are not fitted.
    """
    points = validate_paired_points(points)
    pairs = paired_progress(points)
    result = {
        "method": METHOD,
        "matrix_px_per_rotation": None,
        "matrix_rotations_per_px": None,
        "origin_rotations": None,
        "origin_pixel": None,
        "rms_px": None,
        "max_px": None,
        "condition": None,
        "sample_count": len(points),
        "pair_count": sum(pair["complete"] for pair in pairs),
        "ready": False,
        "severity": "error",
        "message": "",
        "error_code": None,
        "error_type": None,
        "mitigation": None,
        "residuals_px": [],
        "conversions_rotations_per_px": None,
        "variation_percent": None,
        "pair_results": [],
        "quality_limits": {
            "max_residual_px": MAX_RESIDUAL_PX,
        },
    }
    for pair in pairs:
        row = {
            "id": pair["id"],
            "delta_stage_rotations": None,
            "delta_pixel": None,
            "rotations_per_px": None,
            "residual_px": None,
            "valid": False,
            "error_code": None,
        }
        if not pair["complete"]:
            row["error_code"] = "missing_pair_capture"
            result["pair_results"].append(row)
            continue
        a, b = pair["a"], pair["b"]
        stage = {
            axis: b["position_rotations"][axis] - a["position_rotations"][axis]
            for axis in ("x", "y")
        }
        pixel = {axis: b["pixel"][i] - a["pixel"][i] for i, axis in enumerate(("x", "y"))}
        row.update(delta_stage_rotations=stage, delta_pixel=pixel)
        if any(stage[axis] == 0 or pixel[axis] == 0 for axis in ("x", "y")):
            row["error_code"] = "zero_pair_displacement"
        else:
            conversion = {axis: stage[axis] / pixel[axis] for axis in ("x", "y")}
            if all(math.isfinite(value) and value != 0 for value in conversion.values()):
                row.update(valid=True, rotations_per_px=conversion)
            else:
                row["error_code"] = "undefined_conversion"
        result["pair_results"].append(row)
    if result["pair_count"] < 3:
        result.update(
            error_code="incomplete_pairs",
            error_type="Incomplete capture pairs",
            message="Record capture A and capture B for each of the 3 pairs.",
            mitigation=(
                "Complete the empty pair slots. Within each pair, mark the same feature "
                "before and after moving both X and Y. Keep Insert fixed."
            ),
        )
        return result
    invalid = [row for row in result["pair_results"] if not row["valid"]]
    if invalid:
        result.update(
            error_code=invalid[0]["error_code"],
            error_type="Undefined pixel conversion",
            message="A pair does not provide a nonzero, finite conversion for both axes.",
            mitigation=(
                "Delete and recapture the indicated pair slot. Move both X and Y enough "
                "to change both pixel coordinates, then mark the same feature. "
                "Wait for the stage to stop."
            ),
        )
        return result
    means = {
        axis: sum(row["rotations_per_px"][axis] / 3 for row in result["pair_results"])
        for axis in ("x", "y")
    }
    if not all(
        math.isfinite(value) and value != 0 and math.isfinite(1 / value) for value in means.values()
    ):
        result.update(
            error_code="undefined_average",
            error_type="Undefined average conversion",
            message="The pair conversions cannot produce a nonzero, finite average.",
            mitigation=(
                "Check axis direction and all 3 pairs. Mark the same feature within each "
                "pair and replace inconsistent captures. No mapping was created."
            ),
        )
        return result
    inverse = {axis: 1 / value for axis, value in means.items()}
    variations = {
        axis: max(
            abs(row["rotations_per_px"][axis] / means[axis] - 1) * 100
            for row in result["pair_results"]
        )
        for axis in ("x", "y")
    }
    errors = []
    for row in result["pair_results"]:
        differences = [
            row["delta_stage_rotations"][axis] * inverse[axis] - row["delta_pixel"][axis]
            for axis in ("x", "y")
        ]
        error = math.hypot(*differences)
        row["residual_px"] = error if math.isfinite(error) else None
        errors.append(error)
    if not all(math.isfinite(value) for value in [*variations.values(), *errors]):
        result.update(
            error_code="undefined_conversion",
            error_type="Undefined pixel conversion",
            message="The pair conversion exceeds the supported numeric range.",
            mitigation=(
                "Recapture the pairs with clear nonzero movement in both axes. "
                "No mapping was created."
            ),
        )
        return result
    condition = max(abs(value) for value in means.values()) / min(
        abs(value) for value in means.values()
    )
    result.update(
        conversions_rotations_per_px=means,
        matrix_rotations_per_px=[[means["x"], 0.0], [0.0, means["y"]]],
        matrix_px_per_rotation=[[inverse["x"], 0.0], [0.0, inverse["y"]]],
        condition=condition if math.isfinite(condition) else None,
        variation_percent=variations,
        rms_px=math.hypot(*(error / math.sqrt(3) for error in errors)),
        max_px=max(errors),
        ready=True,
        severity="success",
        message=(
            "The 3 pair conversions were averaged. This axis-aligned approximation "
            "does not correct camera rotation."
        ),
    )
    if max(errors) > MAX_RESIDUAL_PX:
        result.update(
            severity="warning",
            error_code="pair_variation",
            error_type="Calibration variation",
            message=(
                "The pairs give different conversion estimates. "
                "The mapping remains usable and can be saved and selected."
            ),
            mitigation=(
                "Review pair errors and conversion variation. Correct marks or recapture "
                "after settling if needed. This approximation does not correct "
                "camera rotation or cross-axis motion."
            ),
        )
    return result
