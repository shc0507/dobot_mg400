"""Three independent landmark pairs retain evidence and expose advisory quality."""

import copy
import json
import math

import numpy as np
import pytest
from test_sample_search_calibration import bindings, points
from test_sample_search_manager import Adapter

from orchestrator.sample_search.calibration import fit_points
from orchestrator.sample_search.calibration_profiles import (
    CalibrationProfileStore,
    calculate_profile,
    calibration_complete,
    new_calibration,
    set_points,
    validate_calibration,
)
from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.paired_calibration import (
    METHOD,
    fit_pairs,
    paired_progress,
    validate_paired_points,
)
from orchestrator.sample_search.profiles import RegistrationProfileStore


def pairs(kx=(-0.01, -0.01, -0.01), ky=(0.005, 0.005, 0.005)):
    rows = []
    for i, origin in enumerate(([150, 100], [350, 200], [500, 300])):
        for slot in ("a", "b"):
            after = slot == "b"
            rows.append(
                {
                    "id": f"point-{i}-{slot}",
                    "observation_id": f"frame-{i}-{slot}",
                    "captured_at": 1700000000 + 2 * i + after,
                    "position_rotations": {"x": 1 + 0.1 * after, "y": 2 + 0.2 * after, "insert": 3},
                    "pixel": [origin[0] + 0.1 / kx[i] * after, origin[1] + 0.2 / ky[i] * after],
                    "width": 640,
                    "height": 480,
                    "pair_id": f"pair-{i + 1}",
                    "slot": slot,
                }
            )
    return rows


def profile(rows=None):
    return set_points(
        new_calibration("xy", bindings=bindings(), method=METHOD),
        "5x",
        pairs() if rows is None else rows,
    )


def test_average_three_signed_ratios_not_global_affine_or_ratio_of_sums():
    rows = pairs(kx=(-0.01, -0.02, -0.03), ky=(0.005, 0.01, 0.02))
    fit = fit_pairs(rows)
    assert fit["ready"] and fit["severity"] == "warning"
    means = fit["conversions_rotations_per_px"]
    assert means == pytest.approx({"x": -0.02, "y": 0.035 / 3})
    assert np.allclose(fit["matrix_rotations_per_px"], np.diag([means["x"], means["y"]]))
    assert np.allclose(
        np.array(fit["matrix_px_per_rotation"]) @ fit["matrix_rotations_per_px"], np.eye(2)
    )
    assert fit["origin_rotations"] is None and fit["origin_pixel"] is None
    for row in fit["pair_results"]:
        expected = math.hypot(
            *(
                row["delta_stage_rotations"][axis] / means[axis] - row["delta_pixel"][axis]
                for axis in ("x", "y")
            )
        )
        assert row["residual_px"] == pytest.approx(expected)
    assert fit["rms_px"] == pytest.approx(
        math.hypot(*(row["residual_px"] for row in fit["pair_results"])) / math.sqrt(3)
    )
    assert fit["max_px"] == max(row["residual_px"] for row in fit["pair_results"])


def test_different_landmarks_and_repeated_stage_poses_are_valid_across_pairs():
    rows = pairs()
    fit = fit_pairs(rows)
    assert fit["ready"] and fit["severity"] == "success"
    assert fit["sample_count"] == 6 and fit["pair_count"] == 3
    assert fit["max_px"] < 1e-10
    assert fit["conversions_rotations_per_px"] == pytest.approx({"x": -0.01, "y": 0.005})


def test_missing_slot_does_not_regroup_other_landmarks():
    rows = pairs()
    rows.pop(0)
    progress = paired_progress(rows)
    assert progress[0]["a"] is None and progress[0]["b"]["id"] == "point-0-b"
    assert progress[1]["a"]["id"] == "point-1-a" and progress[1]["complete"]
    fit = fit_pairs(rows)
    assert not fit["ready"] and fit["error_code"] == "incomplete_pairs"
    assert fit["pair_results"][0]["error_code"] == "missing_pair_capture"
    assert fit["matrix_rotations_per_px"] is None


