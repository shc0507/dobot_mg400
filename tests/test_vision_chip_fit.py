"""Chip edge fit in a wrist camera frame, on a rendered frame of a known chip."""

import math

import numpy as np
import pytest

from vision import chip_fit, wrist_camera

LOOK = (-39.0, -236.0, 163.8, -25.2)
TOP = 22.51


def render(model, centre, yaw, width, length):
    """A bright frame with 1 dark chip on the plane TOP, seen from LOOK."""
    image = np.full((2160, 3840, 3), 210, np.uint8)
    corners = [(sx * (length / 2 + 2), sy * (width / 2 + 2)) for sx in (-1, 1) for sy in (-1, 1)]
    a = math.radians(yaw)
    u, n = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
    points = [np.asarray(centre) + s * u + t * n for s, t in corners]
    px = wrist_camera.surface_pixels(model, np.array(points), LOOK, TOP)
    x0, y0 = np.floor(px.min(0)).astype(int)
    x1, y1 = np.ceil(px.max(0)).astype(int)
    xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    pixels = np.column_stack([xs.ravel(), ys.ravel()]).astype(float)
    plane = wrist_camera.surface_points(model, pixels, LOOK, TOP) - np.asarray(centre)
    inside = (np.abs(plane @ u) <= length / 2) & (np.abs(plane @ n) <= width / 2)
    image[ys.ravel()[inside], xs.ravel()[inside]] = 40
    return image


def test_fit_finds_centre_size_and_yaw():
    model = wrist_camera.load()
    centre, yaw = (-30.0, -250.0), 12.0
    image = render(model, centre, yaw, 3.4, 12.9)
    found = chip_fit.fit(
        model, image, LOOK, TOP, (centre[0] + 0.6, centre[1] - 0.4), yaw - 4.0, 9.5, 4.7
    )
    assert found["centre"] == pytest.approx(centre, abs=0.08)
    assert found["size"] == pytest.approx([3.4, 12.9], abs=0.15)
    assert found["yaw_deg"] == pytest.approx(yaw, abs=0.3)


def test_fit_reports_a_chip_far_from_the_window_axis():
    model = wrist_camera.load()
    image = render(model, (-30.0, -250.0), 60.0, 3.4, 12.9)
    assert "error" in chip_fit.fit(model, image, LOOK, TOP, (-30.0, -250.0), 0.0, 9.5, 9.5)


def test_fit_returns_none_on_an_empty_frame():
    model = wrist_camera.load()
    image = np.full((2160, 3840, 3), 210, np.uint8)
    assert chip_fit.fit(model, image, LOOK, TOP, (-30.0, -250.0), 0.0) is None
