"""Persistence, image validation, and isolation for external reference sets."""

import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image, PngImagePlugin

from orchestrator.sample_search import reference_sets
from orchestrator.sample_search.reference_sets import (
    ReferenceRevisionConflict,
    ReferenceSetStore,
    decode_image,
)


def image_bytes(size=(20, 10), *, format="PNG", color="red", **options):
    data = io.BytesIO()
    with Image.new("RGB", size, color) as image:
        image.save(data, format=format, **options)
    return data.getvalue()


def populated(store, objective="5x"):
    value = store.create("Reference", "chip-1")
    return store.update(value["id"], value["revision"], objective=objective, image=image_bytes())


def test_reference_crud_survives_restart_and_returns_independent_data(tmp_path):
    store = ReferenceSetStore(tmp_path)
    value = populated(store)
    image_id = value["lenses"]["5x"]["image_id"]
    assert len(value["id"]) == len(value["revision"]) == len(image_id) == 32
    assert value["schema_version"] == 1
    assert value["lenses"]["5x"] == {
        "image_id": image_id,
        "width": 20,
        "height": 10,
        "anchor": [10, 5],
        "roi": [0, 0, 20, 10],
        "exclusions": [],
    }
    restarted = ReferenceSetStore(tmp_path)
    assert restarted.list() == [value]
    assert restarted.load(value["id"]) == value
    value["lenses"]["5x"]["anchor"] = [-1, -1]
    assert restarted.load(value["id"])["lenses"]["5x"]["anchor"] == [10, 5]
    updated = restarted.update(value["id"], value["revision"], name=" Renamed ", chip_id="")
    assert updated["name"] == "Renamed" and updated["chip_id"] == ""
    assert updated["created_at"] == value["created_at"]
    assert updated["revision"] != value["revision"]
    restarted.delete(updated["id"], updated["revision"])
    assert restarted.list() == []
    with pytest.raises(FileNotFoundError):
        restarted.load(updated["id"])
    with pytest.raises(FileNotFoundError):
        restarted.image_path(image_id)


def test_default_name_and_partial_sets(tmp_path):
    store = ReferenceSetStore(tmp_path)
    value = store.create("   ")
    assert value["name"] == "Reference " + value["created_at"][:10]
    assert value["chip_id"] == "" and value["lenses"] == {}
    assert store.load(value["id"]) == value


def test_replacing_one_objective_preserves_other_lenses_and_cleans_old_image(tmp_path):
    store = ReferenceSetStore(tmp_path)
    value = populated(store)
    first_image = store.image_path(value["lenses"]["5x"]["image_id"])
    for objective in ("20x", "50x"):
        value = store.update(
            value["id"],
            value["revision"],
            objective=objective,
            image=image_bytes(),
            anchor=[1, 2],
            roi=[1, 1, 5, 5],
            exclusions=[[2, 2, 1, 1]],
        )
    unchanged = {key: value["lenses"][key] for key in ("20x", "50x")}
    updated = store.update(
        value["id"], value["revision"], objective="5x", image=image_bytes((4, 6))
    )
    assert not first_image.exists()
    assert updated["lenses"]["5x"]["anchor"] == [2, 3]
    assert updated["lenses"]["5x"]["roi"] == [0, 0, 4, 6]
    assert updated["lenses"]["5x"]["exclusions"] == []
    assert {key: updated["lenses"][key] for key in unchanged} == unchanged


def test_annotation_edits_preserve_image_and_support_fractional_pixels(tmp_path):
    store = ReferenceSetStore(tmp_path)
    value = populated(store)
    path = store.image_path(value["lenses"]["5x"]["image_id"])
    original = path.read_bytes()
    updated = store.update(
        value["id"],
        value["revision"],
        objective="5x",
        anchor=[1.5, 2.25],
        roi=[0.5, 0.25, 10, 5],
        exclusions=[[4, 1, 2, 2]],
    )
    assert path.read_bytes() == original
    assert updated["lenses"]["5x"]["anchor"] == [1.5, 2.25]
    assert updated["lenses"]["5x"]["exclusions"] == [[4, 1, 2, 2]]
    updated = store.update(updated["id"], updated["revision"], objective="5x", exclusions=[])
    assert updated["lenses"]["5x"]["exclusions"] == []


def test_stale_revisions_reject_updates_and_delete_without_writes(tmp_path):
    store = ReferenceSetStore(tmp_path)
    value = populated(store)
    updated = store.update(value["id"], value["revision"], name="New name")
    with pytest.raises(ReferenceRevisionConflict, match="Reload"):
        store.update(value["id"], value["revision"], objective="5x", image=image_bytes())
    with pytest.raises(ReferenceRevisionConflict):
        store.delete(value["id"], value["revision"])
    assert store.load(value["id"]) == updated
    assert len(list((tmp_path / "images").iterdir())) == 1


