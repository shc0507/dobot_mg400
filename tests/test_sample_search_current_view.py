"""Current-view matching and full-window scans are separate operator choices."""

import copy

import numpy as np
import pytest
from test_sample_search_refinement_50x import add_50x_image, start_50x
from test_sample_search_refinement_50x import fifty as fifty
from test_sample_search_refinement_integration import (
    MATRIX_20X,
    completed_5x,
    expected_center,
    native_xy,
    start_20x,
    wait,
)
from test_sample_search_refinement_integration import refinement as refinement
from test_sample_search_scan import no_match, scored, select_previous_turret_xy, start
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.acquisition import StageMoveFailure
from orchestrator.sample_search.scan import ScanManager, resumable
from orchestrator.sample_search.scan_planner import footprint


def prepare_20x(values):
    manager, _, adapter, _ = values
    parent = completed_5x(values)
    adapter.lens = 2
    adapter.moves.clear()
    return manager, adapter, parent


def prepare_objective(values, objective):
    manager, adapter, parent = prepare_20x(values)
    if objective == "50x":
        manager.matcher = lambda *args, **kwargs: scored(anchor=(320, 240), score=90)
        parent = wait(manager, start_20x(values, parent, search_method="match_current_view"))
        assert parent["status"] == "completed", parent["message"]
        values = add_50x_image(values)
        adapter.lens = 3
        adapter.moves.clear()
    return values, parent


def start_objective(values, parent, objective, **extra):
    return (start_20x if objective == "20x" else start_50x)(values, parent, **extra)


def test_current_view_centers_once_below_threshold_then_retains_review(refinement):
    manager, adapter, parent = prepare_20x(refinement)
    initial_pose = copy.deepcopy(adapter.position)
    initial_frame = adapter.serial
    calls = []

    def match(*args, **kwargs):
        calls.append(copy.deepcopy(adapter.position))
        # Review can be unmatched: it reports the new view without another move.
        return scored(anchor=(350, 220), score=1) if len(calls) == 1 else no_match()

    manager.matcher = match
    run = wait(
        manager,
        start_20x(refinement, parent, search_method="match_current_view", confidence_threshold=99),
    )
    assert run["status"] == "completed", run["message"]
    assert run["search_method"] == "match_current_view"
    assert run["result"]["status"] == "current_view_aligned"
    assert run["result"]["survey_complete"] is False
    assert run["grid"]["completed"] == 0 and run["grid"]["remaining"] == run["grid"]["total"]
    assert len(calls) == 2 and adapter.serial == initial_frame + 2
    assert calls[0] == initial_pose
    assert len(adapter.moves) == 1
    assert adapter.moves[0] == native_xy(expected_center(run["winning_view"], MATRIX_20X))
    assert run["winning_view"]["capture_position_rotations"] == initial_pose
    assert run["winning_view"]["confidence_score"] == 1
    assert not run["winning_view"]["accepted"]
    assert run["alignment"]["review"]["match"]["status"] == "no_match"
    assert run["alignment"]["review"]["center_error_px"] is None
    assert run["alignment"]["review"]["observation"]["id"] != run["winning_view"]["observation_id"]
    assert run["winning_view"]["footprint_rotations"] == footprint(run["grid"], initial_pose)
    assert not adapter.commands and not adapter.stops


@pytest.mark.parametrize("objective", ["20x", "50x"])
@pytest.mark.parametrize(
    "problem", ["no_match", "image_unusable", "missing_anchor", "invalid_anchor"]
)
def test_unmatched_current_view_finishes_without_any_grid_motion(fifty, objective, problem):
    values, parent = prepare_objective(fifty, objective)
    manager, _, adapter, _ = values
    initial_frame = adapter.serial
    initial_pose = copy.deepcopy(adapter.position)
    calls = []

    def match(*args, **kwargs):
        calls.append(copy.deepcopy(adapter.position))
        if problem in {"no_match", "image_unusable"}:
            return {**no_match(), "status": problem}
        result = scored(score=95)
        if problem == "missing_anchor":
            result["candidates"][0].pop("anchor")
        else:
            result["candidates"][0]["anchor"] = [None, 240]
        return result

    manager.matcher = match
    run = wait(
        manager, start_objective(values, parent, objective, search_method="match_current_view")
    )
    assert run["status"] == "completed", run["message"]
    assert run["reason"] == run["result"]["status"] == "current_view_no_match"
    assert run["alignment"]["phase"] == "no_match"
    assert run["alignment"]["fallback_started"] is False
    assert run["result"]["survey_complete"] is False
    assert run["result"]["optical_alignment_verified"] is False
    assert run["grid"]["completed"] == 0 and run["grid"]["remaining"] == run["grid"]["total"]
    assert not run["tiles"] and not run["candidates"] and not run["top_candidates"]
    assert run["winning_view"] is None and run["selection"] is None
    assert run["views_used"] == 1 and len(run["observations"]) == 1
    assert run["latest_observation"]["id"] == run["alignment"]["initial_observation"]["id"]
    assert adapter.serial == initial_frame + 1 and calls == [initial_pose]
    assert not adapter.moves and adapter.position == initial_pose
    assert not adapter.commands and not adapter.stops
    assert not resumable(run)
    if objective == "20x":
        assert not manager.state("page")["refinements_by_objective"]["50x"]["ready"]


