"""Confidence is configurable image evidence, not physical identity or probability."""

import copy
import math

import numpy as np
import pytest
from test_sample_search_matching import assert_serializable, textured

from orchestrator.sample_search import matching
from orchestrator.sample_search.match_confidence import (
    CONFIDENCE_VERSION,
    DEFAULT_CONFIDENCE_THRESHOLD,
    confidence_threshold,
    score_candidate,
)


def metrics():
    return {
        "inliers": 9,
        "inlier_ratio": 9 / 26,
        "residual_px": 2.109851746660279,
        "reprojection_threshold_px": 6.151898734177215,
        "reference_coverage": 0.20938832353988587,
        "reference_spread": [0.7240565650568075, 0.5503966253908608],
        "reference_shape_ratio": 0.727366953507549,
    }


def synthetic_fit():
    # Nine distinct landmarks cover both axes; seventeen conflicting pairs are
    # inside the same candidate area. No image asset or live equipment is used.
    source = np.asarray([(x, y) for x in (10, 46, 82) for y in (10, 37.5, 65)], dtype=float)
    noise = np.asarray([(2.1, 0), (-2.1, 0), (0, 2.1)] * 3)
    outliers = np.asarray([(20 + i * 3, 20 + i * 2) for i in range(17)], dtype=float)
    target = np.vstack([source + noise + [5, 4], outliers])
    source = np.vstack([source, outliers[::-1]])
    return matching._candidate(
        source,
        target,
        np.asarray([[1, 0, 5], [0, 1, 4]], dtype=float),
        np.asarray([True] * 9 + [False] * 17),
        np.asarray([0, 0, 100, 100]),
        np.asarray([50, 40]),
        np.asarray([200, 200]),
        6.15,
    )


def test_distributed_low_agreement_fit_remains_available_for_confidence_decision():
    candidate = synthetic_fit()
    assert candidate is not None
    assert candidate["inliers"] == 9 and candidate["matches"] == 26
    assert candidate["inlier_ratio"] < 0.4
    assert candidate["residual_px"] < candidate["reprojection_threshold_px"]
    assert 60 < candidate["confidence_score"] < 65
    assert "accepted" not in candidate, "Geometry fitting must not apply a request threshold"


def test_diagnostic_pattern_has_transparent_versioned_nonprobability_quality():
    result = score_candidate(metrics())
    factors = result["confidence_factors"]
    assert CONFIDENCE_VERSION == "geometric-quality-v1"
    assert DEFAULT_CONFIDENCE_THRESHOLD == 60
    assert factors["agreement"]["score"] == pytest.approx(100 * 9 / 26)
    assert factors["support"]["score"] == 45
    assert factors["accuracy"]["score"] == pytest.approx(88.238, abs=0.01)
    assert factors["spread"]["score"] == 100
    assert sum(value["weight"] for value in factors.values()) == pytest.approx(1)
    assert result["confidence_score"] == pytest.approx(63.175, abs=0.01)


@pytest.mark.parametrize(
    "better",
    [
        {"inlier_ratio": 0.8},
        {"inliers": 15},
        {"residual_px": 1},
        {"reference_coverage": 0.20},
        {"reference_spread": [0.5, 0.5]},
        {"reference_shape_ratio": 0.20},
    ],
)
def test_more_geometric_evidence_cannot_reduce_confidence(better):
    value = metrics()
    value.update(reference_coverage=0.1, reference_spread=[0.3, 0.3], reference_shape_ratio=0.1)
    improved = {**value, **better}
    assert (
        score_candidate(improved)["confidence_score"] >= score_candidate(value)["confidence_score"]
    )


@pytest.mark.parametrize(
    "limited,improved",
    [
        ({"reference_coverage": 0.1}, {"reference_coverage": 0.2}),
        ({"reference_spread": [0.3, 0.3]}, {"reference_spread": [0.5, 0.5]}),
        ({"reference_shape_ratio": 0.1}, {"reference_shape_ratio": 0.2}),
    ],
)
def test_improving_limiting_spatial_evidence_increases_quality(limited, improved):
    value = {**metrics(), **limited}
    assert (
        score_candidate({**value, **improved})["confidence_score"]
        > score_candidate(value)["confidence_score"]
    )


