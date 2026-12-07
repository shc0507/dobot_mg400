"""Broad border contrast can guide search without proving a physical boundary."""

import json

import cv2
import numpy as np
import pytest

from orchestrator.sample_search.scan_visibility import analyze_visibility


def analyze(tmp_path, image):
    path = tmp_path / "edge.png"
    assert cv2.imwrite(str(path), image)
    height, width = image.shape[:2]
    return analyze_visibility(path, {"width": width, "height": height})


def image_with_band(kind, *, textured=True):
    yy, xx = np.indices((480, 640))
    if kind == "straight":
        dark = xx < 210
    elif kind == "slanted":
        dark = xx < 130 + 0.35 * yy
    else:
        dark = ((xx - 650) / 530) ** 2 + ((yy - 240) / 600) ** 2 >= 1
    bright = np.full(xx.shape, 185, dtype=np.uint8)
    if textured:
        bright = np.random.default_rng(45).integers(150, 220, xx.shape, dtype=np.uint8)
    # Brown/pink-looking exterior can have an ordinary, non-black luminance.
    return np.where(dark, 95, bright).astype(np.uint8), dark


@pytest.mark.parametrize("kind", ["straight", "slanted", "curved"])
@pytest.mark.parametrize("orientation", [0, 1, 2, 3])
def test_broad_relative_dark_band_on_each_side(tmp_path, kind, orientation):
    image, dark = image_with_band(kind)
    image, dark = np.rot90(image, orientation), np.rot90(dark, orientation)
    result = analyze(tmp_path, image)
    edge = result["edge"]
    assert edge and edge["detected"]
    expected = [(-1, 0), (0, 1), (1, 0), (0, -1)][orientation]
    assert np.dot(edge["normal_px"], expected) > 0.9
    assert np.linalg.norm(edge["normal_px"]) == pytest.approx(1)
    assert edge["dark_fraction"] == pytest.approx(dark.mean(), abs=0.025)
    assert edge["contrast"] > 25
    assert edge["evidence"] == "inferred_exterior" and not edge["prunable"]
    assert edge["border_sides"]
    assert 2 <= len(edge["boundary_px"]) <= 25
    assert all(0 <= x < image.shape[1] and 0 <= y < image.shape[0] for x, y in edge["boundary_px"])
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("textured", [False, True])
def test_edge_evidence_does_not_depend_on_usable_focus_texture(tmp_path, textured):
    image, _ = image_with_band("straight", textured=textured)
    result = analyze(tmp_path, image)
    assert result["edge"] is not None
    assert result["usable"] is textured


@pytest.mark.parametrize("value", [0, 95, 185, 255])
def test_uniform_dark_or_bright_frame_has_no_edge(tmp_path, value):
    result = analyze(tmp_path, np.full((480, 640), value, dtype=np.uint8))
    assert result["edge"] is None


@pytest.mark.parametrize("kind", ["central", "small_border", "thin_border", "weak", "gradient"])
def test_marks_and_illumination_do_not_define_an_edge(tmp_path, kind):
    image = np.full((480, 640), 180, dtype=np.uint8)
    if kind == "central":
        image[75:405, 200:440] = 55
    elif kind == "small_border":
        image[180:240, :170] = 55
    elif kind == "thin_border":
        image[:, :25] = 55
    elif kind == "weak":
        image[:, :250] = 165
    else:
        image[:] = np.linspace(70, 200, 640).astype(np.uint8)
    assert analyze(tmp_path, image)["edge"] is None


def test_surrounding_dark_ring_does_not_invent_one_direction(tmp_path):
    yy, xx = np.indices((480, 640))
    inside = ((xx - 319.5) / 240) ** 2 + ((yy - 239.5) / 170) ** 2 < 1
    image = np.where(inside, 185, 80).astype(np.uint8)
    assert analyze(tmp_path, image)["edge"] is None


def test_raw_boundary_coordinates_scale_with_full_resolution(tmp_path):
    small, _ = image_with_band("straight")
    image = cv2.resize(small, (2560, 1920), interpolation=cv2.INTER_NEAREST)
    result = analyze(tmp_path, image)
    edge = result["edge"]
    assert edge
    assert max(result["quality"]["thumbnail_dimensions"]) <= 512
    assert np.median(np.array(edge["boundary_px"])[:, 0]) == pytest.approx(840, abs=10)
    assert np.ptp(np.array(edge["boundary_px"])[:, 1]) > 1600


def test_colored_exterior_is_detected_by_relative_luminance(tmp_path):
    image = np.empty((480, 640, 3), dtype=np.uint8)
    image[:] = [210, 170, 225]
    image[:, :210] = [95, 80, 135]
    result = analyze(tmp_path, image)
    assert result["edge"] and result["edge"]["normal_px"][0] < -0.95


