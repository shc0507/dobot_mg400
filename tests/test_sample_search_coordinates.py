"""Coordinate predictions retain the affine signs, units, and capture bindings."""

import copy
import json

import numpy as np
import pytest

from orchestrator.sample_search.calibration_profiles import (
    calculate_profile,
    new_calibration,
    set_offset_pairs,
    set_points,
)
from orchestrator.sample_search.coordinates import preview_coordinates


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


def offset_profile():
    profile = new_calibration(
        "offset", bindings=observation()["bindings"] | {"insert_rotations": 3}
    )
    for objective, offset in (("20x", [0.5, -0.25]), ("50x", [-0.75, 0.5])):
        profile = set_offset_pairs(
            profile,
            objective,
            [
                {
                    "base_5x_rotations": base,
                    "lens_rotations": [base[i] + offset[i] for i in (0, 1)],
                }
                for base in ([1, 2], [3, 4])
            ],
        )
    return profile


def test_affine_correction_centers_pixel_without_using_calibration_origin():
    source, profile = observation(), xy_profile()
    original = copy.deepcopy((source, profile))
    # J * [0.2, -0.1] = [-22, -14]. This is the required feature displacement.
    result = preview_coordinates(source, [342, 254], profile)
    assert result["delta_rotations"] == pytest.approx({"x": 0.2, "y": -0.1})
    assert result["target_rotations"] == pytest.approx({"x": 10.2, "y": -4.1, "insert": 3})
    assert result["bindings"] == source["bindings"] | {"insert_rotations": 3}
    assert result["image_center_px"] == [320, 240]
    assert result["xy_profile"] == {key: profile[key] for key in ("id", "revision")}
    assert result["units"] == "encoder_rotations" and result["read_only"] is True
    assert result["warnings"] == []
    assert "common_5x_rotations" not in result
    assert "destination_target_rotations" not in result
    assert (source, profile) == original
    json.dumps(result, allow_nan=False)


def test_image_footprint_keeps_axis_reversal_and_cross_axis_displacement():
    result = preview_coordinates(
        observation(), [320, 240], xy_profile(matrix=[[0, -100], [200, 0]])
    )
    footprint = result["image_footprint_rotations"]
    expected = [(11.2, -7.2), (11.2, -0.8), (8.8, -0.8), (8.8, -7.2)]
    for actual, (x, y) in zip(footprint["corners"], expected, strict=True):
        assert actual == pytest.approx({"x": x, "y": y})
    assert footprint["x_span"] == pytest.approx(2.4)
    assert footprint["y_span"] == pytest.approx(6.4)
    assert result["delta_rotations"] == {"x": 0, "y": 0}


@pytest.mark.parametrize("source", ["5x", "20x", "50x"])
@pytest.mark.parametrize("destination", ["5x", "20x", "50x"])
def test_offsets_convert_through_5x_with_correct_direction(source, destination):
    offsets = {"5x": [0, 0], "20x": [0.5, -0.25], "50x": [-0.75, 0.5]}
    result = preview_coordinates(
        observation(source), [342, 254], xy_profile(source), offset_profile(), destination
    )
    current = [10.2, -4.1]
    common = [current[i] - offsets[source][i] for i in (0, 1)]
    assert result["common_5x_rotations"] == pytest.approx(
        {"x": common[0], "y": common[1], "insert": 3}
    )
    assert result["destination_target_rotations"] == pytest.approx(
        {
            "x": common[0] + offsets[destination][0],
            "y": common[1] + offsets[destination][1],
            "insert": 3,
        }
    )
    assert result["destination"] == destination


def test_high_residual_remains_a_warning_with_a_defined_conversion():
    profile = xy_profile(residual=30)
    result = preview_coordinates(observation(), [320, 240], profile)
    assert profile["lenses"]["20x"]["fit"]["max_px"] > 2
    assert len(result["warnings"]) == 1
    assert "Residual exceeds 2 pixels" in result["warnings"][0]
    assert result["target_rotations"] == observation()["position_rotations"]


@pytest.mark.parametrize(
    "change",
    [
        lambda item: item.update(image_space="stabilized"),
        lambda item: item.update(objective="10x"),
        lambda item: item.update(width=320),
        lambda item: item.update(height=True),
        lambda item: item.update(id=""),
        lambda item: item.pop("bindings"),
        lambda item: item["bindings"].update(stage_instance=None),
        lambda item: item["bindings"].update(stage_reference_revision=None),
        lambda item: item["bindings"].update(turret_profile_revision="revision-2"),
        lambda item: item["bindings"].update(insert_rotations=3.1),
        lambda item: item["position_rotations"].update(x=float("nan")),
        lambda item: item["position_rotations"].update(y=True),
        lambda item: item["position_rotations"].update(x=1_000_001),
    ],
)
def test_invalid_observations_and_changed_references_do_not_define_targets(change):
    source = observation()
    change(source)
    with pytest.raises(ValueError):
        preview_coordinates(source, [320, 240], xy_profile())


