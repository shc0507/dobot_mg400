"""Raw captures retain pinned profiles and per-lens calibration evidence."""

import copy

import pytest
from test_sample_search_manager import Adapter, run
from test_sample_search_manual_flow import six_points

from orchestrator.sample_search.calibration_profiles import new_calibration
from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.profiles import RegistrationProfileStore
from orchestrator.sample_search.records import finish_record, focus_evidence, selection_ids


@pytest.fixture
def phase1(tmp_path):
    adapter = Adapter()
    original_capture = adapter.capture

    def capture(page, check):
        # Older orchestration fixtures omit this raw snapshot field.
        return original_capture(page, check) | {"image_space": "raw"}

    adapter.capture = capture
    manager = SampleSearchManager(RegistrationProfileStore(tmp_path), adapter, demo=True)
    state = six_points(manager, adapter)
    base = state["calibration"]["xy"]["draft"]
    profiles = {}
    for lens in ("5x", "20x", "50x"):
        profile = copy.deepcopy(base)
        profile["objective"] = lens
        profile["lenses"] = {lens: profile["lenses"]["5x"]}
        profiles[lens] = manager.stores["xy"].save(profile, as_new=True)
        manager.stores["xy"].select(profiles[lens]["id"], lens)
    yield manager, adapter, profiles
    manager.close()
    assert not adapter.moves, "Evidence checks must not dispatch stage movement"
    assert not adapter.commands, "Evidence checks must not dispatch microscope commands"


def capture_at(manager, adapter, lens="5x"):
    # A human selects the lens through the separate microscope controls.
    adapter.lens = {"5x": 0, "20x": 2, "50x": 3}[lens]
    state = run(manager, "capture")
    assert state["operation"]["status"] == "completed", state["operation"]
    return state["observation"]


def test_cached_compatibility_remains_per_lens_when_another_objective_is_captured(phase1):
    manager, adapter, _ = phase1
    captures = {lens: capture_at(manager, adapter, lens) for lens in ("5x", "20x", "50x")}
    state = manager.state("page")
    statuses = state["calibration"]["xy"]["compatibility_by_objective"]
    assert state["observation"]["objective"] == "50x"
    for lens, observed in captures.items():
        assert statuses[lens]["compatible"]
        assert statuses[lens]["observation_id"] == observed["id"]
        assert statuses[lens]["checked_at"] == observed["captured_at"]
    assert len({status["observation_id"] for status in statuses.values()}) == 3


def test_an_uncaptured_objective_does_not_borrow_another_lens_evidence(phase1):
    manager, adapter, _ = phase1
    capture_at(manager, adapter, "5x")
    statuses = manager.state("page")["calibration"]["xy"]["compatibility_by_objective"]
    assert statuses["5x"]["compatible"]
    for lens in ("20x", "50x"):
        assert not statuses[lens]["compatible"]
        assert statuses[lens]["mismatches"] == ["fresh_capture_required"]


@pytest.mark.parametrize(
    "change", ["reference", "stage_instance", "microscope", "camera", "turret"]
)
def test_live_identity_change_invalidates_cached_calibration_evidence(phase1, change):
    manager, adapter, _ = phase1
    capture_at(manager, adapter)
    assert manager.state("page")["calibration"]["xy"]["compatibility_by_objective"]["5x"][
        "compatible"
    ]
    if change == "reference":
        adapter.revision += 1
    elif change == "microscope":
        adapter.instance = "microscope-restarted"
    elif change == "stage_instance":
        original_stage = adapter.stage
        adapter.stage = lambda: original_stage() | {"instance": "stage-restarted"}
    else:
        original_microscope = adapter.microscope

        def microscope():
            state = original_microscope()
            if change == "camera":
                state["camera_session"] = "camera-restarted"
            else:
                state["turret_profile"]["digest"] = "turret-changed"
            return state

        adapter.microscope = microscope
    state = manager.state("page")
    assert "coordinate_preview" not in state
    assert not state["calibration"]["xy"]["compatibility_by_objective"]["5x"]["compatible"]


def test_current_insert_change_preserves_historical_capture_and_calibration_readiness(phase1):
    manager, adapter, profiles = phase1
    observed = capture_at(manager, adapter)
    recorded_pose = copy.deepcopy(observed["position_rotations"])
    adapter.position["insert"] = 8
    state = manager.state("page")
    assert state["calibration"]["xy"]["compatibility_by_objective"]["5x"]["compatible"]
    assert state["observation"]["position_rotations"] == recorded_pose
    assert state["position"]["insert"] == 8
    assert manager.stores["xy"].selected("5x") == profiles["5x"]
    assert not adapter.moves and not adapter.commands and not adapter.stops