@pytest.mark.parametrize("objective", ["20x", "50x"])
def test_operator_can_start_full_window_explicitly_after_current_view_no_match(fifty, objective):
    values, parent = prepare_objective(fifty, objective)
    manager, _, adapter, _ = values
    manager.matcher = no_match
    unmatched = wait(
        manager, start_objective(values, parent, objective, search_method="match_current_view")
    )
    assert unmatched["reason"] == "current_view_no_match" and not adapter.moves
    initial_frame = adapter.serial
    manager.matcher = lambda *args, **kwargs: scored(anchor=(320, 240), score=10)
    preview = manager.plan("page", {"objective": objective, "parent_run_id": parent["id"]})
    assert preview["grid"]["step_px"] == 158  # 33% of the 480 px raw frame height.
    assert preview["xy_profile"] == manager.state("page")["selected_xy_profiles"][objective]

    run = wait(manager, start_objective(values, parent, objective, search_method="full_window"))

    assert run["status"] == "completed", run["message"]
    assert run["id"] != unmatched["id"] and run["search_method"] == "full_window"
    assert run["settings"]["step_px"] == run["grid"]["step_px"] == 240  # Explicit override.
    assert run["grid"]["completed"] == run["grid"]["total"]
    assert run["result"]["survey_complete"] is True
    assert adapter.serial == initial_frame + run["grid"]["total"]
    assert [row["target_rotations"] for row in run["tiles"]] == run["grid"]["points"]
    assert run["selection"]["status"] == "positioned"
    assert not adapter.commands and not adapter.stops


@pytest.mark.parametrize(
    "alignment",
    [
        {"phase": "fallback", "fallback_started": False},
        {"phase": "captured", "fallback_started": True},
    ],
)
def test_legacy_automatic_fallback_remains_readable_but_cannot_resume(refinement, alignment):
    manager, adapter, parent = prepare_20x(refinement)
    owner = refinement[1]
    manager.matcher = no_match
    run = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    legacy = manager.records.load(run["id"])
    legacy.update(status="paused", reason="operator_pause", result=None)
    legacy["alignment"].update(alignment)
    manager.records.save(legacy)
    initial_frame = adapter.serial
    restarted = ScanManager(owner, manager.records.root, manager.references)
    try:
        state = restarted.state("page")
        assert state["run"]["id"] == run["id"] and not state["run"]["can_resume"]
        assert "Full window search" in state["run"]["resume_blocked_reason"]
        assert state["run"]["alignment"]["initial_observation"]
        assert not resumable(legacy)
        with pytest.raises(ValueError, match="automatic full-window fallback and cannot resume"):
            restarted.resume("page", run["id"])
        assert not restarted.busy and not adapter.moves
        assert adapter.serial == initial_frame and not adapter.commands and not adapter.stops
    finally:
        restarted.close()


def test_current_view_dispatch_cannot_fall_through_to_grid_if_handler_returns(
    refinement, monkeypatch
):
    manager, adapter, parent = prepare_20x(refinement)
    initial_frame = adapter.serial
    monkeypatch.setattr("orchestrator.sample_search.scan_alignment.execute", lambda runtime: None)

    run = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))

    assert run["status"] == "failed" and "without a result" in run["message"]
    assert not adapter.moves and adapter.serial == initial_frame and not run["tiles"]


