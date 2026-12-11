"""One position per lens, recorded independently from optional centering motion."""

import copy
import json

import pytest
from test_sample_search_manager import Adapter

from orchestrator.sample_search.calibration_profiles import (
    calibration_complete,
    edit_offset_position,
    edit_offset_value,
    new_calibration,
    set_offset_pairs,
    validate_calibration,
)
from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.offset_positions import REFERENCES
from orchestrator.sample_search.profiles import RegistrationProfileStore


@pytest.fixture
def rig(tmp_path):
    adapter = Adapter()
    manager = SampleSearchManager(RegistrationProfileStore(tmp_path), adapter, demo=True)
    yield manager, adapter
    manager.close()


def record(rig, lens, x, y):
    manager, adapter = rig
    adapter.lens = {"5x": 0, "20x": 2, "50x": 3}[lens]
    adapter.position.update(x=x, y=y)
    return manager.mutate("page", "offset/record", {"objective": lens})


def test_three_positions_record_without_capture_or_xy_profile_and_persist(rig):
    manager, adapter = rig
    assert manager.state("page")["calibration"]["offset"]["recording"]["ready"]
    for lens, x, y in (("20x", 1.1, 2.2), ("5x", 1, 2), ("50x", 1.2, 2.3)):
        result = record(rig, lens, x, y)
    value = result["calibration"]["offset"]
    assert value["complete"]
    assert value["progress"]["20x"]["offset_rotations"] == pytest.approx([0.1, 0.2])
    assert value["progress"]["50x"]["offset_rotations"] == pytest.approx([0.1, 0.1])
    assert value["draft"]["schema_version"] == 5
    for lens, reference in REFERENCES.items():
        assert value["progress"][lens]["reference_objective"] == reference
        assert value["draft"]["lenses"][lens]["fit"]["reference_objective"] == reference
    assert adapter.moves == adapter.commands == adapter.stops == []
    assert adapter.serial == 0
    saved = manager.mutate("page", "profile/save", {"kind": "offset"})["calibration"]["offset"][
        "draft"
    ]
    assert manager.stores["offset"].load(saved["id"]) == saved
    manager.mutate("page", "profile/new", {"kind": "offset"})
    loaded = manager.mutate("page", "profile/load", {"kind": "offset", "id": saved["id"]})
    assert loaded["calibration"]["offset"]["positions"] == saved["positions"]
    copied = manager.stores["offset"].upload(json.dumps(saved).encode())
    assert copied["id"] != saved["id"] and copied["positions"] == saved["positions"]
    selected = manager.mutate("page", "profile/select", {"kind": "offset", "id": saved["id"]})
    assert selected["calibration"]["offset"]["compatibility"]["compatible"]


def test_rerecord_replaces_one_lens_and_recomputes_only_dependent_offsets(rig):
    for lens, x, y in (("5x", 1, 2), ("20x", 1.1, 2.2), ("50x", 1.2, 2.3)):
        result = record(rig, lens, x, y)
    prior = copy.deepcopy(result["calibration"]["offset"]["positions"])
    result = record(rig, "5x", 0.9, 1.9)["calibration"]["offset"]
    assert result["positions"]["20x"] == prior["20x"]
    assert result["positions"]["50x"] == prior["50x"]
    assert result["progress"]["20x"]["offset_rotations"] == pytest.approx([0.2, 0.3])
    assert result["progress"]["50x"]["offset_rotations"] == pytest.approx([0.1, 0.1])
    result = record(rig, "20x", 1.15, 2.25)["calibration"]["offset"]
    assert len(result["draft"]["positions"]) == 3
    assert result["progress"]["20x"]["offset_rotations"] == pytest.approx([0.25, 0.35])
    assert result["progress"]["50x"]["offset_rotations"] == pytest.approx([0.05, 0.05])


