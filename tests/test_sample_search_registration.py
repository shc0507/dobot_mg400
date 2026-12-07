import copy
import json

import numpy as np
import pytest

from orchestrator.sample_search.profiles import (
    RegistrationProfileStore,
    compatibility,
    is_complete,
    new_profile,
    set_lens,
    validate_profile,
)
from orchestrator.sample_search.registration import (
    common_coordinate,
    fit_mapping,
    fit_offsets,
    stage_correction,
    verify_mapping,
)


def records(matrix=None, held=False):
    matrix = np.array(matrix if matrix is not None else [[-100, 20], [30, 200]])
    deltas = [[0.2, 0.1], [-0.1, 0.3]] if held else [[0.1, 0], [-0.1, 0], [0, 0.1], [0, -0.1]]
    return [
        {
            "id": f"{'verify' if held else 'fit'}-{i}",
            "stage_delta_rotations": delta,
            "feature_delta_px": (matrix @ delta).tolist(),
        }
        for i, delta in enumerate(deltas)
    ]


def bindings():
    return dict(
        stage_instance="stage-a",
        stage_reference_revision=1,
        camera_session="camera-a",
        width=640,
        height=480,
        image_space="raw",
        turret_profile_id="turret-a",
        turret_profile_revision="revision-a",
        crop=None,
        binning=None,
        optical_setup="window-a",
    )


def profile():
    value = new_profile("Registration", bindings())
    for lens in ("5x", "20x", "50x"):
        pairs = (
            None
            if lens == "5x"
            else [
                {"base_5x_rotations": [1, 2], "lens_rotations": [1.1, 2.2]},
                {"base_5x_rotations": [3, 4], "lens_rotations": [3.1, 4.2]},
            ]
        )
        value = set_lens(value, lens, records(), records(held=True), pairs)
    return value


def test_reversed_rotated_mapping_and_common_coordinate():
    fit = fit_mapping(records())
    assert np.allclose(fit["matrix_px_per_rotation"], [[-100, 20], [30, 200]])
    assert verify_mapping(fit, records(held=True))["max_px"] < 1e-10
    correction = stage_correction(fit["matrix_px_per_rotation"], [310, 220], [320, 240])
    assert np.allclose(np.array(fit["matrix_px_per_rotation"]) @ correction, [10, 20])
    assert np.allclose(
        common_coordinate(
            [1, 2], fit["matrix_px_per_rotation"], [310, 220], [320, 240], [0.1, 0.2]
        ),
        np.array([0.9, 1.8]) + correction,
    )


@pytest.mark.parametrize("matrix", [[[100, 100], [200, 200]], [[100, 0], [0, 0.001]]])
def test_reject_degenerate_mapping(matrix):
    with pytest.raises(ValueError, match="singular|conditioned"):
        fit_mapping(records(matrix))


def test_reject_poor_fit_missing_direction_and_nonfinite():
    bad = records()
    bad[0]["feature_delta_px"][0] += 20
    with pytest.raises(ValueError, match="residual"):
        fit_mapping(bad)
    bad = records()
    bad[1]["stage_delta_rotations"] = [0.1, 0]
    with pytest.raises(ValueError, match="positive and negative"):
        fit_mapping(bad)
    bad[0]["feature_delta_px"][0] = float("nan")
    with pytest.raises(ValueError, match="finite"):
        fit_mapping(bad)


def test_held_out_is_independent_and_checks_error():
    fit = fit_mapping(records())
    with pytest.raises(ValueError, match="held out"):
        verify_mapping(fit, records()[:2])
    bad = records(held=True)
    bad[0]["feature_delta_px"][0] += 10
    with pytest.raises(ValueError, match="residual"):
        verify_mapping(fit, bad)
    bad = records(held=True)
    bad[1]["stage_delta_rotations"] = bad[0]["stage_delta_rotations"]
    with pytest.raises(ValueError, match="both stage axes"):
        verify_mapping(fit, bad)


def test_offsets_are_centering_pose_differences_with_repeatability():
    result = fit_offsets(
        [
            {"base_5x_rotations": [1, 2], "lens_rotations": [2, 4]},
            {"base_5x_rotations": [3, 4], "lens_rotations": [6, 6]},
        ]
    )
    assert result["offset_rotations"] == [2, 2]
    assert result["repeatability_max_rotations"] == 1
    with pytest.raises(ValueError, match="repeated"):
        fit_offsets(result["pairs"][:1])


def test_profile_strict_roundtrip_and_exact_optical_binding():
    value = profile()
    assert is_complete(value)
    assert validate_profile(json.loads(json.dumps(value))) == value
    assert compatibility(value, bindings())["compatible"]
    for key, replacement in [
        ("crop", [0, 0, 640, 480]),
        ("optical_setup", "window-b"),
        ("turret_profile_revision", "revision-b"),
    ]:
        assert compatibility(value, bindings() | {key: replacement}) == {
            "compatible": False,
            "mismatches": [key],
        }
    unknown = new_profile("Unknown", bindings() | {"stage_instance": None})
    assert not is_complete(unknown)
    assert not compatibility(unknown, unknown["bindings"])["compatible"]