@pytest.mark.parametrize("previous_turret", [False, True])
def test_quick_20x_enables_50x_using_its_original_winning_frame(fifty, previous_turret):
    owner = fifty[1]
    if previous_turret:
        for lens in ("5x", "20x", "50x"):
            select_previous_turret_xy(owner, lens)
    originals = {lens: owner.stores["xy"].selected(lens) for lens in ("5x", "20x", "50x")}
    manager, adapter, parent = prepare_20x(fifty)
    manager.matcher = lambda *args, **kwargs: scored(anchor=(355, 205), score=45)
    twenty = wait(manager, start_20x(fifty, parent, search_method="match_current_view"))
    assert twenty["status"] == "completed", twenty["message"]
    assert twenty["grid"]["remaining"] > 0
    assert manager.state("page")["refinements_by_objective"]["50x"]["ready"]
    values = add_50x_image(fifty)
    adapter.lens = 3
    adapter.moves.clear()
    initial_pose = copy.deepcopy(adapter.position)
    manager.matcher = lambda *args, **kwargs: scored(anchor=(345, 215), score=25)
    child = wait(manager, start_50x(values, twenty, search_method="match_current_view"))
    assert child["status"] == "completed", child["message"]
    assert child["result"]["status"] == "current_view_aligned"
    assert child["parent_run_id"] == twenty["id"]
    assert child["grid"]["polygon"] == twenty["winning_view"]["footprint_rotations"]
    assert child["grid"]["polygon"] != parent["winning_view"]["footprint_rotations"]
    assert child["winning_view"]["capture_position_rotations"] == initial_pose
    assert len(adapter.moves) == 1 and not adapter.commands
    for run in (parent, twenty, child):
        profile = originals[run["objective"]]
        report = manager.records.load(run["id"])
        assert owner.stores["xy"].selected(run["objective"]) == profile
        assert report["pinned"]["xy"] == profile
        frame = report["latest_observation"]
        assert frame["bindings"]["turret_profile_id"] == "turret-a"
        assert frame["bindings"]["turret_profile_revision"] == "digest-a"
        assert frame["calibration_status"]["xy"]["compatible"]


def test_pause_after_initial_capture_resumes_matching_without_repeating_capture(refinement):
    manager, adapter, parent = prepare_20x(refinement)
    capture = adapter.capture
    captured = []

    def pause_capture(*args, **kwargs):
        result = capture(*args, **kwargs)
        captured.append(result["id"])
        if len(captured) == 1:
            manager.pause("page", manager.current["id"])
        return result

    adapter.capture = pause_capture
    matched = []

    def match(*args, **kwargs):
        matched.append(True)
        return scored(anchor=(340, 220), score=20)

    manager.matcher = match
    paused = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    assert paused["status"] == "paused", paused["message"]
    assert resumable(paused)
    assert not adapter.moves and not matched
    manager.resume("page", paused["id"])
    completed = wait(manager, manager.active)
    assert completed["status"] == "completed", completed["message"]
    assert len(captured) == 2 and len(matched) == 2 and len(adapter.moves) == 1
    assert completed["winning_view"]["observation_id"] == captured[0]


def test_pause_after_native_center_resumes_review_without_repeat_move(refinement):
    manager, adapter, parent = prepare_20x(refinement)
    move = adapter.move

    def pause_move(*args, **kwargs):
        result = move(*args, **kwargs)
        manager.pause("page", manager.current["id"])
        return result

    adapter.move = pause_move
    manager.matcher = lambda *args, **kwargs: scored(anchor=(350, 210), score=45)
    serial = adapter.serial
    paused = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    assert paused["status"] == "paused", paused["message"]
    assert len(adapter.moves) == 1 and adapter.serial == serial + 1
    manager.resume("page", paused["id"])
    completed = wait(manager, manager.active)
    assert completed["status"] == "completed", completed["message"]
    assert len(adapter.moves) == 1 and adapter.serial == serial + 2
    assert completed["selection"]["completion_basis"] == "stage_handler"


def test_quick_result_survives_restart_and_clear_keeps_parent_and_profiles(refinement):
    manager, owner, adapter, reference = refinement
    _, _, parent = prepare_20x(refinement)
    manager.matcher = lambda *args, **kwargs: scored(anchor=(340, 220), score=20)
    run = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    assert run["status"] == "completed", run["message"]
    parent_record = manager.records.load(parent["id"])
    restarted = ScanManager(owner, manager.records.root, manager.references)
    try:
        state = restarted.state("page")
        assert state["runs_by_objective"]["20x"]["search_method"] == "match_current_view"
        assert state["refinements_by_objective"]["50x"]["ready"]
        state = restarted.clear("page", run["id"])
        assert state["runs_by_objective"]["20x"] is None
        assert not restarted.records.directory(run["id"]).exists()
        assert restarted.records.load(parent["id"]) == parent_record
        assert restarted.references.load(reference["id"]) == reference
        assert owner.stores["xy"].selected("20x") is not None
    finally:
        restarted.close()
    assert not adapter.commands


@pytest.mark.parametrize("method", ["spiral", "", None, False, 1, ["full_window"]])
def test_unknown_search_methods_rejected_before_any_device_action(refinement, method):
    manager, adapter, parent = prepare_20x(refinement)
    serial = adapter.serial
    with pytest.raises(ValueError):
        start_20x(refinement, parent, search_method=method)
    assert not adapter.moves and adapter.serial == serial


def test_current_view_method_is_unavailable_for_5x(scan):
    manager, _, adapter, _ = scan
    serial = adapter.serial
    with pytest.raises(ValueError):
        start(scan, search_method="match_current_view")
    assert not adapter.moves and adapter.serial == serial and not manager.busy