@pytest.mark.parametrize(
    "change", ["insert", "reference", "camera", "objective", "control", "busy", "fault", "moving"]
)
def test_record_requires_trusted_stationary_state_and_unchanged_collection_context(rig, change):
    manager, adapter = rig
    record(rig, "5x", 1, 2)
    if change == "insert":
        adapter.position["insert"] += 1
    elif change == "reference":
        adapter.revision += 1
    elif change == "camera":
        adapter.instance = "restarted"
    elif change == "objective":
        adapter.lens = 2
    elif change == "control":
        adapter.control = False
    elif change == "busy":
        original = adapter.microscope
        adapter.microscope = lambda: original() | {"busy": True}
    else:
        original = adapter.stage

        def stage():
            value = original()
            value["motors"][0]["fault" if change == "fault" else "mode"] = (
                "direction" if change == "fault" else "moving"
            )
            return value

        adapter.stage = stage
    before = copy.deepcopy(manager.pages["page"]["calibration"]["offset"]["draft"])
    with pytest.raises(ValueError):
        manager.mutate("page", "offset/record", {"objective": "5x"})
    assert manager.pages["page"]["calibration"]["offset"]["draft"] == before
    assert adapter.moves == adapter.commands == []


def test_legacy_single_pair_positions_survive_explicit_edit_without_repeat_trial(rig):
    manager, adapter = rig
    observed = adapter.capture("page", lambda: None)
    old = new_calibration("offset")
    old.update(schema_version=1, bindings=observed["bindings"] | {"insert_rotations": 3}, lenses={})
    old.pop("positions")
    old = set_offset_pairs(
        old, "20x", [{"base_5x_rotations": [1, 2], "lens_rotations": [1.1, 2.2]}]
    )
    saved = manager.stores["offset"].save(old)
    manager.mutate("page", "profile/load", {"kind": "offset", "id": saved["id"]})
    result = record(rig, "50x", 1.2, 2.3)["calibration"]["offset"]
    assert result["complete"]
    assert result["positions"]["20x"]["source"] == "legacy_pair"
    assert result["draft"]["legacy_profile"] == saved
    assert manager.stores["offset"].load(saved["id"]) == saved
    assert validate_calibration(result["draft"]) == result["draft"]
    old = set_offset_pairs(
        old, "50x", [{"base_5x_rotations": [1, 2], "lens_rotations": [1.2, 2.3]}]
    )
    assert calibration_complete(old)


def test_delete_coordinate_clears_readiness_but_keeps_other_positions(rig):
    manager, _ = rig
    for lens in ("5x", "20x", "50x"):
        record(rig, lens, 1, 2)
    value = manager.mutate("page", "offset/position-delete", {"objective": "20x"})["calibration"][
        "offset"
    ]
    assert not value["complete"]
    assert value["positions"]["20x"] is None
    assert value["positions"]["5x"] and value["positions"]["50x"]
    assert not value["progress"]["20x"]["ready"] and not value["progress"]["50x"]["ready"]


@pytest.mark.parametrize("field", ["locked", "fault"])
def test_global_stage_lock_or_fault_blocks_record_even_with_idle_healthy_axes(rig, field):
    manager, adapter = rig
    original = adapter.stage
    adapter.stage = lambda: original() | {field: "unknown command outcome"}
    value = manager.state("page")["calibration"]["offset"]
    assert not value["recording"]["ready"]
    with pytest.raises(ValueError, match="stage lock or fault"):
        record(rig, "5x", 1, 2)
    assert not any(manager.state("page")["calibration"]["offset"]["positions"].values())
    assert not adapter.moves and not adapter.commands


def test_stop_during_position_read_does_not_commit_a_record(rig):
    manager, adapter = rig
    original = adapter.stage

    def stopped():
        manager.cancel("page")
        return original()

    adapter.stage = stopped
    with pytest.raises(ValueError, match="cancelled"):
        record(rig, "5x", 1, 2)
    assert (
        "page" not in manager.pages
        or not manager.pages["page"]["calibration"]["offset"]["draft"]["positions"]
    )
    assert not adapter.moves and not adapter.commands