@pytest.mark.parametrize("axis", ("x", "y"))
@pytest.mark.parametrize("part", ("pixel", "stage"))
def test_zero_pair_displacement_preserves_savable_draft(tmp_path, axis, part):
    rows = pairs()
    if part == "pixel":
        index = ("x", "y").index(axis)
        rows[1]["pixel"][index] = rows[0]["pixel"][index]
    else:
        rows[1]["position_rotations"][axis] = rows[0]["position_rotations"][axis]
    draft = calculate_profile(profile(rows), "5x")
    fit = draft["lenses"]["5x"]["fit"]
    assert not fit["ready"] and fit["error_code"] == "zero_pair_displacement"
    assert fit["matrix_px_per_rotation"] is None
    store = CalibrationProfileStore(tmp_path, "xy")
    saved = store.save(draft)
    assert store.load(saved["id"]) == saved
    with pytest.raises(ValueError, match="calibrated"):
        store.select(saved["id"])


def test_cancelling_pair_ratios_cannot_fabricate_invertible_average():
    rows = pairs(kx=(1, 1, -2), ky=(1, 1, 1))
    # Exact binary displacements make 1/3 + 1/3 - 2/3 exactly zero.
    for index in range(3):
        rows[2 * index]["position_rotations"]["x"] = 0
        rows[2 * index + 1]["position_rotations"]["x"] = (1, 1, -2)[index]
        rows[2 * index]["pixel"][0] = 100
        rows[2 * index + 1]["pixel"][0] = 101
    fit = fit_pairs(rows)
    assert not fit["ready"] and fit["error_code"] == "undefined_average"
    assert fit["matrix_px_per_rotation"] is None


def test_pair_slots_and_frame_identities_are_validated():
    rows = pairs()
    for change in (
        lambda value: value[1].update(slot="a"),
        lambda value: value[1].update(pair_id="pair-4"),
        lambda value: value[1].update(observation_id=value[0]["observation_id"]),
        lambda value: value[1].pop("slot"),
    ):
        bad = copy.deepcopy(rows)
        change(bad)
        with pytest.raises(ValueError):
            validate_paired_points(bad)
    assert validate_paired_points(list(reversed(rows))) == rows


def test_warning_mapping_remains_selectable_and_uploaded_values_are_recomputed(tmp_path):
    rows = pairs(kx=(-0.01, -0.02, -0.03))
    fitted = calculate_profile(profile(rows), "5x")
    expected = copy.deepcopy(fitted["lenses"]["5x"]["fit"])
    assert expected["ready"] and expected["severity"] == "warning"
    store = CalibrationProfileStore(tmp_path, "xy")
    saved = store.save(fitted)
    assert store.select(saved["id"])["id"] == saved["id"]
    fitted["lenses"]["5x"]["fit"]["matrix_px_per_rotation"] = [[123, 456], [789, 321]]
    uploaded = store.upload(json.dumps(fitted).encode())
    assert uploaded["lenses"]["5x"]["fit"] == expected
    pending = set_points(uploaded, "5x", rows)
    assert pending["lenses"]["5x"]["fit"] is None
    assert store.upload(json.dumps(pending).encode())["lenses"]["5x"]["fit"] is None


def test_old_affine_mapping_keeps_its_coefficients_and_becomes_warning_for_high_error():
    rows = points()
    rows[-1]["pixel"][0] += 30
    previous = set_points(
        new_calibration("xy", bindings=bindings(), method="affine_least_squares"), "5x", rows
    )
    previous = calculate_profile(previous, "5x")
    matrix = copy.deepcopy(previous["lenses"]["5x"]["fit"]["matrix_px_per_rotation"])
    assert previous["schema_version"] == 2 and "method" not in previous
    assert previous["lenses"]["5x"]["fit"]["severity"] == "warning"
    del previous["lenses"]["5x"]["fit"]["severity"]
    current = validate_calibration(previous)
    assert calibration_complete(current)
    assert current["lenses"]["5x"]["fit"]["matrix_px_per_rotation"] == matrix
    assert matrix[0][1] != 0
    assert current["lenses"]["5x"]["fit"] == fit_points(rows)


