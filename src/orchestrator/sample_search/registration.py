"""Pure raw-image registration math. No device commands or inferred physical units."""

import math

import numpy as np

LENSES = ("5x", "20x", "50x")
MAX_OBSERVATIONS = 128


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Use finite numeric measurements.")
    return float(value)


def vector(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("Use 2 measured coordinates.")
    return [number(item) for item in value]


def observations(value, minimum=4):
    if not isinstance(value, list) or not minimum <= len(value) <= MAX_OBSERVATIONS:
        raise ValueError(f"Use {minimum} to {MAX_OBSERVATIONS} observations.")
    result, ids = [], set()
    for item in value:
        if not isinstance(item, dict) or set(item) != {
            "id",
            "stage_delta_rotations",
            "feature_delta_px",
        }:
            raise ValueError("An observation needs an ID and measured stage/image deltas.")
        identifier = item["id"]
        if not isinstance(identifier, str) or not identifier or len(identifier) > 128:
            raise ValueError("Use a nonempty observation ID of at most 128 characters.")
        if identifier in ids:
            raise ValueError("Observation IDs must be unique.")
        ids.add(identifier)
        stage = vector(item["stage_delta_rotations"])
        if not any(stage):
            raise ValueError("A mapping observation must include measured stage movement.")
        result.append(
            dict(
                id=identifier,
                stage_delta_rotations=stage,
                feature_delta_px=vector(item["feature_delta_px"]),
            )
        )
    return result


def _threshold(value):
    value = number(value)
    if value <= 0:
        raise ValueError("The acceptance threshold must be positive.")
    return value


def _matrix(value, max_condition=100):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("Use a 2-by-2 image-to-stage mapping.")
    matrix = np.array([vector(row) for row in value])
    condition = float(np.linalg.cond(matrix))
    if not math.isfinite(condition) or condition > max_condition:
        raise ValueError("The mapping is singular or poorly conditioned.")
    return matrix


def _residual(matrix, records, limit):
    stage = np.array([item["stage_delta_rotations"] for item in records])
    pixels = np.array([item["feature_delta_px"] for item in records])
    errors = np.linalg.norm(stage @ matrix.T - pixels, axis=1)
    maximum = float(errors.max())
    if not math.isfinite(maximum) or maximum > limit:
        raise ValueError("The image displacement residual exceeds the acceptance threshold.")
    return {"rms_px": float(np.sqrt(np.mean(errors**2))), "max_px": maximum}


def fit_mapping(records, *, max_residual_px=2.0, max_condition=100.0):
    """Fit delta_pixel = J * delta_encoder using both directions of each axis."""
    records = observations(records)
    limit, condition_limit = _threshold(max_residual_px), _threshold(max_condition)
    stage = np.array([item["stage_delta_rotations"] for item in records])
    for axis in (0, 1):
        # Classify an axis probe by its dominant measured movement. Encoder
        # settling can leave small cross-axis displacement; retain it in the fit.
        isolated = stage[np.abs(stage[:, 1 - axis]) <= 0.05 * np.abs(stage[:, axis]), axis]
        if not (np.any(isolated > 0) and np.any(isolated < 0)):
            raise ValueError("Measure positive and negative movement along each axis separately.")
    if np.linalg.matrix_rank(stage) != 2 or np.linalg.cond(stage) > condition_limit:
        raise ValueError("Stage observations do not constrain both axes reliably.")
    pixels = np.array([item["feature_delta_px"] for item in records])
    matrix = np.linalg.lstsq(stage, pixels, rcond=None)[0].T
    matrix = _matrix(matrix.tolist(), condition_limit)
    residual = _residual(matrix, records, limit)
    return {
        "matrix_px_per_rotation": matrix.tolist(),
        "observations": records,
        "max_residual_px": limit,
        "max_condition": condition_limit,
        "condition": float(np.linalg.cond(matrix)),
        **residual,
    }


def verify_mapping(fit, held_out, *, max_residual_px=2.0):
    """Check additional observations; reject IDs already used for fitting."""
    held_out = observations(held_out, minimum=2)
    if {item["id"] for item in held_out} & {item["id"] for item in fit["observations"]}:
        raise ValueError("Verification observations must be held out from fitting.")
    stage = np.array([item["stage_delta_rotations"] for item in held_out])
    if np.linalg.matrix_rank(stage) != 2:
        raise ValueError("Verification must independently exercise both stage axes.")
    limit = _threshold(max_residual_px)
    matrix = _matrix(fit["matrix_px_per_rotation"], fit["max_condition"])
    return {
        "observations": held_out,
        "max_residual_px": limit,
        **_residual(matrix, held_out, limit),
    }


def fit_offsets(pairs):
    """Measure repeated lens centering offsets relative to the same feature at 5x."""
    if not isinstance(pairs, list) or not 2 <= len(pairs) <= MAX_OBSERVATIONS:
        raise ValueError("Record 2 to 128 repeated lens-offset pairs.")
    clean = []
    for pair in pairs:
        if not isinstance(pair, dict) or set(pair) != {"base_5x_rotations", "lens_rotations"}:
            raise ValueError("Record the 5x and destination lens centering poses.")
        clean.append({key: vector(value) for key, value in pair.items()})
    offsets = np.array([np.subtract(p["lens_rotations"], p["base_5x_rotations"]) for p in clean])
    mean = offsets.mean(axis=0)
    distances = np.linalg.norm(offsets - mean, axis=1)
    return {
        "pairs": clean,
        "offset_rotations": mean.tolist(),
        "repeatability_rms_rotations": float(np.sqrt(np.mean(distances**2))),
        "repeatability_max_rotations": float(distances.max()),
    }


def stage_correction(matrix, feature_px, desired_px):
    """Return a predicted relative correction, not verified arrival or clearance."""
    return np.linalg.solve(
        _matrix(matrix), np.subtract(vector(desired_px), vector(feature_px))
    ).tolist()


def common_coordinate(stage_rotations, matrix, feature_px, desired_px, offset_rotations):
    return (
        np.array(vector(stage_rotations))
        + stage_correction(matrix, feature_px, desired_px)
        - vector(offset_rotations)
    ).tolist()