def test_two_store_instances_serialize_updates(tmp_path):
    stores = [ReferenceSetStore(tmp_path), ReferenceSetStore(tmp_path)]
    value = stores[0].create("Reference")
    barrier = threading.Barrier(2)

    def update(index):
        barrier.wait()
        try:
            return stores[index].update(value["id"], value["revision"], name=f"Edit {index}")
        except ReferenceRevisionConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(update, (0, 1)))
    assert sum(result is not None for result in results) == 1
    assert stores[0].load(value["id"]) in results


def test_png_metadata_removed_and_jpeg_orientation_normalized(tmp_path):
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("private", "Do not retain")
    png = decode_image(image_bytes(pnginfo=metadata))
    assert png.mode == "RGB" and png.info == {}
    exif = Image.Exif()
    exif[274] = 6
    exif[315] = "Private author"
    jpeg = image_bytes((4, 8), format="JPEG", exif=exif)
    store = ReferenceSetStore(tmp_path)
    value = store.create("Reference")
    value = store.update(value["id"], value["revision"], objective="20x", image=jpeg)
    lens = value["lenses"]["20x"]
    assert (lens["width"], lens["height"]) == (8, 4)
    assert lens["anchor"] == [4, 2] and lens["roi"] == [0, 0, 8, 4]
    with Image.open(store.image_path(lens["image_id"])) as saved:
        assert saved.format == "PNG" and saved.mode == "RGB"
        assert saved.size == (8, 4) and saved.info == {} and not saved.getexif()


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not an image",
        b"<svg></svg>",
        "image",
        image_bytes(format="GIF"),
        image_bytes(format="BMP"),
        image_bytes()[:40],
    ],
)
def test_invalid_uploads_leave_set_and_images_unchanged(tmp_path, data):
    store = ReferenceSetStore(tmp_path)
    value = populated(store)
    with pytest.raises(ValueError):
        store.update(value["id"], value["revision"], objective="5x", image=data)
    assert store.load(value["id"]) == value
    assert len(list((tmp_path / "images").iterdir())) == 1


def test_animated_and_multipage_images_rejected():
    for format in ("PNG", "TIFF", "GIF"):
        with pytest.raises(ValueError):
            decode_image(
                image_bytes(
                    format=format, save_all=True, append_images=[Image.new("RGB", (20, 10), "blue")]
                )
            )


def test_upload_byte_and_pixel_limits_and_decompression_bombs(monkeypatch):
    with pytest.raises(ValueError, match="20 MiB"):
        decode_image(b"x" * (reference_sets.MAX_IMAGE_BYTES + 1))
    monkeypatch.setattr(reference_sets, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ValueError, match="40 million"):
        decode_image(image_bytes())
    monkeypatch.setattr(reference_sets, "MAX_IMAGE_PIXELS", 40_000_000)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ValueError, match="safe decoded"):
        decode_image(image_bytes())
    with pytest.raises(ValueError, match="safe decoded"):
        decode_image(image_bytes((30, 30)))


@pytest.mark.parametrize(
    "changes",
    [
        {"anchor": [-1, 0]},
        {"anchor": [20, 0]},
        {"anchor": [0, 10]},
        {"anchor": [True, 0]},
        {"anchor": [float("nan"), 0]},
        {"anchor": [float("inf"), 0]},
        {"anchor": [10**1000, 0]},
        {"anchor": [1]},
        {"anchor": "1,2"},
        {"roi": [-1, 0, 2, 2]},
        {"roi": [0, 0, 0, 2]},
        {"roi": [0, 0, 21, 10]},
        {"roi": [0, 0, 20, -1]},
        {"roi": [0, 0, float("nan"), 2]},
        {"exclusions": [[19, 0, 2, 2]]},
        {"exclusions": [[0, -1, 2, 2]]},
        {"exclusions": [[0, 0, 0, 2]]},
        {"exclusions": [[0, 0, True, 2]]},
        {"exclusions": "mask"},
        {"exclusions": [[0, 0, 1, 1]] * 33},
        {"roi": [0, 0, 5, 5]},
        {"exclusions": [[9, 4, 2, 2]]},
    ],
)
def test_invalid_annotations_leave_existing_reference_unchanged(tmp_path, changes):
    store = ReferenceSetStore(tmp_path)
    value = populated(store)
    with pytest.raises(ValueError):
        store.update(value["id"], value["revision"], objective="5x", **changes)
    assert store.load(value["id"]) == value


def test_annotation_failure_with_new_image_does_not_write_orphans(tmp_path):
    store = ReferenceSetStore(tmp_path)
    value = store.create("Reference")
    with pytest.raises(ValueError):
        store.update(
            value["id"], value["revision"], objective="5x", image=image_bytes(), roi=[0, 0, -1, 2]
        )
    assert list((tmp_path / "images").iterdir()) == []
    assert store.load(value["id"]) == value


