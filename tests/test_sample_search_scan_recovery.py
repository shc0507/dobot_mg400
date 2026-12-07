"""Pause, restart and unknown command outcomes must not change search intent."""

import numpy as np
import pytest
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import candidate, no_match, start, start_legacy, wait
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.acquisition import KnownCommandFailure


def self_match(manager, adapter, lens):
    old = manager.current["latest_observation"]
    shift = MATRIX @ [adapter.position[key] - old["position_rotations"][key] for key in ("x", "y")]
    return candidate(np.asarray(lens["anchor"]) + shift)


@pytest.mark.parametrize("boundary", ["survey", "focus", "focused_capture", "match", "move"])
def test_legacy_pause_at_each_primitive_preserves_candidate_and_correction_count(scan, boundary):
    manager, _, adapter, _ = scan
    desired = {key: adapter.position[key] + 0.1 for key in ("x", "y")}
    paused = []
    captures = []

    def pause():
        if not paused:
            paused.append(True)
            manager.pause("page", manager.current["id"])

    original_capture, original_command, original_move = (
        adapter.capture,
        adapter.command,
        adapter.move,
    )

    def capture(*args, **kwargs):
        value = original_capture(*args, **kwargs)
        captures.append(value)
        if (boundary == "survey" and len(captures) == 1) or (
            boundary == "focused_capture" and len(captures) == 2
        ):
            pause()
        return value

    def command(*args, **kwargs):
        value = original_command(*args, **kwargs)
        if boundary == "focus":
            pause()
        return value

    def move(*args, **kwargs):
        value = original_move(*args, **kwargs)
        if boundary == "move":
            pause()
        return value

    def match(reference, image, lens, *args, **kwargs):
        if reference.name != "reference.png":
            return self_match(manager, adapter, lens)
        anchor = np.array([320, 240]) + MATRIX @ [
            adapter.position[key] - desired[key] for key in ("x", "y")
        ]
        if boundary == "match":
            pause()
        return candidate(anchor)

    adapter.capture, adapter.command, adapter.move = capture, command, move
    manager.matcher = match
    run = wait(manager, start_legacy(scan, max_tiles=10))
    assert run["status"] == "paused", run["message"]
    if boundary in {"survey", "focus"}:
        assert not run["can_resume"]
        with pytest.raises(ValueError, match="cannot resume"):
            manager.resume("page", run["id"])
        return
    assert run["can_resume"]
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["status"] == "completed", run["message"]
    assert len(adapter.moves) == 1
    assert run["result"]["position_rotations"]["x"] == pytest.approx(desired["x"], abs=1 / 4096)


def test_failed_resume_image_does_not_replace_original_baseline(scan):
    manager, _, adapter, _ = scan
    capture = adapter.capture

    def pause_capture(*args, **kwargs):
        value = capture(*args, **kwargs)
        manager.pause("page", manager.current["id"])
        return value

    adapter.capture = pause_capture
    run = wait(manager, start(scan, initial_autofocus=False, max_tiles=4))
    baseline = run["latest_observation"]
    adapter.capture = capture
    seen = []

    def failed_match(reference, *args, **kwargs):
        seen.append(reference.name)
        return no_match()

    manager.matcher = failed_match
    for _ in range(2):
        manager.resume("page", run["id"])
        run = wait(manager, manager.active)
        assert run["reason"] == "resume_image_unconfirmed"
        assert run["latest_observation"]["id"] == baseline["id"]
    assert seen == [baseline["artifact"], baseline["artifact"]]
    assert not adapter.moves and not adapter.commands


@pytest.mark.parametrize("known", [True, False])
def test_only_exact_failed_autofocus_receipt_is_recoverable(scan, known):
    manager, _, adapter, _ = scan
    adapter.last = {"id": "old", "action": "autofocus", "result": "failed"}

    def command(*args):
        if known:
            adapter.last = {"id": "current", "action": "autofocus", "result": "failed"}
            raise KnownCommandFailure("autofocus", "current", "No focus peak")
        raise ValueError("Connection lost before command outcome")

    adapter.command = command
    run = wait(manager, start(scan))
    if known:
        assert run["reason"] == "autofocus_failed" and not run["can_resume"]
        assert manager.records.load(run["id"])["pending"] is None
    else:
        assert run["status"] == "failed" and not run["can_resume"]
        assert manager.records.load(run["id"])["pending"]["kind"] == "focusing"
    assert not adapter.moves


def test_legacy_wrong_centered_repeat_is_rejected_before_success(scan):
    manager, _, adapter, _ = scan
    capture = adapter.capture

    def changed_evidence(*args, **kwargs):
        value = capture(*args, **kwargs)
        if adapter.moves:
            value["position_rotations"]["x"] += 0.6
        return value

    def match(*args, **kwargs):
        return candidate([320, 240] if adapter.moves else [300, 240])

    adapter.capture = changed_evidence
    manager.matcher = match
    run = wait(manager, start_legacy(scan, max_tiles=10))
    assert run["status"] == "paused" and run["reason"] == "candidate_changed", run["message"]
    assert run["result"] is None
    assert len(adapter.moves) == 1