def test_later_capture_geometry_change_invalidates_cached_other_lens_evidence(phase1):
    manager, adapter, _ = phase1
    capture_at(manager, adapter, "5x")
    capture_at(manager, adapter, "20x")
    original_capture = adapter.capture

    def changed_geometry(page, check):
        observed = original_capture(page, check)
        observed["width"] = observed["bindings"]["width"] = 800
        return observed

    adapter.capture = changed_geometry
    capture_at(manager, adapter, "50x")
    statuses = manager.state("page")["calibration"]["xy"]["compatibility_by_objective"]
    for lens in ("5x", "20x", "50x"):
        assert not statuses[lens]["compatible"]
        assert "width" in statuses[lens]["mismatches"]
    state = manager.mutate("page", "profile/objective", {"kind": "xy", "objective": "20x"})
    assert state["observation"] is None
    # Clearing an editing frame must not restore obsolete camera geometry evidence.
    assert all(
        "width" in status["mismatches"]
        for status in state["calibration"]["xy"]["compatibility_by_objective"].values()
    )


def test_capture_keeps_exact_selection_when_store_changes_during_capture(phase1):
    manager, adapter, profiles = phase1
    expected = copy.deepcopy(profiles["5x"])

    def edit_selected_profile(check):
        check()
        updated = copy.deepcopy(profiles["5x"])
        updated["name"] = "Concurrent saved revision"
        manager.stores["xy"].save(updated, expected_revision=updated["revision"])

    adapter.capture_hook = edit_selected_profile
    observed = capture_at(manager, adapter)
    assert observed["selection"]["xy"]["5x"] == expected
    assert observed["selection_ids"] == selection_ids(observed["selection"])
    assert observed["selection_ids"]["xy"]["5x"]["revision"] == expected["revision"]
    observed["selection"]["xy"]["5x"]["name"] = "Caller mutation"
    retained = manager.state("page")["observation"]
    assert retained["selection"]["xy"]["5x"] == expected


def test_latest_capture_replaces_image_and_stop_clears_calibration_evidence(phase1):
    manager, adapter, _ = phase1
    first = capture_at(manager, adapter)
    second = capture_at(manager, adapter)
    assert first["id"] != second["id"]
    assert manager.state("page")["observation"]["id"] == second["id"]
    manager.cancel("page")
    state = manager.state("page")
    assert "coordinate_preview" not in state
    assert state["observation"] is None
    assert all(
        not item["compatible"]
        for item in state["calibration"]["xy"]["compatibility_by_objective"].values()
    )


def focused_capture():
    adapter = Adapter()
    stage = adapter.stage()
    stage["last_command"] = {"id": "stage-1", "action": "move", "result": "ok"}
    before = adapter.microscope() | {
        "focus_position_pulses": 120,
        "last_command": {"id": "focus-1", "action": "autofocus", "result": "ok"},
        "autofocus_run": {"verified": True, "objective_id": 0, "finished_at": 1700000000},
    }
    after = copy.deepcopy(before)
    after["last_command"] = {"id": "snapshot-1", "action": "snapshot", "result": "ok"}
    observed = adapter.capture("page", lambda: None)
    observed.update(image_space="raw", stage_before=stage, stage_after=copy.deepcopy(stage))
    context = {"focus_evidence": focus_evidence(stage, before)}
    return observed, context, before, after


@pytest.mark.parametrize("context", [None, {}])
def test_capture_without_linked_focus_keeps_prior_operation_unverified(context):
    observed, _, before, after = focused_capture()
    result = finish_record(observed, context, before, after)
    assert result["focus"]["status"] == "unverified"
    assert result["focus"]["verified"] is False
    assert result["focus"]["prior_operation"] == after["autofocus_run"]
    assert "evidence" not in result["focus"]


@pytest.mark.parametrize("position", [None, float("nan"), float("inf"), True])
def test_missing_or_nonfinite_native_focus_position_cannot_verify_capture(position):
    observed, context, before, after = focused_capture()
    for state in (context["focus_evidence"]["microscope"], before, after):
        state["focus_position_pulses"] = position
    result = finish_record(observed, context, before, after)
    assert result["focus"]["verified"] is False
    assert result["focus"]["prior_operation"] == after["autofocus_run"]


def test_linked_focus_verifies_unchanged_capture_and_allows_snapshot_receipt():
    observed, context, before, after = focused_capture()
    original = copy.deepcopy(context)
    result = finish_record(observed, context, before, after)
    assert result["focus"]["status"] == "verified"
    assert result["focus"]["verified"] is True
    assert result["focus"]["source"] == "autofocus_before_capture"
    assert result["focus"]["evidence"] == original["focus_evidence"]
    result["focus"]["evidence"]["microscope"]["focus_position_pulses"] = -999
    assert context == original