def test_bright_exposure_keeps_relative_border_detection_separate_from_quality(tmp_path):
    image = np.full((480, 640), 254, dtype=np.uint8)
    image[:, :400] = 212
    result = analyze(tmp_path, image)
    assert result["edge"] and result["edge"]["dark_fraction"] > 0.6
    assert result["edge"]["normal_px"][0] < -0.95
    assert not result["usable"]


@pytest.mark.parametrize("kind", ["straight", "slanted", "curved"])
@pytest.mark.parametrize("orientation", [0, 1, 2, 3])
@pytest.mark.parametrize("sigma", [12, 16])
def test_localized_blurred_edge_is_supported_at_a_bounded_wider_scale(
    tmp_path, kind, orientation, sigma
):
    yy, xx = np.indices((384, 512))
    if kind == "straight":
        dark = xx < 180
    elif kind == "slanted":
        dark = xx < 120 + 0.3 * yy
    else:
        dark = ((xx - 520) / 425) ** 2 + ((yy - 192) / 480) ** 2 >= 1
    image = cv2.GaussianBlur(np.where(dark, 100, 245).astype(np.uint8), (0, 0), sigma)
    image = np.rot90(image, orientation)
    edge = analyze(tmp_path, image)["edge"]
    assert edge and edge["detected"]
    assert edge["local_contrast"] < max(10, edge["contrast"] * 0.3)
    evidence = edge["transition"]
    assert evidence["method"] == "bounded_multiscale_contrast"
    assert evidence["radius_thumbnail_px"] == round(min(image.shape) * 0.08)
    assert evidence["fraction_of_global_contrast"] >= 0.60
    expected = [(-1, 0), (0, 1), (1, 0), (0, -1)][orientation]
    assert np.dot(edge["normal_px"], expected) > 0.9
    assert edge["evidence"] == "inferred_exterior" and not edge["prunable"]


@pytest.mark.parametrize("orientation", [0, 1, 2, 3])
def test_blurred_saturated_view_retains_direction_without_claiming_image_usable(
    tmp_path, orientation
):
    yy, xx = np.indices((480, 640))
    dark = yy >= 155 + 10 * np.sin(xx / 85)
    image = cv2.GaussianBlur(np.where(dark, 105, 250).astype(np.uint8), (0, 0), 18)
    result = analyze(tmp_path, np.rot90(image, orientation))
    expected = [(0, 1), (1, 0), (0, -1), (-1, 0)][orientation]
    assert result["edge"] and np.dot(result["edge"]["normal_px"], expected) > 0.95
    assert result["edge"]["dark_fraction"] > 0.6
    assert result["edge"]["transition"]["fraction_of_global_contrast"] >= 0.6
    assert not result["usable"]


@pytest.mark.parametrize(
    "kind", ["linear", "diagonal", "quadratic", "sigmoid", "vignette", "offcenter_vignette"]
)
@pytest.mark.parametrize("orientation", [0, 1, 2, 3])
def test_wide_illumination_changes_do_not_supply_localized_edge_evidence(
    tmp_path, kind, orientation
):
    yy, xx = np.indices((384, 512), dtype=float)
    x, y = xx / 511, yy / 383
    if kind == "linear":
        values = x
    elif kind == "diagonal":
        values = (x + y) / 2
    elif kind == "quadratic":
        values = x * x
    elif kind == "sigmoid":
        values = 1 / (1 + np.exp(-(x - 0.5) / 0.1))
    else:
        cx, cy = (0.5, 0.5) if kind == "vignette" else (-0.15, 0.3)
        values = np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / 0.5)
    image = (70 + 175 * values).astype(np.uint8)
    assert analyze(tmp_path, np.rot90(image, orientation))["edge"] is None


@pytest.mark.parametrize("kind", ["thin_border", "internal", "surrounding_ring"])
def test_blur_does_not_promote_marks_or_a_directionless_ring_to_an_edge(tmp_path, kind):
    yy, xx = np.indices((384, 512))
    dark = (
        xx < 20
        if kind == "thin_border"
        else (np.abs(xx - 256) < 100) & (np.abs(yy - 192) < 135)
        if kind == "internal"
        else ((xx - 255.5) / 180) ** 2 + ((yy - 191.5) / 130) ** 2 >= 1
    )
    image = cv2.GaussianBlur(np.where(dark, 100, 245).astype(np.uint8), (0, 0), 16)
    assert analyze(tmp_path, image)["edge"] is None
