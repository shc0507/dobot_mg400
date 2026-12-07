"""Image-only visibility cannot establish a semantic window boundary."""

import json

import cv2
import numpy as np
import pytest

from orchestrator.sample_search.scan_visibility import analyze_visibility


def analyze(tmp_path, image, *, seed=False):
    path = tmp_path / "view.png"
    assert cv2.imwrite(str(path), image)
    h, w = image.shape[:2]
    return analyze_visibility(path, {"width": w, "height": h}, seed=seed)


def texture(shape=(480, 640)):
    return np.random.default_rng(45).integers(80, 190, shape, dtype=np.uint8)


@pytest.mark.parametrize("value", [0, 120, 255])
def test_uniform_frame_is_uncertain_not_outside(tmp_path, value):
    result = analyze(tmp_path, np.full((480, 640), value, dtype=np.uint8), seed=True)
    assert result["classification"] == "uncertain"
    assert result["focus_roi"] is None
    assert result["usable"] is False
    assert result["boundaries"] == []


def test_operator_seed_and_later_texture_have_different_evidence(tmp_path):
    image = texture()
    start = analyze(tmp_path, image, seed=True)
    later = analyze(tmp_path, image)
    assert start["classification"] == "opening"
    assert later["classification"] == "uncertain"
    assert later["usable"] is True
    assert later["evidence"] == "inferred"
    assert set(later["focus_roi"]) == {"x", "y", "width", "height"}
    json.dumps(later, allow_nan=False)


def test_dark_border_and_chip_edge_are_only_possible_rims(tmp_path):
    image = texture()
    image[:, 480:] = 15
    result = analyze(tmp_path, image, seed=True)
    assert result["classification"] == "rim_candidate"
    assert result["boundaries"]
    assert all(b["evidence"] == "inferred_rim" for b in result["boundaries"])
    roi = result["focus_roi"]
    assert roi and roi["x"] + roi["width"] < 0.75
    assert "uncertain" in result["message"]


def test_small_bright_features_do_not_define_window_boundary(tmp_path):
    image = texture()
    for y in range(50, 450, 80):
        image[y : y + 25, 300:325] = 255
    result = analyze(tmp_path, image)
    assert not result["boundaries"]
    assert result["classification"] == "uncertain"


def test_analysis_and_roi_are_bounded_for_full_resolution(tmp_path):
    result = analyze(tmp_path, texture((1944, 2592)), seed=True)
    assert max(result["quality"]["thumbnail_dimensions"]) <= 512
    roi = result["focus_roi"]
    assert roi is not None
    assert 0 <= roi["x"] < roi["x"] + roi["width"] <= 1
    assert 0 <= roi["y"] < roi["y"] + roi["height"] <= 1


def test_mismatched_or_oversized_dimensions_refuse_image(tmp_path):
    path = tmp_path / "view.png"
    assert cv2.imwrite(str(path), texture())
    for dimensions in (
        {"width": 10, "height": 10},
        {"width": 640, "height": 400},
        {"width": 10000, "height": 10000},
    ):
        with pytest.raises(ValueError):
            analyze_visibility(path, dimensions)


@pytest.mark.parametrize("radius", [(600, 600), (550, 320)])
@pytest.mark.parametrize("orientation", [0, 1, 2, 3])
def test_partial_circular_and_oval_rims_use_observed_curves(tmp_path, radius, orientation):
    yy, xx = np.indices((480, 640))
    inside = ((xx + 100) / radius[0]) ** 2 + ((yy - 240) / radius[1]) ** 2 < 1
    image = np.where(inside, texture(), 15).astype(np.uint8)
    image, inside = np.rot90(image, orientation), np.rot90(inside, orientation)
    result = analyze(tmp_path, image, seed=True)
    assert result["classification"] == "rim_candidate"
    assert result["shape_hint"] == "circular_or_oval"
    curves = [b for b in result["boundaries"] if b.get("polyline_px")]
    assert curves and all(b["source"] == "curved_border_band" for b in curves)
    assert all(b["prunable"] is False for b in result["boundaries"])
    assert all(len(b["polyline_px"]) <= 17 for b in curves)
    roi = result["focus_roi"]
    assert roi
    height, width = image.shape
    x, y = int(roi["x"] * width), int(roi["y"] * height)
    rw, rh = int(roi["width"] * width), int(roi["height"] * height)
    assert inside[y : y + rh, x : x + rw].all()
    assert "ellipse" not in result and "circle" not in result


def test_shallow_rim_band_cannot_authorize_linear_extrapolation(tmp_path):
    image = texture()
    image[:, 480:] = 15
    result = analyze(tmp_path, image, seed=True)
    assert result["boundaries"]
    assert all(b["prunable"] is False for b in result["boundaries"])
