"""The linked grid stays inside the measured parent frame after encoder rounding."""

import numpy as np
import pytest

from orchestrator.sample_search.scan_refinement import footprint_plan


@pytest.fixture(params=["20x", "50x"])
def objective(request):
    return request.param


def planning_inputs(objective="20x"):
    corners = [(1.0, 2.0), (1.4, 2.1), (1.6, 2.5), (1.2, 2.4)]
    parent = {
        "objective": "5x" if objective == "20x" else "20x",
        "status": "completed",
        "reference_scope": "search_images",
        "grid": {"remaining": 0},
        "winning_view": {"footprint_rotations": [dict(zip(("x", "y"), p)) for p in corners]},
    }
    profile = {
        "bindings": {"width": 2592, "height": 1944},
        "lenses": {objective: {"fit": {"matrix_px_per_rotation": [[-4000, 300], [400, 4500]]}}},
    }
    limits = {"x": [0, 8], "y": [0, 7]}
    return parent, profile, limits


def test_refinement_grid_preserves_sheared_footprint_and_bounded_pixel_spacing(objective):
    parent, profile, limits = planning_inputs(objective)
    grid = footprint_plan(parent, profile, limits, step_px=230, objective=objective)
    polygon = np.array([[p[axis] for axis in ("x", "y")] for p in grid["polygon"]])
    basis = np.column_stack((polygon[1] - polygon[0], polygon[3] - polygon[0]))
    positions = np.array([[p[axis] for axis in ("x", "y")] for p in grid["points"]])
    coordinates = np.linalg.solve(basis, (positions - polygon[0]).T)
    assert np.all(coordinates >= 0) and np.all(coordinates <= 1)
    assert np.allclose(positions * 4096, np.round(positions * 4096))
    deltas = np.diff(positions, axis=0)
    distances = np.linalg.norm(np.asarray(grid["mapping"]) @ deltas.T, axis=0)
    assert distances.max() <= 230
    assert grid["total"] == grid["rows"] * grid["columns"] == len(positions)
    assert grid["polygon"] == parent["winning_view"]["footprint_rotations"]


def test_refinement_rejects_outside_native_bounds_without_clipping(objective):
    parent, profile, limits = planning_inputs(objective)
    limits["x"][1] = 1.5
    with pytest.raises(ValueError, match="exceeds current X stage limits"):
        footprint_plan(parent, profile, limits, step_px=230, objective=objective)


def test_refinement_checks_field_budget_before_allocation(monkeypatch, objective):
    parent, profile, limits = planning_inputs(objective)

    def forbidden(*args, **kwargs):
        raise AssertionError("The rejected grid must not allocate point arrays")

    monkeypatch.setattr(np, "linspace", forbidden)
    with pytest.raises(ValueError, match="limit is 10000"):
        footprint_plan(parent, profile, limits, step_px=4, objective=objective)


def test_refinement_rejects_invalid_parent_polygon_and_unrepresentable_spacing(objective):
    parent, profile, limits = planning_inputs(objective)
    parent["winning_view"]["footprint_rotations"][2]["x"] += 0.1
    with pytest.raises(ValueError, match="parallelogram"):
        footprint_plan(parent, profile, limits, step_px=230, objective=objective)
    parent, profile, limits = planning_inputs(objective)
    with pytest.raises(ValueError, match="below encoder resolution"):
        footprint_plan(parent, profile, limits, step_px=1, objective=objective)