@pytest.mark.parametrize(
    "action,data",
    [
        ("capture", {"kind": "xy"}),
        ("calibration/point", {"observation_id": "frame", "pixel": [320, 240]}),
        ("calibration/point-edit", {"objective": "5x", "id": "point-0-a", "pixel": [320, 240]}),
        ("calibration/point-delete", {"objective": "5x", "id": "point-0-a"}),
        ("calibration/fit", {"objective": "5x"}),
    ],
)
def test_paired_mapping_requires_new_four_point_profile_before_collecting(tmp_path, action, data):
    adapter = Adapter()
    manager = SampleSearchManager(RegistrationProfileStore(tmp_path), adapter, demo=True)
    try:
        saved = manager.stores["xy"].save(calculate_profile(profile(), "5x"))
        manager.mutate("page", "profile/load", {"kind": "xy", "id": saved["id"], "objective": "5x"})
        with pytest.raises(ValueError, match="read only.*New 4-point calibration"):
            manager.mutate("page", action, data)
        assert manager.state("page")["calibration"]["xy"]["draft"] == saved
        state = manager.mutate("page", "profile/new", {"kind": "xy", "objective": "5x"})
        assert state["calibration"]["xy"]["draft"]["schema_version"] == 2
        assert state["calibration"]["xy"]["draft"]["lenses"] == {}
        assert manager.stores["xy"].load(saved["id"]) == saved
        assert not adapter.moves and not adapter.commands and adapter.serial == 0
    finally:
        manager.close()


def test_paired_mapping_remains_selectable_with_metadata_edits_and_same_coefficients(tmp_path):
    adapter = Adapter()
    manager = SampleSearchManager(RegistrationProfileStore(tmp_path), adapter, demo=True)
    try:
        saved = manager.stores["xy"].save(calculate_profile(profile(), "5x"))
        raw_path = manager.stores["xy"].root / "profiles" / (saved["id"] + ".json")
        raw = raw_path.read_bytes()
        manager.mutate("page", "profile/load", {"kind": "xy", "id": saved["id"]})
        selected = manager.mutate("page", "profile/select", {"kind": "xy", "id": saved["id"]})
        section = selected["calibration"]["xy"]
        assert section["selected_id"] == saved["id"]
        assert section["method"] == METHOD
        assert section["progress"]["5x"]["pairs"] == paired_progress(pairs())
        assert section["profiles"][0]["id"] == saved["id"]
        assert raw_path.read_bytes() == raw
        state = manager.mutate("page", "profile/save", {"kind": "xy", "name": "Previous mapping"})
        renamed = state["calibration"]["xy"]["draft"]
        assert renamed["id"] == saved["id"] and renamed["name"] == "Previous mapping"
        assert renamed["schema_version"] == 3 and renamed["method"] == METHOD
        assert renamed["lenses"] == saved["lenses"]
        assert renamed["bindings"] == saved["bindings"]
        assert not adapter.moves and not adapter.commands
    finally:
        manager.close()


def test_affine_collection_rejects_pair_metadata_without_changing_the_draft(tmp_path):
    manager = SampleSearchManager(RegistrationProfileStore(tmp_path), Adapter(), demo=True)
    try:
        before = manager.state("page")["calibration"]["xy"]["draft"]
        with pytest.raises(ValueError, match="Paired captures cannot be added"):
            manager.mutate(
                "page",
                "calibration/point",
                {"observation_id": "frame", "pixel": [320, 240], "pair_id": "pair-1", "slot": "a"},
            )
        assert manager.state("page")["calibration"]["xy"]["draft"] == before
    finally:
        manager.close()