def test_legacy_distinct_trials_do_not_create_inferred_measured_positions(rig):
    manager, adapter = rig
    observed = adapter.capture("page", lambda: None)
    old = new_calibration("offset")
    old.update(schema_version=1, bindings=observed["bindings"] | {"insert_rotations": 3}, lenses={})
    old.pop("positions")
    for lens in ("20x", "50x"):
        old = set_offset_pairs(
            old,
            lens,
            [
                {"base_5x_rotations": [1, 2], "lens_rotations": [1.1, 2.2]},
                {"base_5x_rotations": [3, 4], "lens_rotations": [3.1, 4.2]},
            ],
        )
    saved = manager.stores["offset"].save(old)
    value = manager.mutate("page", "profile/load", {"kind": "offset", "id": saved["id"]})[
        "calibration"
    ]["offset"]
    assert value["complete"]
    assert not any(value["positions"].values())
    value = record(rig, "5x", 1, 2)["calibration"]["offset"]
    assert not value["complete"]
    assert value["positions"]["20x"] is None and value["positions"]["50x"] is None
    assert value["draft"]["legacy_profile"] == saved
    with pytest.raises(ValueError, match="Record this lens position"):
        manager.mutate(
            "page",
            "offset/position-edit",
            {"objective": "20x", "position_rotations": {"x": 1, "y": 2}},
        )


@pytest.mark.parametrize("lens", ["5x", "20x", "50x"])
def test_edit_coordinates_recalculates_offsets_preserves_evidence_and_saves_separately(rig, lens):
    manager, adapter = rig
    for objective, x, y in (("5x", 1, 2), ("20x", 1.1, 2.2), ("50x", 1.2, 2.3)):
        record(rig, objective, x, y)
    saved = manager.mutate("page", "profile/save", {"kind": "offset"})["calibration"]["offset"][
        "draft"
    ]
    prior = copy.deepcopy(saved)
    adapter.control = False
    adapter.lens = None
    read = adapter.stage
    adapter.stage = lambda: read() | {"connected": False, "fault": "unavailable"}
    for x, y in ((1.3, 1.7), (1.4, 1.8)):
        value = manager.mutate(
            "page",
            "offset/position-edit",
            {"objective": lens, "position_rotations": {"x": x, "y": y}},
        )["calibration"]["offset"]
        edited = value["positions"][lens]
        original = prior["positions"][lens]
        assert value["complete"]
        assert edited["position_rotations"] == {"x": x, "y": y, "insert": 3}
        assert edited["source"] == "operator_edit"
        assert edited["original_source"] == "operator_record"
        assert edited["original_position_rotations"] == original["position_rotations"]
        assert edited["recorded_at"] == original["recorded_at"]
        assert edited["bindings"] == original["bindings"]
        assert edited["edited_at"] and value["draft"]["bindings"] == prior["bindings"]
        for other in set(("5x", "20x", "50x")) - {lens}:
            assert value["positions"][other] == prior["positions"][other]
        for other in ("5x", "20x", "50x"):
            base = value["positions"][REFERENCES[other]]["position_rotations"]
            position = value["positions"][other]["position_rotations"]
            assert value["draft"]["lenses"][other]["fit"]["offset_rotations"] == pytest.approx(
                [position[axis] - base[axis] for axis in ("x", "y")]
            )
        assert manager.stores["offset"].load(saved["id"]) == prior
    final = manager.mutate("page", "profile/save", {"kind": "offset"})["calibration"]["offset"][
        "draft"
    ]
    assert manager.stores["offset"].load(final["id"]) == final
    uploaded = manager.stores["offset"].upload(json.dumps(final).encode())
    assert uploaded["positions"] == final["positions"]
    assert adapter.moves == adapter.commands == adapter.stops == [] and adapter.serial == 0


