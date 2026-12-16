"""Calibrated search legs bound native sequential travel, not only image endpoints."""

import json

import numpy as np
import pytest

from orchestrator.sample_search.scan_motion import next_leg, validate_step


@pytest.mark.parametrize("matrix", [[[-600, 800], [800, 600]], [[1000, 990], [0, 100]]])
def test_long_jump_reaches_absolute_target_through_bounded_measured_legs(matrix):
    current = {"x": 1.0, "y": 5.0, "insert": 12.0}
    target = {"x": 3.0, "y": 2.0}
    weights = np.linalg.norm(matrix, axis=0)
    count = 0
    while True:
        leg = next_leg(current, target, matrix)
        next_position = leg["target_rotations"]
        delta = np.array([next_position[a] - current[a] for a in ("x", "y")])
        assert float(weights @ np.abs(delta)) == pytest.approx(leg["path_px"])
        assert 0 < leg["path_px"] <= 200 + 1e-8
        assert 0 < leg["fraction"] <= 1
        assert next_position["x"] >= current["x"]
        assert next_position["y"] <= current["y"]
        assert set(next_position) == {"x", "y"}, "Insert must not be a movement target."
        assert all(value * 4096 == round(value * 4096) for value in next_position.values())
        json.dumps(leg, allow_nan=False)
        current = {**current, **next_position}
        count += 1
        assert count < 100
        if leg["reaches_target"]:
            break
    assert count > 1 and leg["remaining_px"] == 0
    assert leg["target_rotations"] == target
    assert current["insert"] == 12


def test_cross_axis_cancellation_cannot_hide_large_sequential_travel():
    matrix = [[1000, 990], [0, 100]]
    current, target = {"x": 1.0, "y": 2.0}, {"x": 2.0, "y": 1.0}
    assert np.linalg.norm(np.array(matrix) @ [1, -1]) < 200
    leg = next_leg(current, target, matrix)
    assert not leg["reaches_target"]
    assert leg["path_px"] <= 200 and leg["remaining_px"] > 1000


def test_rounding_cannot_exceed_requested_pixel_bound():
    matrix = [[6000, 2000], [-1000, 5000]]
    current, target = {"x": 1.12345, "y": 2.54321}, {"x": 2.1, "y": 3.2}
    leg = next_leg(current, target, matrix, step_px=17)
    weights = np.linalg.norm(matrix, axis=0)
    distance = sum(
        weights[i] * abs(leg["target_rotations"][a] - current[a]) for i, a in enumerate(("x", "y"))
    )
    assert distance <= 17 + 1e-8


def test_small_step_advances_one_native_axis_when_both_fractional_counts_would_round_away():
    matrix = [[2457.6, 0], [0, 2457.6]]
    start, target = {"x": 0.0, "y": 0.0}, {"x": 1 / 4096, "y": 1 / 4096}
    first = next_leg(start, target, matrix, step_px=1)
    assert first["target_rotations"] == {"x": 0.0, "y": 1 / 4096}
    assert not first["reaches_target"] and first["path_px"] == pytest.approx(0.6)
    final = next_leg(first["target_rotations"], target, matrix, step_px=1)
    assert final["reaches_target"] and final["target_rotations"] == target


def test_step_below_encoder_resolution_fails_without_unchanged_retry_target():
    with pytest.raises(ValueError, match="below encoder resolution"):
        next_leg({"x": 0.0, "y": 0.0}, {"x": 1.0, "y": 1.0}, [[5000, 0], [0, 5000]], step_px=1)


def test_already_reached_target_has_no_movement():
    position = {"x": 1.0, "y": 2.0}
    leg = next_leg(position, position, [[1000, 0], [0, -1000]])
    assert leg["reaches_target"] and leg["path_px"] == leg["remaining_px"] == 0
    assert leg["fraction"] == 1


@pytest.mark.parametrize("step", [True, 0, -1, 1.5, 2001, float("nan")])
def test_invalid_step_is_rejected(step):
    with pytest.raises(ValueError, match="Scan step"):
        next_leg({"x": 1.0, "y": 2.0}, {"x": 2.0, "y": 3.0}, [[1000, 0], [0, 1000]], step_px=step)


@pytest.mark.parametrize("matrix", [[[1, 1], [1, 1]], [[float("inf"), 0], [0, 1000]]])
def test_invalid_mapping_is_rejected(matrix):
    with pytest.raises(ValueError):
        next_leg({"x": 1.0, "y": 2.0}, {"x": 2.0, "y": 3.0}, matrix)


@pytest.mark.parametrize("dimensions", [None, [], [640, 0], [True, 480], [640.0, 480]])
def test_invalid_raw_geometry_cannot_authorize_a_step(dimensions):
    with pytest.raises(ValueError, match="raw image width and height"):
        validate_step(200, dimensions)
