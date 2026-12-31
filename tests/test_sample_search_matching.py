"""Synthetic image evidence tests; no camera or motion services are involved."""

import json

import cv2
import numpy as np
import pytest

from orchestrator.sample_search import matching
from orchestrator.sample_search.matching import (
    MAX_CANDIDATES,
    MAX_CORRESPONDENCES,
    MAX_FEATURES,
    MAX_WORK_EDGE,
    MAX_WORK_PIXELS,
    match_images,
)


def textured(seed=17, size=(240, 200)):
    rng = np.random.default_rng(seed)
    width, height = size
    image = np.full((height, width, 3), 35, dtype=np.uint8)
    for _ in range(95):
        center = tuple(int(value) for value in rng.integers([12, 12], [width - 12, height - 12]))
        radius = int(rng.integers(2, 10))
        color = tuple(int(value) for value in rng.integers(70, 240, size=3))
        cv2.circle(image, center, radius, color, int(rng.choice([-1, 1, 2])))
    for _ in range(25):
        points = rng.integers([8, 8], [width - 8, height - 8], size=(2, 2))
        color = tuple(int(value) for value in rng.integers(80, 240, size=3))
        cv2.line(image, tuple(points[0]), tuple(points[1]), color, 1, cv2.LINE_AA)
    return image


def assert_serializable(result):
    json.dumps(result, allow_nan=False)
    assert result["algorithm"]
    assert len(result["candidates"]) <= MAX_CANDIDATES
    scores = [candidate["confidence_score"] for candidate in result["candidates"]]
    assert scores == sorted(scores, reverse=True)
    for candidate in result["candidates"]:
        assert type(candidate["accepted"]) is bool
        assert 0 <= candidate["confidence_score"] <= 100
        assert 0 <= candidate["inlier_ratio"] <= 1
        assert candidate["inliers"] <= candidate["matches"]
        assert len(candidate["correspondences"]) <= MAX_CORRESPONDENCES


@pytest.mark.parametrize("angle,scale", [(23, 0.8), (-37, 1.3), (125, 1.0)])
def test_match_rotation_scale_and_brightness_in_raw_coordinates(angle, scale):
    reference = np.full((340, 420, 3), 35, dtype=np.uint8)
    reference[70:270, 90:330] = textured()
    anchor = [173, 182]
    roi = [90, 70, 240, 200]
    matrix = cv2.getRotationMatrix2D(tuple(anchor), angle, scale)
    matrix[:, 2] += [130, 65]
    test = cv2.warpAffine(reference, matrix, (660, 520), borderValue=(35, 35, 35))
    test = cv2.convertScaleAbs(test, alpha=0.7, beta=24)

    result = match_images(reference, test, anchor=anchor, roi=roi)

    assert result["status"] == "matched", result
    candidate = result["candidates"][0]
    assert candidate["anchor"] == pytest.approx(np.asarray(anchor) + [130, 65], abs=1.2)
    assert candidate["scale"] == pytest.approx(scale, abs=0.025)
    assert candidate["rotation_deg"] == pytest.approx(-angle, abs=1.0)
    corners = np.asarray([[90, 70], [330, 70], [330, 270], [90, 270]])
    assert np.asarray(candidate["polygon"]) == pytest.approx(
        corners @ matrix[:, :2].T + matrix[:, 2], abs=2
    )
    assert candidate["residual_px"] < 2
    for correspondence in candidate["correspondences"]:
        x, y = correspondence["reference"]
        assert 90 <= x < 330 and 70 <= y < 270
    assert_serializable(result)


def test_two_copies_return_separate_ambiguous_candidates():
    reference = textured()
    test = np.full((300, 650, 3), 35, dtype=np.uint8)
    test[40:240, 30:270] = reference
    test[60:260, 350:590] = cv2.convertScaleAbs(reference, alpha=0.85, beta=15)

    result = match_images(reference, test, anchor=[110, 90], roi=[0, 0, 240, 200])

    assert result["status"] == "ambiguous", result
    locations = sorted(candidate["anchor"] for candidate in result["candidates"])
    assert len(locations) == 2
    assert locations[0] == pytest.approx([140, 130], abs=1)
    assert locations[1] == pytest.approx([460, 150], abs=1)
    assert_serializable(result)


@pytest.mark.parametrize("limit", ["MAX_FITS", "MAX_CANDIDATES"])
def test_processing_limit_cannot_claim_a_unique_match(monkeypatch, limit):
    reference = textured()
    test = np.full((300, 650, 3), 35, dtype=np.uint8)
    test[40:240, 30:270] = reference
    test[60:260, 350:590] = reference
    monkeypatch.setattr(matching, limit, 1)

    result = match_images(reference, test, anchor=[110, 90], roi=[0, 0, 240, 200])

    assert result["status"] == "ambiguous", result
    assert result["diagnostics"]["search_limited"]
    assert len(result["candidates"]) == 1


def test_tiny_region_returns_no_match_without_native_feature_errors():
    image = textured()
    result = match_images(image, image, anchor=[100.1, 100.1], roi=[100, 100, 0.2, 0.2])
    assert result["status"] == "no_match"
    assert result["diagnostics"]["reference_features"] == 0


@pytest.mark.parametrize("seed", [1, 91, 148])
def test_unrelated_images_do_not_produce_a_candidate(seed):
    result = match_images(textured(17), textured(seed), anchor=[120, 100], roi=[0, 0, 240, 200])
    assert result["status"] == "no_match", result
    assert result["candidates"] == []
    assert_serializable(result)


@pytest.mark.parametrize("value", [0, 127, 255])
def test_blank_images_return_no_match(value):
    reference = np.full((200, 240, 3), value, dtype=np.uint8)
    result = match_images(reference, reference, anchor=[120, 100], roi=[0, 0, 240, 200])
    assert result["status"] == "no_match"
    assert result["diagnostics"]["reference_features"] == 0
    assert_serializable(result)