def test_edit_unambiguous_legacy_position_keeps_legacy_profile_and_original_source(rig):
    manager, adapter = rig
    observation = adapter.capture("page", lambda: None)
    old = new_calibration("offset")
    old.update(
        schema_version=1, bindings=observation["bindings"] | {"insert_rotations": 3}, lenses={}
    )
    old.pop("positions")
    old = set_offset_pairs(
        old, "20x", [{"base_5x_rotations": [1, 2], "lens_rotations": [1.1, 2.2]}]
    )
    saved = manager.stores["offset"].save(old)
    manager.mutate("page", "profile/load", {"kind": "offset", "id": saved["id"]})
    result = manager.mutate(
        "page",
        "offset/position-edit",
        {"objective": "20x", "position_rotations": {"x": 1.2, "y": 2.4}},
    )["calibration"]["offset"]
    assert result["draft"]["legacy_profile"] == saved
    edited = result["positions"]["20x"]
    assert edited["recorded_at"] is None and edited["original_source"] == "legacy_pair"
    assert edited["original_position_rotations"] == {"x": 1.1, "y": 2.2, "insert": 3}
    assert not result["complete"] and result["positions"]["50x"] is None
    assert validate_calibration(result["draft"]) == result["draft"]
    assert manager.stores["offset"].load(saved["id"]) == saved


@pytest.mark.parametrize(
    "position",
    [
        None,
        [],
        {},
        {"x": 1},
        {"x": 1, "y": 2, "insert": 3},
        {"x": True, "y": 2},
        {"x": "1", "y": 2},
        {"x": float("nan"), "y": 2},
        {"x": float("inf"), "y": 2},
        {"x": 1_000_001, "y": 2},
    ],
)
def test_invalid_coordinate_edit_does_not_mutate_draft(rig, position):
    manager, adapter = rig
    record(rig, "5x", 1, 2)
    before = copy.deepcopy(manager.pages["page"]["calibration"]["offset"]["draft"])
    with pytest.raises(ValueError):
        manager.mutate(
            "page", "offset/position-edit", {"objective": "5x", "position_rotations": position}
        )
    assert manager.pages["page"]["calibration"]["offset"]["draft"] == before
    assert not adapter.moves and not adapter.commands


def test_coordinate_edit_requires_record_and_idle_manager_but_not_complete_profile(rig):
    manager, _ = rig
    request = {"objective": "20x", "position_rotations": {"x": 1.2, "y": 2.3}}
    with pytest.raises(ValueError, match="Record this lens position"):
        manager.mutate("page", "offset/position-edit", request)
    record(rig, "20x", 1, 2)
    manager.active = {"action": "capture"}
    try:
        with pytest.raises(ValueError, match="Wait for the current"):
            manager.mutate("page", "offset/position-edit", request)
    finally:
        manager.active = None
    value = manager.mutate("page", "offset/position-edit", request)["calibration"]["offset"]
    assert not value["complete"] and value["positions"]["20x"]["source"] == "operator_edit"


@pytest.mark.parametrize(
    "field,value",
    [
        ("original_source", "operator_edit"),
        ("original_position_rotations", {"x": 1, "y": 2, "insert": 4}),
        ("edited_at", None),
    ],
)
def test_edited_profile_requires_valid_original_provenance(rig, field, value):
    manager, _ = rig
    profile = record(rig, "5x", 1, 2)["calibration"]["offset"]["draft"]
    edited = edit_offset_position(profile, "5x", {"x": 1.1, "y": 2.1})
    edited["positions"]["5x"][field] = value
    with pytest.raises(ValueError):
        validate_calibration(edited)


def test_rerecord_after_edit_is_a_new_measurement(rig):
    manager, _ = rig
    record(rig, "5x", 1, 2)
    manager.mutate(
        "page", "offset/position-edit", {"objective": "5x", "position_rotations": {"x": 2, "y": 3}}
    )
    recorded = record(rig, "5x", 1.1, 2.2)["calibration"]["offset"]["positions"]["5x"]
    assert recorded["source"] == "operator_record"
    assert "original_position_rotations" not in recorded and "edited_at" not in recorded


