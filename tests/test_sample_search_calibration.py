"""Manual calibration fitting, editable profiles, and legacy import without motion."""

import copy
import json

import numpy as np
import pytest

from orchestrator.sample_search.calibration import fit_points
from orchestrator.sample_search.calibration_profiles import (
    CalibrationProfileStore,
    calculate_profile,
    calibration_compatibility,
    calibration_complete,
    import_legacy,
    set_offset_pairs,
    set_points,
    validate_calibration,
)
from orchestrator.sample_search.calibration_profiles import (
    new_calibration as create_calibration,
)
from orchestrator.sample_search.profiles import new_profile, set_lens


def new_calibration(kind, *args, **kwargs):
    """Keep historical paired-profile fixtures explicit after new position profiles."""
    if kind != "offset" or "bindings" not in kwargs:
        return create_calibration(kind, *args, **kwargs)
    binding = kwargs.pop("bindings")
    result = create_calibration(kind, *args, **kwargs)
    result.update(schema_version=1, bindings=binding, lenses={})
    result.pop("positions")
    return validate_calibration(result)


def bindings():
    return {
        "stage_instance": "stage-1",
        "stage_reference_revision": 2,
        "camera_session": "camera-1",
        "width": 640,
        "height": 480,
        "image_space": "raw",
        "turret_profile_id": "turret-1",
        "turret_profile_revision": "revision-1",
        "camera_settings": {"crop": None, "binning": None},
    }


def points():
    matrix = np.array([[-100, 20], [30, 200]])
    return [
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


def offsets():
    return [
        {"base_5x_rotations": [1, 2], "lens_rotations": [1.1, 2.2]},
        {"base_5x_rotations": [3, 4], "lens_rotations": [3.12, 4.21]},
    ]


def test_centered_affine_fit_reversals_rotation_and_all_observations():
    observations = points()
    fit = fit_points(observations)
    assert fit["ready"]
    assert fit["sample_count"] == 5
    assert np.allclose(fit["matrix_px_per_rotation"], [[-100, 20], [30, 200]])
    assert np.allclose(
        np.array(fit["matrix_rotations_per_px"]) @ fit["matrix_px_per_rotation"], np.eye(2)
    )
    for point in observations:
        delta = (
            np.array([point["position_rotations"][key] for key in ("x", "y")])
            - fit["origin_rotations"]
        )
        assert np.allclose(
            np.array(fit["origin_pixel"]) + np.array(fit["matrix_px_per_rotation"]) @ delta,
            point["pixel"],
        )
    # Refit all pair differences independently. This must give the same least-squares slope.
    observations[-1]["pixel"][0] += 1
    xy = np.array([[p["position_rotations"][key] for key in ("x", "y")] for p in observations])
    px = np.array([p["pixel"] for p in observations])
    delta_xy = np.array([xy[i] - xy[j] for i in range(5) for j in range(i)])
    delta_px = np.array([px[i] - px[j] for i in range(5) for j in range(i)])
    assert np.allclose(
        fit_points(observations)["matrix_px_per_rotation"],
        np.linalg.lstsq(delta_xy, delta_px, rcond=None)[0].T,
    )


def test_new_xy_defaults_to_four_point_affine_calibration():
    draft = new_calibration("xy", bindings=bindings())
    assert draft["schema_version"] == 2 and "method" not in draft
    for count in (3, 4):
        fitted = calculate_profile(set_points(draft, "5x", points()[:count]), "5x")
        assert fitted["lenses"]["5x"]["fit"]["ready"] is (count == 4)
        assert np.allclose(
            fitted["lenses"]["5x"]["fit"]["matrix_px_per_rotation"], [[-100, 20], [30, 200]]
        )


def test_initial_estimate_and_insufficient_geometry_are_not_ready():
    for count in (0, 1, 2):
        fit = fit_points(points()[:count])
        assert not fit["ready"] and fit["matrix_px_per_rotation"] is None
    fit = fit_points(points()[:3])
    assert not fit["ready"] and fit["matrix_px_per_rotation"] is not None
    assert "additional pose" in fit["message"]
    collinear = points()
    for p in collinear:
        p["position_rotations"]["y"] = 7
    collinear[-1]["position_rotations"]["x"] += 0.01
    assert "both X and Y" in fit_points(collinear)["message"]


def test_bad_residual_and_singular_image_mapping_remain_explicit():
    bad = points()
    bad[-1]["pixel"][0] += 30
    fit = fit_points(bad)
    assert (
        fit["ready"]
        and fit["severity"] == "warning"
        and fit["sample_count"] == 5
        and fit["max_px"] > 2
    )
    assert "no points were removed" in fit["message"]
    for p in bad:
        p["pixel"] = [p["position_rotations"]["x"] * 10, 200]
    fit = fit_points(bad)
    assert not fit["ready"] and fit["matrix_px_per_rotation"] is None


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p[1].update(id=p[0]["id"]),
        lambda p: p[1].update(observation_id=p[0]["observation_id"]),
        lambda p: p[1].update(position_rotations=copy.deepcopy(p[0]["position_rotations"])),
        lambda p: p[1]["position_rotations"].update(insert=3.1),
        lambda p: p[1].update(width=800),
        lambda p: p[1].update(pixel=[640, 0]),
        lambda p: p[1].update(pixel=[float("nan"), 0]),
        lambda p: p[1].update(captured_at=True),
        lambda p: p[1].update(captured_at="2026-01-01"),
        lambda p: p[1]["position_rotations"].update(x=1e20),
        lambda p: p[1].update(width=True),
    ],
)
def test_bad_point_data_raises_instead_of_manufacturing_a_fit(change):
    value = points()
    change(value)
    with pytest.raises(ValueError):
        fit_points(value)