@pytest.mark.parametrize(
    "identifier",
    ["../outside", "/outside", "C:\\outside", "a" * 31, "A" * 32, "a" * 32 + ".png", None],
)
def test_ids_cannot_escape_storage(tmp_path, identifier):
    store = ReferenceSetStore(tmp_path)
    for operation in (store.load, store.image_path):
        with pytest.raises(ValueError):
            operation(identifier)


def test_missing_objective_or_image_and_invalid_metadata_rejected(tmp_path):
    store = ReferenceSetStore(tmp_path)
    value = store.create("Reference")
    for changes in (
        {"anchor": [1, 1]},
        {"objective": "10x", "image": image_bytes()},
        {"objective": "5x", "anchor": [1, 1]},
        {"name": ""},
        {"chip_id": "x\n"},
        {"name": "x" * 201},
    ):
        with pytest.raises(ValueError):
            store.update(value["id"], value["revision"], **changes)
    with pytest.raises(ValueError):
        store.update(value["id"], None, name="Name")


def test_reference_count_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(reference_sets, "MAX_SETS", 2)
    store = ReferenceSetStore(tmp_path)
    first, second = store.create("First"), store.create("Second")
    with pytest.raises(ValueError, match="at most 2"):
        store.create("Third")
    store.delete(first["id"], first["revision"])
    assert store.create("Third")["id"] != second["id"]


def test_failed_metadata_write_retains_previous_reference_and_cleans_new_image(
    tmp_path, monkeypatch
):
    store = ReferenceSetStore(tmp_path)
    value = populated(store)
    before = set((tmp_path / "images").iterdir())
    original_write = store._write

    def fail_json(path, data):
        if path.suffix == ".json":
            raise OSError("disk full")
        original_write(path, data)

    monkeypatch.setattr(store, "_write", fail_json)
    with pytest.raises(OSError, match="disk full"):
        store.update(value["id"], value["revision"], objective="5x", image=image_bytes())
    assert store.load(value["id"]) == value
    assert set((tmp_path / "images").iterdir()) == before
    assert list(tmp_path.rglob("*.tmp")) == []


def test_delete_preserves_shared_images_and_unrelated_files(tmp_path):
    store = ReferenceSetStore(tmp_path)
    first, second = populated(store), store.create("Second")
    second["lenses"] = first["lenses"]
    (tmp_path / "sets" / (second["id"] + ".json")).write_text(json.dumps(second), encoding="utf-8")
    image_path = store.image_path(first["lenses"]["5x"]["image_id"])
    foreign = tmp_path / "images" / ("f" * 32 + ".png")
    foreign.write_bytes(b"other task")
    store.delete(first["id"], first["revision"])
    assert image_path.exists() and foreign.read_bytes() == b"other task"
    store.delete(second["id"], second["revision"])
    assert not image_path.exists() and foreign.exists()


def test_unreadable_record_prevents_unsafe_image_cleanup(tmp_path):
    store = ReferenceSetStore(tmp_path)
    value = populated(store)
    path = store.image_path(value["lenses"]["5x"]["image_id"])
    (tmp_path / "sets" / ("f" * 32 + ".json")).write_text("corrupt", encoding="utf-8")
    store.delete(value["id"], value["revision"])
    assert path.exists()


def test_invalid_saved_record_is_not_loaded_or_listed(tmp_path):
    store = ReferenceSetStore(tmp_path)
    value = populated(store)
    path = tmp_path / "sets" / (value["id"] + ".json")
    value["lenses"]["5x"]["image_id"] = "../outside"
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(ValueError):
        store.load(value["id"])
    assert store.list() == []


def make_symlink(path, target, *, directory=False):
    try:
        path.symlink_to(target, target_is_directory=directory)
    except OSError as error:
        pytest.skip(f"Host does not permit symlink creation: {error}")


def test_storage_rejects_symlinked_roots_and_subdirectories(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    linked = tmp_path / "linked"
    make_symlink(linked, outside, directory=True)
    with pytest.raises(ValueError, match="symbolic"):
        ReferenceSetStore(linked)
    root = tmp_path / "store"
    store = ReferenceSetStore(root)
    (root / "images").rmdir()
    make_symlink(root / "images", outside, directory=True)
    with pytest.raises(ValueError, match="symbolic"):
        store.create("Reference")
    assert list(outside.iterdir()) == []


def test_image_symlink_is_not_read_or_deleted(tmp_path):
    store = ReferenceSetStore(tmp_path / "store")
    value = populated(store)
    image_id = value["lenses"]["5x"]["image_id"]
    path = store.image_path(image_id)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"do not change")
    path.unlink()
    make_symlink(path, outside)
    with pytest.raises(ValueError, match="symbolic"):
        store.image_path(image_id)
    store.delete(value["id"], value["revision"])
    assert outside.read_bytes() == b"do not change" and path.is_symlink()