def test_features_outside_reference_roi_cannot_match():
    reference = np.full((220, 520, 3), 35, dtype=np.uint8)
    reference[10:210, 10:250] = textured(17)
    reference[10:210, 270:510] = textured(91)
    result = match_images(reference, textured(17), anchor=[380, 110], roi=[270, 10, 240, 200])
    assert result["status"] == "no_match", result


def test_a_small_shared_patch_does_not_establish_the_whole_target():
    reference = textured()
    test = np.full_like(reference, 35)
    test[20:70, 20:100] = reference[:50, :80]
    result = match_images(reference, test, anchor=[180, 150], roi=[0, 0, 240, 200])
    assert result["status"] == "no_match", result
    assert result["candidates"] == []


def test_exclusions_remove_reference_features_without_rebasing_coordinates():
    reference = textured()
    result = match_images(
        reference,
        reference.copy(),
        anchor=[180, 110],
        roi=[0, 0, 240, 200],
        exclusions=[[0, 0, 75, 200], [120, 20, 55, 55]],
    )
    assert result["status"] == "matched", result
    assert result["candidates"][0]["anchor"] == pytest.approx([180, 110], abs=0.5)
    for correspondence in result["candidates"][0]["correspondences"]:
        x, y = correspondence["reference"]
        assert x >= 75
        assert not (120 <= x < 175 and 20 <= y < 75)


def test_excluding_all_texture_cannot_match_it():
    reference = np.full((220, 520, 3), 35, dtype=np.uint8)
    reference[10:210, 270:510] = textured()
    result = match_images(
        reference,
        reference,
        anchor=[50, 100],
        roi=[0, 0, 520, 220],
        exclusions=[[250, 0, 270, 220]],
    )
    assert result["status"] == "no_match", result


def test_large_images_bound_work_and_keep_raw_pixel_outputs():
    reference = cv2.resize(textured(), (2400, 2000), interpolation=cv2.INTER_LINEAR)
    matrix = np.asarray([[1.0, 0, 240], [0, 1.0, 130]])
    test = cv2.warpAffine(reference, matrix, (2800, 2250), borderValue=(35, 35, 35))
    result = match_images(reference, test, anchor=[1100, 900], roi=[0, 0, 2400, 2000])
    assert result["status"] == "matched", result
    assert result["candidates"][0]["anchor"] == pytest.approx([1340, 1030], abs=3)
    for prefix in ("reference", "test"):
        size = result["diagnostics"][f"{prefix}_work_size"]
        assert max(size) <= MAX_WORK_EDGE
        assert size[0] * size[1] <= MAX_WORK_PIXELS
        assert result["diagnostics"][f"{prefix}_features"] <= MAX_FEATURES
    assert_serializable(result)


@pytest.mark.parametrize(
    "selection",
    [
        {"anchor": [240, 50]},
        {"anchor": [False, 50]},
        {"anchor": [float("nan"), 50]},
        {"anchor": np.asarray(4)},
        {"anchor": [10**1000, 50]},
        {"roi": [-1, 0, 100, 100]},
        {"roi": [0, 0, 0, 100]},
        {"roi": [0, 0, 241, 200]},
        {"exclusions": [[100, 80, 50, 50]]},
        {"exclusions": [[230, 180, 20, 20]]},
        {"exclusions": [[0, 0, 1, 1]] * 33},
    ],
)
def test_invalid_selections_are_rejected(selection):
    kwargs = {"anchor": [120, 100], "roi": [0, 0, 240, 200], **selection}
    image = textured()
    with pytest.raises(ValueError):
        match_images(image, image, **kwargs)


@pytest.mark.parametrize(
    "image",
    [
        None,
        np.zeros((0, 0, 3), np.uint8),
        np.zeros((30, 30), np.uint8),
        np.zeros((30, 30, 3), np.float32),
    ],
)
def test_invalid_images_are_rejected(image):
    with pytest.raises(ValueError):
        match_images(image, textured(), anchor=[120, 100], roi=[0, 0, 240, 200])


def test_oversized_image_is_rejected_before_feature_extraction():
    image = np.broadcast_to(np.uint8(0), (8000, 8000, 3))
    with pytest.raises(ValueError, match="48000000"):
        match_images(image, textured(), anchor=[120, 100], roi=[0, 0, 240, 200])


@pytest.mark.parametrize("flip", [False, True])
def test_mirrored_pictures_match_with_the_marked_point_and_saved_pixels(flip):
    texture = textured()
    reference = np.full((340, 420, 3), 35, dtype=np.uint8)
    reference[70:270, 90:330] = cv2.flip(texture, 1) if flip else texture
    seen = np.full((520, 660, 3), 35, dtype=np.uint8)
    seen[120:320, 200:440] = texture
    # The marked feature is 60 pixels from the left of the texture seen by the camera.
    anchor = [90 + (239 - 60 if flip else 60), 70 + 80]
    result = match_images(
        reference, seen, anchor=anchor, roi=[90, 70, 240, 200], exclusions=[[90, 70, 12, 200]]
    )
    assert_serializable(result)
    best = result["candidates"][0]
    assert result["status"] == "matched"
    assert result["mirrored"] is best["mirrored"] is flip
    assert best["anchor"] == pytest.approx([260, 200], abs=1)
    assert best["rotation_deg"] == pytest.approx(0, abs=0.5)
    for pair in best["correspondences"]:
        x = pair["reference"][0] - 90
        assert pair["test"][0] - 200 == pytest.approx(239 - x if flip else x, abs=3)
        assert pair["reference"][0] >= 101, "Exclusions stay on the saved picture."