def test_reused_xy_and_offset_profiles_keep_the_same_conversion_in_a_new_session():
    source = observation()
    xy, offsets = xy_profile(), offset_profile()
    before = copy.deepcopy((xy, offsets))
    expected = preview_coordinates(source, [343, 256], xy, offsets, "50x")
    source["bindings"].update(camera_session="camera-2", microscope_instance="microscope-2")
    actual = preview_coordinates(source, [343, 256], xy, offsets, "50x")
    for key in (
        "delta_rotations",
        "target_rotations",
        "common_5x_rotations",
        "destination_target_rotations",
    ):
        assert actual[key] == expected[key]
    assert (xy, offsets) == before


@pytest.mark.parametrize(
    "changed",
    [
        {"stage_instance": "stage-2"},
        {"stage_reference_revision": 3},
        {"stage_instance": "stage-2", "stage_reference_revision": 3},
    ],
)
def test_saved_conversions_use_current_capture_coordinates_after_known_stage_change(changed):
    source = observation()
    xy, offsets = xy_profile(), offset_profile()
    original = copy.deepcopy((xy, offsets))
    previous = preview_coordinates(source, [343, 256], xy, offsets, "50x")
    source["bindings"].update(changed)
    source["position_rotations"].update(x=2, y=8)
    result = preview_coordinates(source, [343, 256], xy, offsets, "50x")
    assert result["delta_rotations"] == previous["delta_rotations"]
    assert result["target_rotations"] == pytest.approx(
        {
            "x": 2 + previous["delta_rotations"]["x"],
            "y": 8 + previous["delta_rotations"]["y"],
            "insert": 3,
        }
    )
    for axis, shift in (("x", -8), ("y", 12)):
        assert result["destination_target_rotations"][axis] == pytest.approx(
            previous["destination_target_rotations"][axis] + shift
        )
    assert result["bindings"] == source["bindings"] | {"insert_rotations": 3}
    assert (xy, offsets) == original


@pytest.mark.parametrize("pixel", [[-1, 0], [640, 0], [0, 480], [True, 10], [float("inf"), 0], [1]])
def test_invalid_raw_pixel_is_rejected(pixel):
    with pytest.raises(ValueError):
        preview_coordinates(observation(), pixel, xy_profile())


def test_draft_wrong_objective_and_singular_mapping_are_rejected():
    profile = xy_profile()
    profile["lenses"]["20x"]["fit"] = None
    with pytest.raises(ValueError, match="not ready"):
        preview_coordinates(observation(), [320, 240], profile)
    with pytest.raises(ValueError, match="not ready"):
        preview_coordinates(observation(), [320, 240], xy_profile("5x"))
    with pytest.raises(ValueError, match="not ready"):
        preview_coordinates(observation(), [320, 240], xy_profile(matrix=[[100, 0], [0, 0]]))


def test_insert_metadata_is_optional_for_reusing_ready_calibration():
    profile = xy_profile()
    del profile["bindings"]["insert_rotations"]
    result = preview_coordinates(observation(), [320, 240], profile)
    assert result["target_rotations"] == observation()["position_rotations"]


def test_changed_insert_keeps_xy_and_offset_conversions_and_recorded_metadata():
    source = observation()
    xy, offsets = xy_profile(), offset_profile()
    original = copy.deepcopy((xy, offsets))
    expected = preview_coordinates(source, [343, 256], xy, offsets, "50x")
    source["position_rotations"]["insert"] = 28
    actual = preview_coordinates(source, [343, 256], xy, offsets, "50x")
    assert actual["delta_rotations"] == expected["delta_rotations"]
    assert actual["target_rotations"] == {**expected["target_rotations"], "insert": 28}
    assert actual["destination_target_rotations"] == {
        **expected["destination_target_rotations"],
        "insert": 28,
    }
    assert (xy, offsets) == original


def test_optional_incompatible_offsets_keep_current_preview_but_reject_destination():
    offsets = offset_profile()
    offsets["bindings"]["turret_profile_revision"] = "another-turret-profile"
    result = preview_coordinates(observation(), [320, 240], xy_profile(), offsets)
    assert result["target_rotations"] == observation()["position_rotations"]
    assert "common_5x_rotations" not in result
    assert "turret_profile_revision" in result["warnings"][0]
    with pytest.raises(ValueError, match="incompatible"):
        preview_coordinates(observation(), [320, 240], xy_profile(), offsets, "50x")
    with pytest.raises(ValueError, match="lens offsets"):
        preview_coordinates(observation(), [320, 240], xy_profile(), destination="50x")
    with pytest.raises(ValueError, match="destination objective"):
        preview_coordinates(observation(), [320, 240], xy_profile(), destination="10x")
