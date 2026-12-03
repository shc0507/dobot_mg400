"""Independent lens calibration, explicit fitting, and non-destructive previous profiles."""

import copy
import json

import pytest
from test_sample_search_calibration import bindings, points
from test_sample_search_manager import Adapter, run
from test_sample_search_manual_flow import record, six_points

from orchestrator.sample_search.calibration import fit_points
from orchestrator.sample_search.calibration_profiles import (
    CalibrationProfileStore,
    calculate_profile,
    calibration_complete,
    new_calibration,
    separate_objective,
    set_points,
    validate_calibration,
)
from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.profiles import RegistrationProfileStore


@pytest.fixture
def manual(tmp_path):
    adapter = Adapter()
    manager = SampleSearchManager(RegistrationProfileStore(tmp_path), adapter, demo=True)
    yield manager, adapter
    manager.close()
    assert not adapter.moves


def calibrated(lens="5x"):
    draft = new_calibration("xy", bindings=bindings(), objective=lens)
    return calculate_profile(set_points(draft, lens, points()), lens)


def combined():
    profile = calibrated()
    profile["schema_version"] = 1
    del profile["objective"]
    profile["lenses"] = {
        lens: copy.deepcopy(profile["lenses"]["5x"]) for lens in ("5x", "20x", "50x")
    }
    for row in profile["lenses"].values():
        for key in ("error_code", "error_type", "mitigation", "residuals_px"):
            del row["fit"][key]
    return profile


def test_independent_selection_survives_restart_edit_and_delete(tmp_path):
    store = CalibrationProfileStore(tmp_path, "xy")
    saved = {lens: store.save(calibrated(lens)) for lens in ("5x", "20x", "50x")}
    for lens, profile in saved.items():
        store.select(profile["id"], lens)
    reloaded = CalibrationProfileStore(tmp_path, "xy")
    assert reloaded.selections() == {lens: profile["id"] for lens, profile in saved.items()}
    changed = set_points(saved["20x"], "20x", points()[:3])
    reloaded.save(changed)
    assert reloaded.selected("5x") == saved["5x"]
    assert reloaded.selected("50x") == saved["50x"]
    assert not calibration_complete(reloaded.selected("20x"))
    with pytest.raises(ValueError, match="calibrated"):
        reloaded.select(saved["20x"]["id"], "20x")
    reloaded.delete(saved["20x"]["id"])
    assert reloaded.selections() == {
        "5x": saved["5x"]["id"],
        "20x": None,
        "50x": saved["50x"]["id"],
    }
    with pytest.raises(ValueError, match="calibrated"):
        reloaded.select(saved["5x"]["id"], "50x")


def test_previous_combined_profiles_and_selection_are_read_without_rewriting(tmp_path):
    store = CalibrationProfileStore(tmp_path, "xy")
    previous = combined()
    path = tmp_path / "profiles" / (previous["id"] + ".json")
    path.parent.mkdir()
    raw = json.dumps(previous).encode()
    path.write_bytes(raw)
    selection = tmp_path / "selection.json"
    old_selection = json.dumps({"profile_id": previous["id"]}).encode()
    selection.write_bytes(old_selection)
    assert store.selections() == dict.fromkeys(("5x", "20x", "50x"), previous["id"])
    assert store.list()[0]["combined"]
    assert all(store.list()[0]["complete_by_objective"].values())
    draft = separate_objective(store.load(previous["id"]), "20x")
    assert draft["objective"] == "20x" and set(draft["lenses"]) == {"20x"}
    assert draft["id"] != previous["id"]
    saved = store.save(draft)
    assert path.read_bytes() == raw and selection.read_bytes() == old_selection
    store.select(saved["id"], "20x")
    assert store.selections() == {"5x": previous["id"], "20x": saved["id"], "50x": previous["id"]}
    uploaded = store.upload(raw, "50x")
    assert uploaded["objective"] == "50x" and set(uploaded["lenses"]) == {"50x"}
    assert path.read_bytes() == raw


def test_pending_fit_survives_save_upload_and_requires_explicit_calculation(tmp_path):
    store = CalibrationProfileStore(tmp_path, "xy")
    draft = set_points(new_calibration("xy", bindings=bindings()), "5x", points())
    saved = store.save(draft)
    assert store.load(saved["id"])["lenses"]["5x"]["fit"] is None
    uploaded = store.upload(json.dumps(saved).encode())
    assert uploaded["lenses"]["5x"]["fit"] is None
    with pytest.raises(ValueError, match="Calibrate"):
        store.select(uploaded["id"])
    fitted = calculate_profile(uploaded, "5x")
    assert fitted["lenses"]["5x"]["fit"]["ready"]
    changed = set_points(fitted, "5x", points())
    assert changed["lenses"]["5x"]["fit"] is None