@pytest.mark.parametrize(
    "changed",
    [
        {"stage_instance": "stage-b"},
        {"stage_reference_revision": 2},
        {"stage_instance": "stage-b", "stage_reference_revision": 2},
    ],
)
def test_legacy_conversion_reuses_known_new_stage_reference_without_changing_evidence(changed):
    value = profile()
    before = copy.deepcopy(value)
    assert compatibility(value, bindings() | changed) == {"compatible": True, "mismatches": []}
    assert value == before


@pytest.mark.parametrize("field", ["stage_instance", "stage_reference_revision"])
def test_legacy_conversion_does_not_accept_unknown_saved_or_current_stage_identity(field):
    value = profile()
    current = bindings() | {field: None}
    assert compatibility(value, current) == {"compatible": False, "mismatches": [field]}
    value["bindings"][field] = None
    assert not is_complete(value)
    for current in (bindings(), current):
        assert compatibility(value, current) == {"compatible": False, "mismatches": [field]}


def test_legacy_profile_reuse_ignores_session_metadata_without_rewriting_it():
    value = profile()
    assert compatibility(
        value, bindings() | {"camera_session": "camera-b", "microscope_instance": "service-b"}
    ) == {"compatible": True, "mismatches": []}
    assert value["bindings"] == bindings()


@pytest.mark.parametrize("current_insert", [{}, {"insert_rotations": 28}])
def test_legacy_registration_and_imported_calibration_reuse_ignore_insert(current_insert):
    from orchestrator.sample_search.calibration_profiles import (
        calibration_compatibility,
        calibration_complete,
        import_legacy,
    )

    value = profile()
    value["bindings"]["insert_rotations"] = 3
    before = copy.deepcopy(value)
    assert is_complete(value)
    current = bindings() | current_insert
    assert compatibility(value, current) == {"compatible": True, "mismatches": []}
    for kind in ("xy", "offset"):
        imported = import_legacy(value, kind)
        assert calibration_complete(imported)
        assert calibration_compatibility(imported, current) == {
            "compatible": True,
            "mismatches": [],
        }
        assert imported["bindings"]["insert_rotations"] == 3
    assert value == before


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(extra=True),
        lambda p: p["bindings"].update(width=True),
        lambda p: p["bindings"].update(exposure=float("inf")),
        lambda p: p["lenses"]["5x"]["fit"]["matrix_px_per_rotation"][0].__setitem__(0, 123),
        lambda p: p["lenses"]["20x"]["offsets"].update(offset_rotations=[0, 0]),
    ],
)
def test_profile_rejects_corruption(mutation):
    value = copy.deepcopy(profile())
    mutation(value)
    with pytest.raises(ValueError):
        validate_profile(value)


def test_store_crud_upload_and_selection(tmp_path):
    store = RegistrationProfileStore(tmp_path)
    saved = store.save(profile())
    assert store.load(saved["id"]) == saved
    assert store.select(saved["id"]) == saved
    assert store.selected() == saved
    uploaded = store.upload(json.dumps(saved).encode())
    assert uploaded["id"] != saved["id"]
    assert len(store.list()) == 2
    store.delete(saved["id"])
    assert store.selected() is None
    assert store.export(uploaded["id"]) == uploaded
    assert not list(tmp_path.rglob("*.tmp"))
    for payload in (b'{"a":1,"a":2}', b"[]", b"{}", b"\xff", b" " * (256 * 1024 + 1)):
        with pytest.raises(ValueError):
            store.upload(payload)
    with pytest.raises(ValueError):
        store.load("../../outside")


def test_atomic_write_failure_preserves_selection(tmp_path, monkeypatch):
    store = RegistrationProfileStore(tmp_path)
    saved = store.save(profile())
    store.select(saved["id"])

    def fail(*args):
        raise OSError("disk unavailable")

    monkeypatch.setattr("orchestrator.sample_search.profiles.os.replace", fail)
    with pytest.raises(OSError):
        store.delete(saved["id"])
    assert store.selected() == saved
    assert not list(tmp_path.rglob("*.tmp"))


def test_mapping_retains_small_measured_cross_axis_drift():
    matrix = np.array([[-100, 20], [30, 200]])
    measured = records()
    for item, delta in zip(
        measured, ([0.1, 0.003], [-0.1, -0.004], [0.002, 0.1], [-0.003, -0.1]), strict=True
    ):
        item["stage_delta_rotations"] = list(delta)
        item["feature_delta_px"] = (matrix @ delta).tolist()
    fitted = fit_mapping(measured)
    assert np.allclose(fitted["matrix_px_per_rotation"], matrix)
    assert fitted["observations"] == measured
    measured[0]["stage_delta_rotations"] = [0.1, 0.006]
    with pytest.raises(ValueError, match="positive and negative"):
        fit_mapping(measured)