def test_legacy_pause_does_not_reset_three_correction_limit(scan):
    manager, _, adapter, _ = scan
    move = adapter.move

    def pause_first_move(*args):
        value = move(*args)
        if len(adapter.moves) == 1:
            manager.pause("page", manager.current["id"])
        return value

    def match(reference, image, lens, *args, **kwargs):
        if reference.name != "reference.png":
            return self_match(manager, adapter, lens)
        return candidate([322, 240])

    adapter.move = pause_first_move
    manager.matcher = match
    run = wait(manager, start_legacy(scan, centering_tolerance_px=1, max_tiles=10))
    assert run["status"] == "paused"
    assert manager.records.load(run["id"])["continuation"]["corrections"] == 0
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["status"] == "paused" and run["reason"] == "centering_incomplete", run["message"]
    assert len(adapter.moves) == 4
    assert manager.records.load(run["id"])["continuation"]["corrections"] == 3


def test_unusable_intermediate_view_pauses_before_further_motion(scan):
    manager, _, adapter, _ = scan
    visibility = manager.visibility

    def edge(path, observation, **kwargs):
        value = visibility(path, observation, **kwargs)
        if len(adapter.moves) == 1:
            value.update(classification="uncertain", focus_roi=None, usable=False)
        return value

    manager.visibility = edge
    run = wait(manager, start(scan, max_tiles=3))
    assert run["status"] == "paused" and run["reason"] == "transit_image_unusable"
    assert len(adapter.moves) == 1 and len(run["tiles"]) == 1
    assert run["views_used"] == 2 and not run["motion_views"][0]["usable"]


def test_deadline_during_motion_stops_and_keeps_unknown_intent(scan):
    manager, _, adapter, _ = scan
    now = [0.0]
    manager.clock = lambda: now[0]

    def move(page, target, check):
        now[0] = 31
        check()

    adapter.move = move
    run = wait(manager, start(scan, max_tiles=3, max_seconds=30))
    assert run["status"] == "incomplete" and run["reason"] == "time_budget"
    assert not run["can_resume"]
    assert manager.records.load(run["id"])["pending"]["kind"] == "moving"
    assert adapter.stops == ["stage", "microscope"]


def test_resume_reopens_initial_unusable_view_without_duplicate_tile_or_motion(scan):
    manager, _, adapter, _ = scan
    visibility = manager.visibility

    def dark(path, observation, **kwargs):
        value = visibility(path, observation, **kwargs)
        value.update(classification="uncertain", focus_roi=None, usable=False)
        return value

    manager.visibility = dark
    run = wait(manager, start(scan, max_tiles=4, initial_autofocus=False))
    assert run["status"] == "paused" and run["reason"] == "image_unusable"
    original = run["tiles"][0]["observation_id"]
    assert not adapter.moves
    manager.visibility = visibility

    def match(reference, image, lens, *args, **kwargs):
        if reference.name != "reference.png":
            return self_match(manager, adapter, lens)
        return no_match()

    manager.matcher = match
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["status"] == "incomplete" and run["reason"] == "view_budget", run["message"]
    assert len(adapter.moves) == 2
    assert not adapter.commands
    assert len(run["tiles"]) == run["coverage"]["visited"] == 2
    assert run["tiles"][0]["usable"]
    assert run["tiles"][0]["observation_id"] != original
    assert run["tiles"][0]["previous_observations"][0]["observation_id"] == original
    first = manager.records.load(run["id"])["plan"]["tiles"]["0,0"]
    assert first["history"][0]["gap"]["reason"] == "unusable_image"


def test_new_search_supersedes_inactive_run_but_retains_its_evidence(scan):
    manager, _, adapter, _ = scan
    capture = adapter.capture

    def pause_capture(*args, **kwargs):
        value = capture(*args, **kwargs)
        manager.pause("page", manager.current["id"])
        return value

    adapter.capture = pause_capture
    paused = wait(manager, start(scan))
    assert paused["status"] == "paused"
    adapter.capture = capture
    run = wait(manager, start(scan))
    old = manager.records.load(paused["id"])
    assert old["status"] == "cancelled" and old["reason"] == "superseded"
    assert manager.artifact(old["id"], old["latest_observation"]["artifact"]).is_file()
    assert run["id"] != old["id"] and run["status"] == "incomplete"
    assert not next(item for item in manager.history() if item["id"] == old["id"])["can_resume"]


def test_new_search_can_recover_retention_full_of_old_interrupted_runs(scan, monkeypatch):
    from orchestrator.sample_search import scan_records

    manager, _, adapter, _ = scan
    first = wait(manager, start(scan))
    saved = manager.records.load(first["id"])
    saved.update(status="interrupted", phase="interrupted")
    manager.records.save(saved)
    monkeypatch.setattr(scan_records, "MAX_RUNS", 1)
    commands = len(adapter.commands)
    run = wait(manager, start(scan))
    assert run["id"] != first["id"]
    assert run["status"] == "incomplete"
    assert len(manager.history()) == 1
    assert len(adapter.commands) == commands + 1