def test_separate_profiles_readiness_bindings_and_recalculated_diagnostics():
    xy = new_calibration("xy", bindings=bindings())
    assert xy["name"].startswith("XY Calibration 5x ")
    xy = set_points(xy, "5x", points())
    assert not calibration_complete(xy)
    assert xy["lenses"]["5x"]["fit"] is None
    xy = calculate_profile(xy, "5x")
    assert calibration_complete(xy)
    with pytest.raises(ValueError, match="assigned"):
        set_points(xy, "20x", points())
    corrupt = copy.deepcopy(xy)
    corrupt["lenses"]["5x"]["fit"]["matrix_px_per_rotation"][0][0] = 999
    assert validate_calibration(corrupt) == xy
    assert calibration_compatibility(xy, bindings())["compatible"]
    assert calibration_compatibility(xy, bindings() | {"camera_session": "restarted"})["compatible"]
    unknown = new_calibration("xy")
    assert not calibration_complete(unknown)
    with pytest.raises(ValueError, match="bindings"):
        set_points(unknown, "5x", points())
    other = new_calibration("offset", bindings=bindings())
    assert other["name"].startswith("Lens Offsets ")
    other = set_offset_pairs(other, "20x", offsets()[:1])
    assert other["lenses"]["20x"]["fit"]["ready"]
    for lens in ("20x", "50x"):
        other = set_offset_pairs(other, lens, offsets())
    assert calibration_complete(other)
    assert other["lenses"]["20x"]["fit"]["repeatability_max_rotations"] > 0
    with pytest.raises(ValueError):
        set_points(other, "5x", points())


@pytest.mark.parametrize("kind", ["xy", "offset"])
@pytest.mark.parametrize("saved_session", ["previous-session", None])
def test_calibration_reuse_keeps_session_metadata_without_requiring_a_match(kind, saved_session):
    saved = bindings() | {
        "camera_session": saved_session,
        "microscope_instance": saved_session,
    }
    profile = new_calibration(kind, bindings=saved)
    if kind == "xy":
        profile = calculate_profile(set_points(profile, "5x", points()), "5x")
    else:
        for lens in ("20x", "50x"):
            profile = set_offset_pairs(profile, lens, offsets())
    before = copy.deepcopy(profile)
    current = bindings() | {"camera_session": "new-camera", "microscope_instance": "new-service"}
    assert calibration_complete(profile)
    assert calibration_compatibility(profile, current) == {"compatible": True, "mismatches": []}
    assert profile == before
    changed = calibration_compatibility(profile, current | {"turret_profile_revision": "new"})
    assert changed == {"compatible": False, "mismatches": ["turret_profile_revision"]}


@pytest.mark.parametrize("kind", ["xy", "offset"])
@pytest.mark.parametrize(
    "changed",
    [
        {"stage_instance": "stage-2"},
        {"stage_reference_revision": 3},
        {"stage_instance": "stage-2", "stage_reference_revision": 3},
    ],
)
def test_known_stage_restart_or_recalibration_reuses_saved_conversion_without_rewriting(
    kind, changed
):
    profile = new_calibration(kind, bindings=bindings())
    if kind == "xy":
        profile = calculate_profile(set_points(profile, "5x", points()), "5x")
    else:
        for lens in ("20x", "50x"):
            profile = set_offset_pairs(profile, lens, offsets())
    original = copy.deepcopy(profile)
    assert calibration_complete(profile)
    assert calibration_compatibility(profile, bindings() | changed) == {
        "compatible": True,
        "mismatches": [],
    }
    assert profile == original


@pytest.mark.parametrize("kind", ["xy", "offset"])
@pytest.mark.parametrize("field", ["stage_instance", "stage_reference_revision"])
def test_unknown_stage_metadata_never_becomes_compatible_for_reuse(kind, field):
    profile = new_calibration(kind, bindings=bindings())
    if kind == "xy":
        profile = calculate_profile(set_points(profile, "5x", points()), "5x")
    else:
        for lens in ("20x", "50x"):
            profile = set_offset_pairs(profile, lens, offsets())
    assert calibration_complete(profile)
    current = bindings() | {field: None}
    assert calibration_compatibility(profile, current) == {
        "compatible": False,
        "mismatches": [field],
    }
    profile["bindings"][field] = None
    assert not calibration_complete(profile)
    for current in (bindings(), current):
        assert calibration_compatibility(profile, current) == {
            "compatible": False,
            "mismatches": [field],
        }