def test_upload_recomputes_diagnostics_and_refuses_mixed_objectives(tmp_path):
    store = CalibrationProfileStore(tmp_path, "xy")
    profile = calibrated()
    profile["lenses"]["5x"]["fit"]["matrix_px_per_rotation"] = [[999, 0], [0, 999]]
    uploaded = store.upload(json.dumps(profile).encode())
    assert uploaded["lenses"]["5x"]["fit"] == calibrated()["lenses"]["5x"]["fit"]
    profile["lenses"]["20x"] = copy.deepcopy(profile["lenses"]["5x"])
    with pytest.raises(ValueError, match="only its selected objective"):
        validate_calibration(profile)


def test_delete_failure_restores_all_selections(tmp_path, monkeypatch):
    store = CalibrationProfileStore(tmp_path, "xy")
    saved = {lens: store.save(calibrated(lens)) for lens in ("5x", "20x")}
    for lens, profile in saved.items():
        store.select(profile["id"], lens)
    previous = store.selections()
    path_class = type(tmp_path)
    original = path_class.unlink

    def fail(path, *args, **kwargs):
        if path.name == saved["5x"]["id"] + ".json":
            raise OSError("busy")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(path_class, "unlink", fail)
    with pytest.raises(OSError):
        store.delete(saved["5x"]["id"])
    assert store.selections() == previous


def test_switching_objectives_preserves_drafts_and_requires_matching_camera(manual):
    manager, adapter = manual
    first = six_points(manager, adapter)["calibration"]["xy"]["draft"]
    switched = manager.mutate("page", "profile/objective", {"kind": "xy", "objective": "20x"})
    assert switched["calibration"]["xy"]["objective"] == "20x"
    assert switched["observation"] is None
    with pytest.raises(ValueError, match="differs from the XY profile"):
        run(manager, "capture", {"kind": "xy"})
    adapter.lens = 2
    second = record(manager, adapter, 1, 2)["calibration"]["xy"]["draft"]
    assert set(second["lenses"]) == {"20x"}
    manager.mutate("page", "profile/objective", {"kind": "xy", "objective": "5x"})
    assert manager.state("page")["calibration"]["xy"]["draft"] == first
    manager.mutate("page", "profile/objective", {"kind": "xy", "objective": "20x"})
    assert manager.state("page")["calibration"]["xy"]["draft"] == second
    adapter.revision += 1
    with pytest.raises(ValueError, match="stage reference changed"):
        run(manager, "capture", {"kind": "xy"})
    assert not adapter.commands


def test_wrong_objective_capture_is_not_saved(manual):
    manager, adapter = manual
    original = adapter.capture

    def wrong(check):
        result = original(check)
        result["objective"] = "20x"
        return result

    adapter.capture = wrong
    state = run(manager, "capture", {"kind": "xy"})
    assert state["operation"]["status"] == "failed"
    assert state["observation"] is None
    assert state["calibration"]["xy"]["draft"]["lenses"] == {}


def test_warning_calibration_is_persistent_result_without_device_commands(manual):
    manager, adapter = manual
    six_points(manager, adapter)
    data = manager.state("page")["calibration"]["xy"]["draft"]["lenses"]["5x"]["points"][-1]
    manager.mutate(
        "page",
        "calibration/point-edit",
        {"objective": "5x", "id": data["id"], "pixel": [data["pixel"][0] + 50, data["pixel"][1]]},
    )
    adapter.control = False
    state = manager.mutate("page", "calibration/fit", {"objective": "5x"})
    assert state["operation"]["status"] == "completed"
    fit = state["calibration"]["xy"]["progress"]["5x"]["fit"]
    assert fit["error_code"] == "residual_too_large"
    assert fit["ready"] and fit["severity"] == "warning"
    assert fit["error_type"] and fit["mitigation"]
    assert len(fit["residuals_px"]) == 6
    assert max(fit["residuals_px"]) == fit["max_px"]
    assert manager.state("page")["calibration"]["xy"]["progress"]["5x"]["fit"] == fit
    assert not adapter.moves and not adapter.commands


def test_insufficient_points_and_axis_spread_have_specific_mitigation():
    fit = fit_points(points()[:2])
    assert fit["error_code"] == "insufficient_points" and "4" in fit["mitigation"]
    rows = points()[:4]
    for row in rows:
        row["position_rotations"]["y"] = 7
    fit = fit_points(rows)
    assert fit["error_code"] == "insufficient_axis_spread"
    assert "both X and Y" in fit["mitigation"]


def test_editing_old_bundle_only_creates_requested_lens(manual):
    manager, _ = manual
    old = manager.stores["xy"].save(combined())
    state = manager.mutate(
        "page", "profile/load", {"kind": "xy", "objective": "50x", "id": old["id"]}
    )
    draft = state["calibration"]["xy"]["draft"]
    assert draft["id"] != old["id"] and draft["objective"] == "50x"
    assert state["calibration"]["xy"]["loaded_revision"] is None
    assert set(draft["lenses"]) == {"50x"}
    manager.mutate("page", "profile/save", {"kind": "xy", "objective": "50x"})
    assert manager.stores["xy"].load(old["id"]) == old
