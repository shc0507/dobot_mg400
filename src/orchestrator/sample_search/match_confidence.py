"""Versioned geometric evidence quality, not a match probability."""

import math

CONFIDENCE_VERSION = "geometric-quality-v1"
DEFAULT_CONFIDENCE_THRESHOLD = 60.0
WEIGHTS = {"agreement": 0.35, "support": 0.20, "accuracy": 0.25, "spread": 0.20}


def confidence_threshold(value):
    """Accept a finite JSON number from 0 to 100, inclusive. Reject booleans."""
    try:
        valid = type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 100
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError("Confidence threshold must be a finite number from 0 to 100.")
    return float(value)


def score_candidate(candidate):
    """Score an eligible fit with four bounded factors. Preserve full precision.

    Agreement uses the consistent-match fraction. Support reaches 100 at 20
    independent inliers. Accuracy uses normalized squared reprojection error.
    Spread reaches 100 at 20% ROI coverage, 50% span on each axis, and a 0.20
    minor/major singular-value ratio. Geometry eligibility remains separate.
    """
    values = {
        "agreement": candidate["inlier_ratio"],
        "support": candidate["inliers"] / 20,
        "accuracy": 1 - (candidate["residual_px"] / candidate["reprojection_threshold_px"]) ** 2,
        "spread": min(
            candidate["reference_coverage"] / 0.20,
            min(candidate["reference_spread"]) / 0.50,
            candidate["reference_shape_ratio"] / 0.20,
        ),
    }
    factors = {
        name: {"score": float(100 * max(0.0, min(1.0, value))), "weight": WEIGHTS[name]}
        for name, value in values.items()
    }
    return {
        "confidence_score": sum(value["score"] * value["weight"] for value in factors.values()),
        "confidence_factors": factors,
    }