def test_quality_factors_are_bounded_and_more_support_saturates():
    value = metrics()
    value.update(inlier_ratio=1, inliers=20, residual_px=0)
    maximum = score_candidate(value)
    assert maximum["confidence_score"] == 100
    assert score_candidate({**value, "inliers": 200}) == maximum
    for factor in score_candidate(metrics())["confidence_factors"].values():
        assert 0 <= factor["score"] <= 100 and 0 < factor["weight"] <= 1


@pytest.mark.parametrize("value", [0, 0.1, 60, 100])
def test_threshold_accepts_inclusive_numeric_range(value):
    assert confidence_threshold(value) == value


@pytest.mark.parametrize(
    "value", [True, False, None, "60", [], -0.01, 100.01, float("nan"), float("inf"), 10**1000]
)
def test_invalid_threshold_is_rejected_before_image_processing(value):
    with pytest.raises(ValueError, match="Confidence threshold"):
        matching.match_images(
            None, None, anchor=[0, 0], roi=[0, 0, 1, 1], confidence_threshold=value
        )


def test_threshold_only_changes_acceptance_without_rounding_or_removing_evidence(monkeypatch):
    image = textured()
    candidate = synthetic_fit()
    monkeypatch.setattr(
        matching, "_fit_candidates", lambda *args: ([copy.deepcopy(candidate)], 1, False)
    )
    score = candidate["confidence_score"]
    low = matching.match_images(
        image, image, anchor=[120, 100], roi=[0, 0, 240, 200], confidence_threshold=60
    )
    exact = matching.match_images(
        image, image, anchor=[120, 100], roi=[0, 0, 240, 200], confidence_threshold=score
    )
    high = matching.match_images(
        image,
        image,
        anchor=[120, 100],
        roi=[0, 0, 240, 200],
        confidence_threshold=math.nextafter(score, math.inf),
    )
    assert low["status"] == exact["status"] == "matched"
    assert high["status"] == "low_confidence"
    assert low["confidence_version"] == high["confidence_version"] == CONFIDENCE_VERSION
    assert low["candidates"][0]["accepted"] and not high["candidates"][0]["accepted"]
    for result in (low, exact, high):
        row = result["candidates"][0]
        assert row.pop("mirrored") is False
        assert {key: value for key, value in row.items() if key != "accepted"} == candidate
        row["mirrored"] = False
        assert_serializable(result)
    assert low["diagnostics"] == exact["diagnostics"] == high["diagnostics"]


@pytest.mark.parametrize(
    "scores,threshold,limited,status,accepted",
    [
        ([80, 50], 60, False, "matched", 1),
        ([80, 70], 60, False, "ambiguous", 2),
        ([80, 50], 90, False, "low_confidence", 0),
        ([80, 50], 60, True, "ambiguous", 1),
        ([80, 50], 90, True, "low_confidence", 0),
    ],
)
def test_accepted_count_defines_status_without_discarding_other_candidates(
    monkeypatch, scores, threshold, limited, status, accepted
):
    image = textured()
    candidates = [{**synthetic_fit(), "confidence_score": score} for score in scores]
    monkeypatch.setattr(matching, "_fit_candidates", lambda *args: (candidates, 1, limited))
    result = matching.match_images(
        image, image, anchor=[120, 100], roi=[0, 0, 240, 200], confidence_threshold=threshold
    )
    assert result["status"] == status
    assert len(result["candidates"]) == len(scores)
    assert sum(candidate["accepted"] for candidate in result["candidates"]) == accepted


def test_zero_threshold_cannot_create_a_match_without_geometric_evidence():
    image = np.full((200, 240, 3), 127, np.uint8)
    result = matching.match_images(
        image, image, anchor=[120, 100], roi=[0, 0, 240, 200], confidence_threshold=0
    )
    assert result["status"] == "no_match" and result["candidates"] == []
    assert result["confidence_threshold"] == 0
    assert result["confidence_version"] == CONFIDENCE_VERSION


def test_zero_threshold_keeps_partial_patch_geometry_unmatched():
    reference = textured()
    test = np.full_like(reference, 35)
    test[20:70, 20:100] = reference[:50, :80]
    result = matching.match_images(
        reference,
        test,
        anchor=[180, 150],
        roi=[0, 0, 240, 200],
        confidence_threshold=0,
    )
    assert result["status"] == "no_match" and result["candidates"] == []