def test_profile_store_edit_in_place_conflict_save_as_new_and_upload(tmp_path):
    store = CalibrationProfileStore(tmp_path, "xy")
    original = new_calibration("xy", bindings=bindings())
    saved = store.save(original)
    assert saved["id"] == original["id"] and saved["revision"] != original["revision"]
    changed = set_points(saved, "5x", points())
    assert changed["revision"] == saved["revision"]
    edited = store.save(calculate_profile(changed, "5x"))
    assert edited["id"] == saved["id"]
    with pytest.raises(ValueError, match="changed since"):
        store.save(saved)
    with pytest.raises(ValueError, match="changed since"):
        store.save(edited, expected_revision=saved["revision"])
    new = store.save(edited, as_new=True)
    assert new["id"] != edited["id"]
    uploaded = store.upload(json.dumps(edited).encode())
    assert uploaded["id"] not in (new["id"], edited["id"])
    assert len(store.list()) == 3
    store.select(edited["id"])
    assert store.selected() == edited
    store.delete(edited["id"])
    assert store.selection() is None
    with pytest.raises(ValueError, match="deleted"):
        store.save(edited, expected_revision=edited["revision"])
    assert store.export(new["id"]) == new
    assert not list(tmp_path.rglob("*.tmp"))


@pytest.mark.parametrize(
    "payload",
    [b'{"a":1,"a":2}', b"[]", b"{}", b"\xff", b" " * (256 * 1024 + 1)],
    ids=["duplicate", "array", "empty", "encoding", "oversize"],
)
def test_store_rejects_invalid_uploads(tmp_path, payload):
    with pytest.raises(ValueError):
        CalibrationProfileStore(tmp_path, "xy").upload(payload)


def test_store_rejects_wrong_kind_and_path_ids(tmp_path):
    store = CalibrationProfileStore(tmp_path, "xy")
    with pytest.raises(ValueError, match="other calibration"):
        store.upload(json.dumps(new_calibration("offset")).encode())
    with pytest.raises(ValueError):
        store.load("../../outside")


def test_failed_atomic_write_preserves_previous_revision(tmp_path, monkeypatch):
    store = CalibrationProfileStore(tmp_path, "xy")
    saved = store.save(new_calibration("xy"))

    def fail(*args):
        raise OSError("disk failed")

    monkeypatch.setattr("orchestrator.sample_search.profiles.os.replace", fail)
    with pytest.raises(OSError):
        store.save(saved)
    assert store.load(saved["id"]) == saved
    assert not list(tmp_path.rglob("*.tmp"))


def test_clear_selection_preserves_profile(tmp_path):
    store = CalibrationProfileStore(tmp_path, "xy")
    profile = store.save(
        calculate_profile(
            set_points(new_calibration("xy", bindings=bindings()), "5x", points()), "5x"
        )
    )
    store.select(profile["id"])
    assert store.select(None) is None
    assert store.selected() is None
    assert store.load(profile["id"]) == profile


def test_saved_insert_binding_blocks_shifted_edit():
    profile = new_calibration("xy", bindings=bindings() | {"insert_rotations": 3})
    profile = set_points(profile, "5x", points())
    shifted = points()
    for point in shifted:
        point["position_rotations"]["insert"] = 4
    with pytest.raises(ValueError, match="saved calibration binding"):
        set_points(profile, "5x", shifted)


def test_legacy_import_preserves_raw_records_and_does_not_invent_absolute_points():
    matrix = np.array([[-100, 20], [30, 200]])

    def deltas(values, prefix):
        return [
            {
                "id": f"{prefix}-{i}",
                "stage_delta_rotations": delta,
                "feature_delta_px": (matrix @ delta).tolist(),
            }
            for i, delta in enumerate(values)
        ]

    fit = deltas([[0.1, 0], [-0.1, 0], [0, 0.1], [0, -0.1]], "fit")
    held = deltas([[0.05, 0.05], [-0.05, 0.05]], "check")
    old = new_profile("Legacy", bindings())
    for lens in ("5x", "20x", "50x"):
        old = set_lens(old, lens, fit, held, None if lens == "5x" else offsets())
    untouched = copy.deepcopy(old)
    new = import_legacy(old, "xy")
    assert calibration_complete(new)
    assert new["id"] != old["id"]
    assert set(new["lenses"]) == {"5x"}
    for lens in new["lenses"]:
        assert new["lenses"][lens]["points"] == []
        assert new["lenses"][lens]["legacy_registration"] == old["lenses"][lens]
        assert new["lenses"][lens]["fit"]["origin_rotations"] is None
    converted_offsets = import_legacy(old, "offset")
    assert calibration_complete(converted_offsets)
    assert converted_offsets["lenses"]["20x"]["pairs"] == old["lenses"]["20x"]["offsets"]["pairs"]
    assert old == untouched
    replaced = set_points(new, "5x", points())
    assert "legacy_registration" not in replaced["lenses"]["5x"]
    emptied = set_points(replaced, "5x", [])
    assert emptied["lenses"]["5x"]["fit"] is None
