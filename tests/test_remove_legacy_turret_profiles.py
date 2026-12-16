"""Author: Mark. Legacy cleanup is explicit and confined to turret profiles."""

import importlib.util
import json
import os
from pathlib import Path

import pytest

from microscope.encoder_profile import new_profile
from microscope.turret_calibration import new_alignment_profile

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/remove_legacy_turret_profiles.py"
SPEC = importlib.util.spec_from_file_location("remove_legacy_turret_profiles", SCRIPT)
cleanup_script = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cleanup_script)


def write_profile(root, *, encoder=False, value=None):
    root.mkdir(exist_ok=True)
    value = value or (
        new_profile("Encoder") if encoder else new_alignment_profile("Legacy", "side")
    )
    path = root / (value["profile_id"] + ".json")
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def select(root, path):
    selection = root / "selection.json"
    selection.write_text(json.dumps({"ever_selected": True, "profile_id": path.stem}))
    return selection


def test_dry_run_lists_only_legacy_and_never_mutates(tmp_path):
    root = tmp_path / "turret_profiles"
    old = write_profile(root)
    new = write_profile(root, encoder=True)
    pointer = select(root, old)
    before = {path: path.read_bytes() for path in (old, new, pointer)}
    report = cleanup_script.cleanup(root)
    assert report["mode"] == "dry_run" and not report["blocked"]
    assert report["profiles"] == 1 and report["candidates"][0]["id"] == old.stem
    assert not report["deleted"] and not report["selection_cleared"]
    assert all(path.read_bytes() == value for path, value in before.items())


def test_apply_removes_embedded_images_and_clears_only_matching_selection(tmp_path):
    from test_microscope_single_capture_profile import focused_profile

    root = tmp_path / "turret_profiles"
    old = write_profile(root, value=focused_profile())
    new = write_profile(root, encoder=True)
    pointer = select(root, old)
    data = new.read_bytes()
    report = cleanup_script.cleanup(root, apply=True)
    assert not report["blocked"] and report["images"] == 4
    assert not old.exists() and new.read_bytes() == data
    assert report["deleted"][0]["images"] == 4
    assert json.loads(pointer.read_text()) == {"ever_selected": True, "profile_id": None}
    assert "preview_jpeg" not in json.dumps(report)


def test_encoder_selection_and_other_calibration_folders_are_unchanged(tmp_path):
    root = tmp_path / "turret_profiles"
    old = write_profile(root)
    new = write_profile(root, encoder=True)
    pointer = select(root, new)
    original = pointer.read_bytes()
    outside = tmp_path / "xy_profiles"
    external = write_profile(outside)
    nested = write_profile(root / "lens_offsets")
    report = cleanup_script.cleanup(root, apply=True)
    assert not report["blocked"] and not old.exists()
    assert pointer.read_bytes() == original and not report["selection_cleared"]
    assert external.exists() and nested.exists()


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5, 6])
def test_each_valid_legacy_schema_is_removed(tmp_path, version):
    root = tmp_path / "turret_profiles"
    value = new_alignment_profile("Legacy", "side")
    value["schema_version"] = version
    if version == 1:
        value["reference"] = {"dictionary": value.pop("dictionary"), "id": 35, "side_mm": 30.0}
    elif version == 3:
        value.update(clearance_captures={}, safe_objective_id=0, focus_response=None)
    elif version == 5:
        value["initial_5x_capture"] = None
    path = write_profile(root, value=value)
    report = cleanup_script.cleanup(root, apply=True)
    assert not report["blocked"] and not path.exists()


@pytest.mark.parametrize("invalid", ["broken", '{"schema_version":99}', '{"x":1,"x":2}'])
def test_unknown_or_malformed_profile_blocks_all_mutations(tmp_path, invalid):
    root = tmp_path / "turret_profiles"
    old = write_profile(root)
    pointer = select(root, old)
    bad = root / ("f" * 32 + ".json")
    bad.write_text(invalid)
    before = pointer.read_bytes()
    report = cleanup_script.cleanup(root, apply=True)
    assert report["blocked"] and not report["deleted"]
    assert old.exists() and bad.exists() and pointer.read_bytes() == before


def test_wrong_directory_and_mismatched_id_are_blocked(tmp_path):
    wrong = tmp_path / "xy_profiles"
    path = write_profile(wrong)
    assert cleanup_script.cleanup(wrong, apply=True)["blocked"]
    assert path.exists()
    root = tmp_path / "turret_profiles"
    path = write_profile(root)
    renamed = path.with_name("f" * 32 + ".json")
    path.rename(renamed)
    report = cleanup_script.cleanup(root, apply=True)
    assert report["blocked"][0]["reason"] == "profile_id_does_not_match_filename"
    assert renamed.exists()


def test_invalid_selection_blocks_deletion(tmp_path):
    root = tmp_path / "turret_profiles"
    path = write_profile(root)
    (root / "selection.json").write_text('{"profile_id":"../escape"}')
    report = cleanup_script.cleanup(root, apply=True)
    assert report["blocked"] and path.exists()


def test_hardlinked_profile_is_not_removed(tmp_path):
    root = tmp_path / "turret_profiles"
    path = write_profile(root)
    external = tmp_path / "outside.json"
    os.link(path, external)
    report = cleanup_script.cleanup(root, apply=True)
    assert report["blocked"][0]["reason"] == "linked_or_nonregular_file"
    assert path.exists() and external.exists()


def test_symlink_is_refused_without_following_target(tmp_path):
    root = tmp_path / "turret_profiles"
    target = write_profile(root)
    linked = root / ("f" * 32 + ".json")
    try:
        linked.symlink_to(target)
    except OSError:
        pytest.skip("Creating symlinks is unavailable in this test environment")
    report = cleanup_script.cleanup(root, apply=True)
    assert report["blocked"] and target.exists() and linked.is_symlink()


@pytest.mark.parametrize("linked_directory", [False, True])
def test_reported_link_is_blocked_before_any_write(tmp_path, monkeypatch, linked_directory):
    root = tmp_path / "turret_profiles"
    path = write_profile(root)
    linked = root if linked_directory else path
    original = cleanup_script._link
    monkeypatch.setattr(cleanup_script, "_link", lambda value: value == linked or original(value))
    report = cleanup_script.cleanup(root, apply=True)
    assert report["blocked"] and not report["deleted"] and path.exists()


def test_changed_file_blocks_plan_before_any_write(tmp_path, monkeypatch):
    root = tmp_path / "turret_profiles"
    path = write_profile(root)
    original = cleanup_script._read
    calls = 0

    def changed(candidate):
        nonlocal calls
        calls += 1
        if calls == 2:
            candidate.write_text("{}")
        return original(candidate)

    monkeypatch.setattr(cleanup_script, "_read", changed)
    report = cleanup_script.cleanup(root, apply=True)
    assert report["blocked"] and not report["deleted"] and path.exists()


def test_cli_requires_explicit_folder_and_reports_no_profile_content(tmp_path, capsys):
    with pytest.raises(SystemExit):
        cleanup_script.main([])
    capsys.readouterr()
    root = tmp_path / "turret_profiles"
    path = write_profile(root)
    assert cleanup_script.main(["--profiles-dir", str(root)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "dry_run" and path.exists()
    assert "Legacy" not in json.dumps(report)