@pytest.mark.parametrize(
    "change",
    [
        "stage_pose",
        "stage_instance",
        "stage_reference",
        "stage_stop",
        "stage_command",
        "microscope_instance",
        "camera_session",
        "microscope_stop",
        "objective",
        "focus_position",
        "autofocus_run",
        "intermediate_focus_command",
    ],
)
def test_changed_focus_link_evidence_keeps_capture_unverified(change):
    observed, context, before, after = focused_capture()
    if change == "stage_pose":
        observed["stage_before"]["motors"][0]["position_rotations"] += 0.1
    elif change == "stage_instance":
        observed["stage_before"]["instance"] = "stage-restarted"
    elif change == "stage_reference":
        observed["stage_before"]["reference_revision"] += 1
    elif change == "stage_stop":
        observed["stage_before"]["stop_epoch"] += 1
    elif change == "stage_command":
        # A later move receipt breaks continuity even after return to the same pose.
        observed["stage_before"]["last_command"]["id"] = "stage-return"
    else:
        key, replacement = {
            "microscope_instance": ("instance", "microscope-restarted"),
            "camera_session": ("camera_session", "camera-restarted"),
            "microscope_stop": ("stop_epoch", 1),
            "objective": ("objective_id", 2),
            "focus_position": ("focus_position_pulses", 121),
            "autofocus_run": ("autofocus_run", {"verified": True, "finished_at": 1700000010}),
            "intermediate_focus_command": (
                "last_command",
                {"id": "focus-back-to-120", "action": "focus_jog", "result": "ok"},
            ),
        }[change]
        before[key] = replacement
        if key != "last_command":
            after[key] = replacement
    result = finish_record(observed, context, before, after)
    assert result["focus"]["verified"] is False
    assert result["focus"]["prior_operation"] == after["autofocus_run"]


@pytest.mark.parametrize("boundary", ["before", "after"])
def test_focus_change_on_either_snapshot_boundary_prevents_verification(boundary):
    observed, context, before, after = focused_capture()
    (before if boundary == "before" else after)["focus_position_pulses"] += 1
    assert finish_record(observed, context, before, after)["focus"]["verified"] is False


def test_unverified_prior_autofocus_does_not_become_verified_from_matching_pose():
    observed, context, before, after = focused_capture()
    for state in (context["focus_evidence"]["microscope"], before, after):
        state["autofocus_run"]["verified"] = False
    result = finish_record(observed, context, before, after)
    assert result["focus"]["verified"] is False
    assert result["focus"]["prior_operation"]["verified"] is False


@pytest.mark.parametrize(
    "field", ["instance", "camera_session", "stop_epoch", "objective_id", "last_command"]
)
def test_missing_microscope_identity_does_not_establish_focus_continuity(field):
    observed, context, before, after = focused_capture()
    for state in (context["focus_evidence"]["microscope"], before, after):
        state[field] = None
    assert finish_record(observed, context, before, after)["focus"]["verified"] is False


@pytest.mark.parametrize("field", ["instance", "reference_revision", "stop_epoch"])
def test_missing_stage_identity_does_not_establish_focus_continuity(field):
    observed, context, before, after = focused_capture()
    context["focus_evidence"]["stage_" + field] = None
    observed["stage_before"][field] = None
    assert finish_record(observed, context, before, after)["focus"]["verified"] is False


@pytest.mark.parametrize(
    "missing",
    ["command", "command_id", "command_action", "command_result", "run_objective", "stage_command"],
)
def test_focus_requires_completed_matching_autofocus_and_stage_command_evidence(missing):
    observed, context, before, after = focused_capture()
    prior = context["focus_evidence"]["microscope"]
    if missing == "stage_command":
        context["focus_evidence"]["stage_last_command"] = None
        observed["stage_before"]["last_command"] = None
    elif missing == "run_objective":
        for state in (prior, before, after):
            state["autofocus_run"].pop("objective_id")
    else:
        for state in (prior, before):
            if missing == "command":
                state["last_command"] = None
            else:
                field = missing.removeprefix("command_")
                state["last_command"].pop(field)
    assert finish_record(observed, context, before, after)["focus"]["verified"] is False


def test_capture_calibration_status_separates_binding_match_from_incomplete_profile():
    observed, _, before, after = focused_capture()
    profile = new_calibration("offset", bindings=observed["bindings"] | {"insert_rotations": 3})
    result = finish_record(observed, {"selection": {"xy": {}, "offset": profile}}, before, after)
    status = result["calibration_status"]["offset"]
    assert status["ready"] is False
    assert status["compatible"] is False
    assert status["mismatches"] == ["calibration_incomplete"]
    assert result["selection"]["offset"] == profile


def test_retired_coordinate_preview_cannot_dispatch_commands(phase1):
    manager, adapter, _ = phase1
    with pytest.raises(ValueError, match="Unknown Sample Search action"):
        manager.mutate("page", "coordinates/preview", {"point": [1, 2]})
    assert not adapter.moves and not adapter.commands