@pytest.mark.parametrize("lens", ["20x", "50x"])
def test_relative_offset_edit_uses_saved_base_and_preserves_other_lenses(rig, lens):
    manager, adapter = rig
    for objective, x, y in (("5x", 1, 2), ("20x", 1.1, 2.2), ("50x", 1.2, 2.3)):
        record(rig, objective, x, y)
    saved = manager.mutate("page", "profile/save", {"kind": "offset"})["calibration"]["offset"][
        "draft"
    ]
    original = copy.deepcopy(saved)
    adapter.control = False
    adapter.position.update(x=7, y=8)
    adapter.lens = None
    for offset in ((-0.2, 0.35), (0, -0.1)):
        result = manager.mutate(
            "page",
            "offset/value-edit",
            {
                "objective": lens,
                "reference_objective": REFERENCES[lens],
                "offset_rotations": offset,
            },
        )["calibration"]["offset"]
        edited = result["positions"][lens]
        base = original["positions"][REFERENCES[lens]]["position_rotations"]
        assert edited["position_rotations"] == pytest.approx(
            {"x": base["x"] + offset[0], "y": base["y"] + offset[1], "insert": 3}
        )
        assert result["progress"][lens]["offset_rotations"] == pytest.approx(offset)
        assert edited["source"] == "operator_edit"
        assert (
            edited["original_position_rotations"]
            == original["positions"][lens]["position_rotations"]
        )
        for other in set(("5x", "20x", "50x")) - {lens}:
            assert result["positions"][other] == original["positions"][other]
        assert manager.stores["offset"].load(saved["id"]) == original
    final = manager.mutate("page", "profile/save", {"kind": "offset"})["calibration"]["offset"][
        "draft"
    ]
    assert manager.stores["offset"].load(final["id"]) == final
    assert (
        manager.stores["offset"].upload(json.dumps(final).encode())["positions"]
        == final["positions"]
    )
    assert not adapter.moves and not adapter.commands and not adapter.stops and adapter.serial == 0


def test_relative_offset_edit_requires_existing_base_and_lens_but_not_complete_profile(rig):
    manager, _ = rig
    request = {"objective": "20x", "reference_objective": "5x", "offset_rotations": [0.2, -0.1]}
    with pytest.raises(ValueError, match="Record the 5x position"):
        manager.mutate("page", "offset/value-edit", request)
    record(rig, "5x", 1, 2)
    with pytest.raises(ValueError, match="Record this lens position"):
        manager.mutate("page", "offset/value-edit", request)
    record(rig, "20x", 1.1, 2.1)
    manager.active = {"action": "capture"}
    try:
        with pytest.raises(ValueError, match="Wait for the current"):
            manager.mutate("page", "offset/value-edit", request)
    finally:
        manager.active = None
    manager.mutate(
        "page", "offset/position-edit", {"objective": "5x", "position_rotations": {"x": 2, "y": 3}}
    )
    result = manager.mutate("page", "offset/value-edit", request)["calibration"]["offset"]
    assert not result["complete"]
    assert result["positions"]["20x"]["position_rotations"] == pytest.approx(
        {"x": 2.2, "y": 2.9, "insert": 3}
    )


@pytest.mark.parametrize(
    "lens,offset",
    [
        ("5x", [0, 0]),
        ("10x", [1, 2]),
        ("20x", [1]),
        ("20x", [True, 1]),
        ("20x", [float("nan"), 1]),
        ("20x", [1e308, 1]),
        ("20x", ["1", 2]),
    ],
)
def test_relative_offset_edit_rejects_invalid_values_without_changing_profile(rig, lens, offset):
    record(rig, "5x", 1, 2)
    profile = record(rig, "20x", 1.1, 2.2)["calibration"]["offset"]["draft"]
    before = copy.deepcopy(profile)
    with pytest.raises(ValueError):
        edit_offset_value(profile, lens, offset)
    assert profile == before


def test_edit_retains_prior_centering_evidence_and_allows_negative_coordinates(rig):
    profile = record(rig, "5x", 1, 2)["calibration"]["offset"]["draft"]
    evidence = {"objective": "5x", "target": {"x": 0.9, "y": 1.9}, "source": "raw-frame"}
    profile["positions"]["5x"]["centering"] = copy.deepcopy(evidence)
    updated = edit_offset_position(profile, "5x", {"x": -0.25, "y": -0.5})
    assert updated["positions"]["5x"]["centering"] == evidence
    assert updated["positions"]["5x"]["position_rotations"] == {"x": -0.25, "y": -0.5, "insert": 3}
    assert profile["positions"]["5x"]["position_rotations"] == {"x": 1, "y": 2, "insert": 3}