def test_native_center_failure_stops_without_full_window_fallback(refinement):
    manager, adapter, parent = prepare_20x(refinement)
    manager.matcher = lambda *args, **kwargs: scored(anchor=(350, 210), score=90)
    attempts = []

    def fail_move(page, target, check):
        attempts.append(target)
        raise StageMoveFailure({"id": "failed-native", "message": "Motor position failed."})

    adapter.move = fail_move
    run = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    assert run["status"] == "failed" and run["reason"] == "stage_move_failed"
    assert len(attempts) == 1
    assert not run["alignment"].get("fallback_started")
    assert run["grid"]["completed"] == 0
    assert adapter.stops == ["stage", "microscope"]
    assert any(
        row.get("details", {}).get("stage_operation", {}).get("id") == "failed-native"
        for row in run["log"]
    )


def test_stop_while_matching_prevents_center_and_fallback(refinement):
    manager, adapter, parent = prepare_20x(refinement)

    def stop_match(*args, **kwargs):
        manager.cancel("page")
        return scored(anchor=(350, 210), score=95)

    manager.matcher = stop_match
    run = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    assert run["status"] == "cancelled"
    assert not adapter.moves and run["grid"]["completed"] == 0
    assert adapter.stops == ["stage", "microscope"]


def test_device_restart_during_initial_match_prevents_center_or_fallback(refinement):
    manager, adapter, parent = prepare_20x(refinement)

    def changed_match(*args, **kwargs):
        adapter.camera_session = "camera-restarted"
        return no_match()

    manager.matcher = changed_match
    run = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    assert run["status"] == "failed" and "changed" in run["message"]
    assert not adapter.moves and run["grid"]["completed"] == 0
    assert not run["alignment"].get("fallback_started")
    assert adapter.stops == ["stage", "microscope"]


def test_unknown_pending_command_cannot_resume_current_view_alignment(refinement):
    manager, adapter, parent = prepare_20x(refinement)

    def pause_match(*args, **kwargs):
        manager.pause("page", manager.current["id"])
        return scored(anchor=(350, 210), score=50)

    manager.matcher = pause_match
    run = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    assert run["status"] == "paused" and not adapter.moves
    interrupted = manager.records.load(run["id"])
    interrupted.update(status="interrupted", pending={"kind": "moving", "command_id": "unknown"})
    manager.records.save(interrupted)
    assert not resumable(interrupted)
    with pytest.raises(ValueError, match="cannot resume"):
        manager.resume("page", run["id"])
    assert not adapter.moves and not manager.busy


def test_review_error_reports_measured_pixel_offset_without_extra_motion(refinement):
    manager, adapter, parent = prepare_20x(refinement)
    manager.matcher = lambda *args, **kwargs: scored(anchor=(350, 200), score=55)
    run = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    assert run["status"] == "completed", run["message"]
    error = run["alignment"]["review"]["center_error_px"]
    assert np.isfinite(error).all() and error == pytest.approx([30, -40])
    assert np.linalg.norm(error) == pytest.approx(50)
    assert len(adapter.moves) == 1


@pytest.mark.parametrize(
    ("fail_capture", "purpose"),
    [(1, "capturing_current_view"), (2, "capturing_alignment_review")],
)
def test_clear_waits_for_interrupted_alignment_snapshot_writer(refinement, fail_capture, purpose):
    manager, adapter, parent = prepare_20x(refinement)
    manager.matcher = lambda *args, **kwargs: scored(anchor=(340, 220), score=50)
    capture = adapter.capture
    microscope = adapter.microscope
    writer_busy = False
    captures = []

    def state_with_writer():
        return {**microscope(), "busy": writer_busy}

    def interrupted_capture(*args, **kwargs):
        nonlocal writer_busy
        captures.append(True)
        if len(captures) == fail_capture:
            checkpoint = manager.records.load(manager.current["id"])
            assert checkpoint["pending"]["kind"] == "capturing"
            assert checkpoint["pending"]["purpose"] == purpose
            writer_busy = True
            raise ValueError("Snapshot response lost; native writer is still active.")
        return capture(*args, **kwargs)

    adapter.microscope = state_with_writer
    adapter.capture = interrupted_capture
    run = wait(manager, start_20x(refinement, parent, search_method="match_current_view"))
    assert run["status"] == "failed", run["message"]
    saved = manager.records.load(run["id"])
    assert saved["pending"]["kind"] == "capturing"
    assert saved["pending"]["purpose"] == purpose
    directory = manager.records.directory(run["id"])
    assert directory.exists()
    with pytest.raises(ValueError, match="capture to finish"):
        manager.clear("page", run["id"])
    assert directory.exists()
    writer_busy = False
    manager.clear("page", run["id"])
    assert not directory.exists()
    assert manager.records.directory(parent["id"]).exists()
