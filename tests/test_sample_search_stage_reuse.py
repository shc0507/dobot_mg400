"""Saved stage conversions survive rehoming; live observation/run identity does not."""

import copy

import pytest
from test_sample_search_manager import run
from test_sample_search_manual_flow import manual as manual
from test_sample_search_manual_flow import six_points
from test_sample_search_phase1 import capture_at, preview
from test_sample_search_phase1 import phase1 as phase1
from test_sample_search_scan import no_match, start, wait
from test_sample_search_scan import scan as scan


def change_stage(adapter, field, value):
    original_stage, original_capture = adapter.stage, adapter.capture
    key = field.removeprefix("stage_")

    def stage():
        return original_stage() | {key: value}

    def capture(*args, **kwargs):
        observed = original_capture(*args, **kwargs)
        observed["bindings"][field] = value
        return observed

    adapter.stage, adapter.capture = stage, capture


@pytest.mark.parametrize(
    "field,value", [("stage_instance", "stage-new"), ("stage_reference_revision", 8)]
)
def test_new_stage_capture_reuses_selected_profile_and_current_coordinate_origin(
    phase1, field, value
):
    manager, adapter, profiles = phase1
    old = capture_at(manager, adapter)
    first = preview(manager, old)["coordinate_preview"]
    before = copy.deepcopy(profiles)
    change_stage(adapter, field, value)
    adapter.position.update(x=2.5, y=3.5)
    assert manager.state("page")["coordinate_preview"] is None
    fresh = capture_at(manager, adapter)
    state = preview(manager, fresh)
    result = state["coordinate_preview"]
    assert state["calibration"]["xy"]["compatibility_by_objective"]["5x"]["compatible"]
    assert result["delta_rotations"] == first["delta_rotations"]
    assert result["target_rotations"] == pytest.approx({"x": 2.7, "y": 3.4, "insert": 3})
    assert fresh["bindings"][field] == value
    assert manager.stores["xy"].selected("5x") == before["5x"]
    with pytest.raises(ValueError, match="Capture an image"):
        preview(manager, old)


@pytest.mark.parametrize(
    "field,value", [("stage_instance", "stage-new"), ("stage_reference_revision", 8)]
)
def test_new_scan_reuses_saved_stage_conversion_but_pins_current_stage_context(scan, field, value):
    manager, owner, adapter, _ = scan
    profile = owner.stores["xy"].selected("5x")
    before = copy.deepcopy(profile)
    change_stage(adapter, field, value)
    matched = []
    manager.matcher = lambda *args, **kwargs: matched.append(True) or no_match()
    outcome = wait(manager, start(scan, initial_autofocus=False, max_tiles=2))
    assert outcome["status"] == "incomplete", outcome["message"]
    assert matched and adapter.moves and not adapter.stops
    saved = manager.records.load(outcome["id"])
    assert saved["pinned"]["xy"] == before
    assert saved["context"]["stage"][:2] == [
        adapter.stage()["instance"],
        adapter.stage()["reference_revision"],
    ]
    assert outcome["latest_observation"]["bindings"][field] == value
    assert owner.stores["xy"].selected("5x") == before


@pytest.mark.parametrize(
    "field,first,second",
    [
        ("stage_instance", "stage-new", "stage-restarted"),
        ("stage_reference_revision", 8, 9),
    ],
)
def test_reused_profile_does_not_allow_another_stage_change_inside_active_scan(
    scan, field, first, second
):
    manager, _, adapter, _ = scan
    change_stage(adapter, field, first)
    matched = []

    def match(*args, **kwargs):
        matched.append(True)
        change_stage(adapter, field, second)
        return no_match()

    manager.matcher = match
    outcome = wait(manager, start(scan, initial_autofocus=False, max_tiles=2))
    assert matched, outcome["message"]
    assert outcome["status"] == "failed" and "changed" in outcome["message"]
    assert not adapter.moves and adapter.stops == ["stage", "microscope"]


@pytest.mark.parametrize(
    "field,value", [("stage_instance", "stage-new"), ("stage_reference_revision", 8)]
)
def test_saved_profile_reuse_does_not_resume_old_scan_after_stage_change(scan, field, value):
    manager, _, adapter, _ = scan
    capture = adapter.capture

    def pause_capture(*args, **kwargs):
        observed = capture(*args, **kwargs)
        manager.pause("page", manager.current["id"])
        return observed

    adapter.capture = pause_capture
    outcome = wait(manager, start(scan, initial_autofocus=False, max_tiles=3))
    assert outcome["status"] == "paused", outcome["message"]
    change_stage(adapter, field, value)
    with pytest.raises(ValueError, match="changed"):
        manager.resume("page", outcome["id"])
    assert not manager.busy and not adapter.moves and not adapter.commands


@pytest.mark.parametrize("field", ["stage_instance", "stage_reference_revision"])
def test_saved_conversion_does_not_allow_unknown_live_stage_identity(scan, field):
    manager, _, adapter, _ = scan
    change_stage(adapter, field, None)
    with pytest.raises(ValueError, match="identity|reference"):
        start(scan, initial_autofocus=False)
    assert not manager.busy and not adapter.moves and not adapter.commands


@pytest.mark.parametrize(
    "field,value", [("stage_instance", "stage-new"), ("stage_reference_revision", 8)]
)
def test_reloading_saved_profile_cannot_mix_points_from_new_stage_reference(manual, field, value):
    manager, adapter = manual
    six_points(manager, adapter)
    profile = manager.mutate("page", "profile/save", {"kind": "xy"})["calibration"]["xy"]["draft"]
    before = copy.deepcopy(profile)
    change_stage(adapter, field, value)
    manager.mutate("page", "profile/load", {"kind": "xy", "id": profile["id"]})
    state = run(manager, "capture", {"kind": "xy"})
    assert state["operation"]["status"] == "failed"
    assert "different setup" in state["operation"]["message"]
    assert state["calibration"]["xy"]["draft"] == before
    assert manager.stores["xy"].load(profile["id"]) == before
