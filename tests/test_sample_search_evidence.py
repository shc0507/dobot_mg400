"""New calibration selections cannot refresh historical image evidence."""

import copy

import numpy as np
import pytest

from orchestrator.sample_search.calibration_profiles import (
    calculate_profile,
    new_calibration,
    set_points,
)
from orchestrator.sample_search.records import compatibility


def observation(objective="20x"):
    return {
        "id": "captured-frame",
        "objective": objective,
        "image_space": "raw",
        "width": 640,
        "height": 480,
        "position_rotations": {"x": 10, "y": -4, "insert": 3},
        "bindings": {
            "stage_instance": "stage-1",
            "stage_reference_revision": 2,
            "microscope_instance": "microscope-1",
            "camera_session": "camera-1",
            "width": 640,
            "height": 480,
            "image_space": "raw",
            "turret_profile_id": "turret-1",
            "turret_profile_revision": "revision-1",
            "camera_settings": {"crop": None, "binning": None},
        },
    }


def xy_profile(objective="20x", matrix=None, residual=0):
    matrix = np.array(matrix if matrix is not None else [[-100, 20], [30, 200]])
    source = observation(objective)
    profile = new_calibration(
        "xy", bindings=source["bindings"] | {"insert_rotations": 3}, objective=objective
    )
    points = [
        {
            "id": f"point-{i}",
            "observation_id": f"frame-{i}",
            "captured_at": 1700000000 + i,
            "position_rotations": {"x": 5 + x, "y": 7 + y, "insert": 3},
            "pixel": (np.array([320, 240]) + matrix @ [x, y]).tolist(),
            "width": 640,
            "height": 480,
        }
        for i, (x, y) in enumerate([(0, 0), (0.1, 0), (0.02, 0.1), (-0.1, -0.03), (0.1, 0.12)])
    ]
    points[-1]["pixel"][0] += residual
    return calculate_profile(set_points(profile, objective, points), objective)


def captured_setup():
    observed = observation("5x") | {"captured_at": 1700000000.0}
    stage = {
        "instance": "stage-1",
        "reference_revision": 2,
        "connected": True,
        "motors": [
            {
                "id": name,
                "position_rotations": observed["position_rotations"][axis],
                "telemetry_fresh": True,
                "encoder": "ok",
                "fault": None,
            }
            for name, axis in (("top", "x"), ("bottom", "y"), ("insert", "insert"))
        ],
    }
    microscope = {
        "instance": "microscope-1",
        "camera_session": "camera-1",
        "turret_profile": {"id": "turret-1", "digest": "revision-1", "ready": True},
    }
    return observed, stage, microscope, xy_profile("5x")


@pytest.mark.parametrize(
    "field,replacement",
    [
        ("stage_instance", "stage-new"),
        ("stage_reference_revision", 3),
        ("microscope_instance", "microscope-new"),
        ("camera_session", "camera-new"),
        ("turret_profile_id", "turret-new"),
        ("turret_profile_revision", "revision-new"),
    ],
)
def test_new_profile_bound_to_current_setup_cannot_validate_old_capture(field, replacement):
    observed, stage, microscope, selected = captured_setup()
    assert compatibility(selected, observed, stage, microscope, "5x")["compatible"]
    selected["bindings"][field] = replacement
    if field.startswith("stage_"):
        stage[field.removeprefix("stage_")] = replacement
    elif field.startswith("turret_profile_"):
        key = "id" if field == "turret_profile_id" else "digest"
        microscope["turret_profile"][key] = replacement
    else:
        microscope["instance" if field == "microscope_instance" else field] = replacement
    result = compatibility(selected, observed, stage, microscope, "5x")
    assert result["compatible"] is False
    assert result["mismatches"] == [field]
    assert result["observation_id"] == observed["id"]
    assert result["checked_at"] == observed["captured_at"]


@pytest.mark.parametrize(
    "field,replacement",
    [
        ("width", 800),
        ("height", 600),
        ("camera_settings", {"crop": [0, 0, 640, 480], "binning": [2, 2]}),
    ],
)
def test_new_profile_for_later_image_geometry_cannot_validate_old_lens_capture(field, replacement):
    observed, stage, microscope, selected = captured_setup()
    latest = copy.deepcopy(observed)
    latest.update(id="later-frame", objective="20x", captured_at=1700000001.0)
    latest["bindings"][field] = replacement
    selected["bindings"][field] = replacement
    if field in ("width", "height"):
        for point in selected["lenses"]["5x"]["points"]:
            point[field] = replacement
    original = copy.deepcopy((observed, latest, selected))
    result = compatibility(selected, observed, stage, microscope, "5x", latest=latest)
    assert result["compatible"] is False
    assert result["mismatches"] == [field]
    assert result["observation_id"] == observed["id"]
    assert (observed, latest, selected) == original


def test_same_setup_later_lens_capture_keeps_original_lens_evidence():
    observed, stage, microscope, selected = captured_setup()
    latest = copy.deepcopy(observed)
    latest.update(id="later-frame", objective="50x", captured_at=1700000001.0)
    result = compatibility(selected, observed, stage, microscope, "5x", latest=latest)
    assert result["compatible"] is True
    assert result["observation_id"] == observed["id"]
    assert result["checked_at"] == observed["captured_at"]


def test_new_session_capture_reuses_saved_calibration_but_old_capture_stays_outdated():
    observed, stage, microscope, selected = captured_setup()
    before = copy.deepcopy(selected)
    microscope.update(instance="microscope-new", camera_session="camera-new")
    old = compatibility(selected, observed, stage, microscope, "5x")
    assert old["mismatches"] == ["camera_session", "microscope_instance"]
    fresh = copy.deepcopy(observed)
    fresh.update(id="fresh-image", captured_at=1700000001.0)
    fresh["bindings"].update(microscope_instance="microscope-new", camera_session="camera-new")
    assert compatibility(selected, fresh, stage, microscope, "5x")["compatible"]
    assert selected == before


@pytest.mark.parametrize(
    "field,replacement", [("stage_instance", "stage-new"), ("stage_reference_revision", 3)]
)
def test_known_stage_change_requires_a_fresh_capture_but_reuses_the_saved_conversion(
    field, replacement
):
    observed, stage, microscope, selected = captured_setup()
    original = copy.deepcopy((observed, selected))
    stage[field.removeprefix("stage_")] = replacement
    assert compatibility(selected, observed, stage, microscope, "5x")["mismatches"] == [field]
    fresh = copy.deepcopy(observed)
    fresh.update(id="fresh-stage-image", captured_at=1700000001.0)
    fresh["bindings"][field] = replacement
    assert compatibility(selected, fresh, stage, microscope, "5x")["compatible"]
    assert (observed, selected) == original


def test_saved_calibration_and_raw_observation_do_not_require_current_insert_match():
    observed, stage, microscope, selected = captured_setup()
    before = copy.deepcopy((observed, selected))
    stage["motors"][2]["position_rotations"] = 28
    result = compatibility(selected, observed, stage, microscope, "5x")
    assert result["compatible"] and result["mismatches"] == []
    assert (observed, selected) == before
    assert observed["position_rotations"]["insert"] == selected["bindings"]["insert_rotations"] == 3
