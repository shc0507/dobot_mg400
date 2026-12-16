"""Sequential offsets preserve historical profiles and recorded coordinate evidence."""

import copy
import json

import pytest
from test_sample_search_offset_positions import record
from test_sample_search_offset_positions import rig as rig

from orchestrator.sample_search.calibration_profiles import (
    edit_offset_position,
    edit_offset_value,
    new_calibration,
    set_offset_pairs,
    validate_calibration,
)
from orchestrator.sample_search.offset_positions import offset_between, sequential_progress


def positioned_profile(rig):
    for lens, x, y in (("5x", 1, 2), ("20x", 1.1, 2.2), ("50x", 1.4, 2.5)):
        value = record(rig, lens, x, y)
    return value["calibration"]["offset"]["draft"]


@pytest.mark.parametrize("version", [1, 4, 5])
def test_versioned_offsets_have_same_physical_change_and_old_profiles_stay_unchanged(rig, version):
    manager, adapter = rig
    profile = positioned_profile(rig)
    if version == 1:
        bindings = adapter.capture("page", lambda: None)["bindings"] | {"insert_rotations": 3}
        profile = new_calibration("offset")
        profile.update(schema_version=1, bindings=bindings, lenses={})
        profile.pop("positions")
        for lens, xy in (("20x", [1.1, 2.2]), ("50x", [1.4, 2.5])):
            profile = set_offset_pairs(
                profile, lens, [{"base_5x_rotations": [1, 2], "lens_rotations": xy}]
            )
    else:
        profile["schema_version"] = version
        profile = validate_calibration(profile)
    store = manager.stores["offset"]
    saved = store.save(profile)
    path = store.root / "profiles" / (saved["id"] + ".json")
    original_bytes = path.read_bytes()
    original = copy.deepcopy(saved)
    loaded = manager.mutate("page", "profile/load", {"kind": "offset", "id": saved["id"]})
    value = loaded["calibration"]["offset"]
    assert value["draft"] == original
    assert value["progress"]["50x"]["offset_rotations"] == pytest.approx([0.3, 0.3])
    assert value["progress"]["50x"]["reference_objective"] == "20x"
    assert value["progress"]["50x"]["fit"]["reference_objective"] == "20x"
    assert saved["lenses"]["50x"]["fit"]["offset_rotations"] == pytest.approx(
        [0.3, 0.3] if version == 5 else [0.4, 0.5]
    )
    for source, destination, expected in (
        ("5x", "20x", [0.1, 0.2]),
        ("20x", "50x", [0.3, 0.3]),
        ("5x", "50x", [0.4, 0.5]),
        ("50x", "20x", [-0.3, -0.3]),
        ("50x", "5x", [-0.4, -0.5]),
    ):
        assert offset_between(saved, source, destination) == pytest.approx(expected)
    store.select(saved["id"])
    assert store.export(saved["id"]) == original
    assert store.selected() == original
    assert path.read_bytes() == original_bytes
    copied = store.upload(json.dumps(original).encode())
    assert copied["schema_version"] == version and copied["lenses"] == original["lenses"]
    resaved = store.save(saved)
    assert resaved["schema_version"] == version and resaved["lenses"] == original["lenses"]
    assert saved == original


@pytest.mark.parametrize("lens", ["5x", "20x", "50x"])
def test_edit_promotes_schema4_once_and_recalculates_adjacent_offsets(rig, lens):
    profile = positioned_profile(rig)
    profile["schema_version"] = 4
    old = validate_calibration(profile)
    original = copy.deepcopy(old)
    edited = edit_offset_position(old, lens, {"x": 1.3, "y": 1.7})
    assert edited["schema_version"] == 5 and edited["legacy_profile"] == original
    expected = {
        "5x": {"20x": [-0.2, 0.5], "50x": [0.3, 0.3]},
        "20x": {"20x": [0.3, -0.3], "50x": [0.1, 0.8]},
        "50x": {"20x": [0.1, 0.2], "50x": [0.2, -0.5]},
    }
    for target, offset in expected[lens].items():
        assert edited["lenses"][target]["fit"]["offset_rotations"] == pytest.approx(offset)
    assert (
        edited["positions"][lens]["original_position_rotations"]
        == old["positions"][lens]["position_rotations"]
    )
    twice = edit_offset_position(edited, lens, {"x": 1.5, "y": 1.6})
    assert twice["legacy_profile"] == original
    assert validate_calibration(twice) == twice and old == original
    saved = rig[0].stores["offset"].save(twice)
    assert rig[0].stores["offset"].load(saved["id"]) == saved


def test_50x_offset_edit_requires_20x_base_and_can_save_incomplete_draft(rig):
    manager, adapter = rig
    record(rig, "5x", 1, 2)
    profile = record(rig, "50x", 1.4, 2.5)["calibration"]["offset"]["draft"]
    with pytest.raises(ValueError, match="Record the 20x position"):
        edit_offset_value(profile, "50x", [0.2, -0.1])
    manager.mutate("page", "profile/new", {"kind": "offset"})
    record(rig, "20x", 1.1, 2.2)
    profile = record(rig, "50x", 1.4, 2.5)["calibration"]["offset"]["draft"]
    changed = edit_offset_value(profile, "50x", [0.2, -0.1])
    assert "5x" not in changed["positions"]
    assert changed["positions"]["50x"]["position_rotations"] == pytest.approx(
        {"x": 1.3, "y": 2.1, "insert": 3}
    )
    progress = sequential_progress(changed)
    assert progress["50x"]["ready"] and not progress["20x"]["ready"]
    saved = manager.stores["offset"].save(changed)
    assert manager.stores["offset"].load(saved["id"]) == saved
    assert adapter.moves == adapter.commands == adapter.stops == []


@pytest.mark.parametrize("reference", [None, "5x", "50x", [], 20])
def test_50x_value_edit_refuses_old_or_invalid_reference_without_mutation(rig, reference):
    manager, adapter = rig
    profile = copy.deepcopy(positioned_profile(rig))
    request = {"objective": "50x", "offset_rotations": [0.4, 0.5]}
    if reference is not None:
        request["reference_objective"] = reference
    with pytest.raises(ValueError, match="Refresh the page"):
        manager.mutate("page", "offset/value-edit", request)
    assert manager.state("page")["calibration"]["offset"]["draft"] == profile
    assert adapter.moves == adapter.commands == []
