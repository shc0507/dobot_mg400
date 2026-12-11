"""Operation target profiles are durable and isolated from calibration images."""

import pytest
from test_sample_search_references import image_bytes, populated

from orchestrator.sample_search.reference_sets import ReferenceRevisionConflict, ReferenceSetStore
from orchestrator.sample_search.search_image_profiles import SearchImageProfileStore


def test_operation_profile_groups_three_images_and_survives_restart(tmp_path):
    store = SearchImageProfileStore(tmp_path / "search-images")
    value = store.create()
    assert value["name"] == "Search Images " + value["created_at"][:10]
    assert value["lenses"] == {}
    for objective in ("5x", "20x", "50x"):
        value = store.update(
            value["id"], value["revision"], objective=objective, image=image_bytes()
        )
    restored = SearchImageProfileStore(store.root)
    assert restored.list() == [value]
    assert set(restored.load(value["id"])["lenses"]) == {"5x", "20x", "50x"}


def test_copy_keeps_shared_images_until_last_profile_deletes_them(tmp_path):
    store = SearchImageProfileStore(tmp_path)
    value = populated(store)
    image_id = value["lenses"]["5x"]["image_id"]
    duplicate = store.copy(value["id"], value["revision"])
    assert duplicate["id"] != value["id"] and duplicate["revision"] != value["revision"]
    assert duplicate["name"] == value["name"] + " copy"
    assert duplicate["lenses"] == value["lenses"]
    store.delete(value["id"], value["revision"])
    assert store.image_path(image_id).exists()
    duplicate = store.update(duplicate["id"], duplicate["revision"], name="Saved target")
    store.delete(duplicate["id"], duplicate["revision"])
    assert list((store.root / "images").iterdir()) == []


def test_remove_one_image_preserves_other_lenses_and_calibration_store(tmp_path):
    calibration = ReferenceSetStore(tmp_path / "references")
    original = populated(calibration)
    store = SearchImageProfileStore(tmp_path / "search-images")
    value = populated(store)
    value = store.update(value["id"], value["revision"], objective="20x", image=image_bytes())
    removed = value["lenses"]["5x"]["image_id"]
    changed = store.update(value["id"], value["revision"], objective="5x", remove_image=True)
    assert changed["lenses"] == {"20x": value["lenses"]["20x"]}
    assert changed["revision"] != value["revision"]
    with pytest.raises(FileNotFoundError):
        store.image_path(removed)
    assert calibration.load(original["id"]) == original
    assert calibration.image_path(original["lenses"]["5x"]["image_id"]).exists()
    with pytest.raises(FileNotFoundError):
        store.load(original["id"])


@pytest.mark.parametrize("action", ["copy", "delete", "remove"])
def test_stale_profile_revision_cannot_change_or_copy_images(tmp_path, action):
    store = SearchImageProfileStore(tmp_path)
    value = populated(store)
    changed = store.update(value["id"], value["revision"], name="New name")
    with pytest.raises(ReferenceRevisionConflict):
        if action == "remove":
            store.update(value["id"], value["revision"], objective="5x", remove_image=True)
        else:
            getattr(store, action)(value["id"], value["revision"])
    assert store.list() == [changed]


@pytest.mark.parametrize(
    "changes",
    [
        {"remove_image": "true", "objective": "5x"},
        {"remove_image": True},
        {"remove_image": True, "objective": "10x"},
        {"remove_image": True, "objective": "5x", "image": image_bytes()},
        {"remove_image": True, "objective": "5x", "anchor": [1, 1]},
        {"remove_image": True, "objective": "50x"},
        {"remove_image": True, "objective": "5x", "name": ""},
    ],
)
def test_invalid_image_removal_does_not_modify_profile(tmp_path, changes):
    store = SearchImageProfileStore(tmp_path)
    value = populated(store)
    with pytest.raises(ValueError):
        store.update(value["id"], value["revision"], **changes)
    assert store.load(value["id"]) == value
    assert store.image_path(value["lenses"]["5x"]["image_id"]).exists()
