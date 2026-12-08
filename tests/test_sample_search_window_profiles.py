"""Persistent search-window geometry and optimistic profile edits."""

import copy
import json

import pytest

from orchestrator.sample_search.window_profiles import (
    WindowProfileStore,
    complete,
    new_profile,
    set_corner,
    validate_profile,
)


def corner(x, y):
    return {
        "position_rotations": {"x": x, "y": y, "insert": 3},
        "captured_at": "2026-12-07T12:00:00Z",
        "bindings": {
            "stage_instance": "stage-instance",
            "stage_reference_revision": 4,
            "stage_stop_epoch": 2,
            "microscope_instance": "microscope-instance",
            "objective": "5x",
        },
    }


def profile():
    draft = set_corner(new_profile(), "a", corner(4, 1))
    return set_corner(draft, "b", corner(2, 6))


def test_window_normalizes_opposite_corners_without_rewriting_evidence():
    value = profile()
    assert complete(value)
    assert value["bounds"] == {"x": [2, 4], "y": [1, 6]}
    assert value["corners"]["a"] == corner(4, 1)
    assert value["corners"]["b"] == corner(2, 6)
    imported = set_corner(value, "a", corner(-100, 900))
    assert complete(imported)  # Current equipment travel is checked when starting a search.


@pytest.mark.parametrize("positions", [[], [(1, 1)], [(1, 1), (1, 2)], [(1, 1), (2, 1)]])
def test_incomplete_geometry_is_a_saveable_draft_not_selectable(tmp_path, positions):
    store, draft = WindowProfileStore(tmp_path), new_profile()
    for slot, pose in zip(("a", "b"), positions):
        draft = set_corner(draft, slot, corner(*pose))
    saved = store.save(draft)
    assert not complete(saved) and saved["bounds"] is None
    assert store.list()[0]["complete"] is False
    with pytest.raises(ValueError, match="opposite corners"):
        store.select(saved["id"])


def test_window_edit_conflict_copy_upload_selection_delete_and_restart(tmp_path):
    store = WindowProfileStore(tmp_path)
    original = store.save(profile())
    store.select(original["id"])
    store = WindowProfileStore(tmp_path)
    assert store.selected() == original
    changed = set_corner(original, "b", corner(2, 7))
    edited = store.save(changed, original["revision"])
    assert edited["id"] == original["id"] and edited["revision"] != original["revision"]
    assert store.selected() == edited
    with pytest.raises(ValueError, match="changed since"):
        store.save(original, original["revision"])
    copied = store.save(edited, as_new=True)
    uploaded = store.upload(json.dumps(edited).encode())
    assert len({copied["id"], edited["id"], uploaded["id"]}) == 3
    assert uploaded["corners"] == edited["corners"]
    assert store.export(copied["id"]) == copied
    store.delete(edited["id"])
    assert store.selected() is None
    with pytest.raises(ValueError, match="deleted"):
        store.save(edited, edited["revision"])
    assert not list(tmp_path.rglob("*.tmp"))


@pytest.mark.parametrize("value", [float("inf"), float("nan"), True, None, "1"])
def test_window_rejects_invalid_measurements(value):
    item = corner(value, 1)
    with pytest.raises(ValueError):
        set_corner(new_profile(), "a", item)


def test_import_rejects_fabricated_bounds_and_other_profile_formats(tmp_path):
    store = WindowProfileStore(tmp_path)
    bad = profile()
    bad["bounds"]["x"][0] = 0
    with pytest.raises(ValueError, match="do not agree"):
        store.upload(json.dumps(bad).encode())
    bad = profile()
    bad["format"] = "sample-search.calibration-profile"
    with pytest.raises(ValueError, match="Unsupported"):
        store.upload(json.dumps(bad).encode())


@pytest.mark.parametrize(
    "payload",
    [b'{"a":1,"a":2}', b"[]", b"{}", b"\xff", b" " * 262145],
    ids=["duplicate", "array", "empty", "encoding", "oversize"],
)
def test_window_rejects_invalid_uploads(tmp_path, payload):
    with pytest.raises(ValueError):
        WindowProfileStore(tmp_path).upload(payload)


def test_failed_atomic_window_write_preserves_previous_profile(tmp_path, monkeypatch):
    store = WindowProfileStore(tmp_path)
    saved = store.save(profile())

    def fail(*args):
        raise OSError("disk failed")

    monkeypatch.setattr("orchestrator.sample_search.profiles.os.replace", fail)
    with pytest.raises(OSError):
        store.save(saved, saved["revision"])
    assert store.load(saved["id"]) == saved
    assert not list(tmp_path.rglob("*.tmp"))


def test_removing_corner_only_changes_draft_geometry():
    saved = profile()
    before = copy.deepcopy(saved)
    changed = set_corner(saved, "a", None)
    assert not complete(changed) and changed["bounds"] is None
    assert saved == before
    assert validate_profile(changed) == changed
