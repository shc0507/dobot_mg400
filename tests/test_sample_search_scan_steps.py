"""Focus-once scans use small measured moves with image checks between segments."""

import copy

import numpy as np
import pytest
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import candidate, no_match, start, start_legacy, wait
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.scan_runtime import ScanRun


def target_match(adapter, desired):
    def match(*args, **kwargs):
        return candidate(
            np.array([320, 240])
            + MATRIX @ [adapter.position[key] - desired[key] for key in ("x", "y")]
        )

    return match


@pytest.mark.parametrize("autofocus", [True, False])
def test_legacy_long_centering_inspects_every_bounded_segment_without_refocusing(scan, autofocus):
    manager, _, adapter, _ = scan
    desired = {"x": adapter.position["x"] + 1, "y": adapter.position["y"] + 0.5}
    manager.matcher = target_match(adapter, desired)
    events, travel = [], []
    move, capture, visibility = adapter.move, adapter.capture, manager.visibility

    def moved(page, target, check):
        before = dict(adapter.position)
        events.append("move")
        move(page, target, check)
        travel.append(
            float(
                np.linalg.norm(MATRIX, axis=0)
                @ np.abs([target[key] - before[key] for key in ("x", "y")])
            )
        )

    def captured(*args, **kwargs):
        value = capture(*args, **kwargs)
        events.append("capture")
        return value

    def inspected(*args, **kwargs):
        events.append("inspect")
        return visibility(*args, **kwargs)

    adapter.move, adapter.capture, manager.visibility = moved, captured, inspected
    run = wait(manager, start_legacy(scan, max_tiles=20, step_px=30, initial_autofocus=autofocus))
    assert run["status"] == "completed", run["message"]
    assert len(adapter.moves) >= 6 and max(travel) <= 30 + 1e-8
    assert len(adapter.commands) == int(autofocus)
    assert all(action == "autofocus" for action, _ in adapter.commands)
    assert len(run["motion_views"]) == len(adapter.moves)
    assert run["views_used"] == 1 + len(adapter.moves)
    assert run["initial_focus"]["verified"] is autofocus
    for row in run["motion_views"]:
        assert row["focus"]["status"] == "height_retained" and not row["focus"]["verified"]
    moves = [index for index, value in enumerate(events) if value == "move"]
    for left, right in zip(moves, moves[1:]):
        assert "capture" in events[left:right] and "inspect" in events[left:right]


def test_view_budget_prevents_motion_that_could_not_be_captured(scan):
    manager, _, adapter, _ = scan
    manager.matcher = target_match(
        adapter, {"x": adapter.position["x"] + 1, "y": adapter.position["y"] + 0.5}
    )
    run = wait(manager, start(scan, max_tiles=3, step_px=30))
    assert run["status"] == "incomplete" and run["reason"] == "view_budget"
    assert len(adapter.moves) == len(run["motion_views"]) == 2
    assert run["views_used"] == 3 and len(adapter.commands) == 1


def test_legacy_already_centered_candidate_gets_fresh_verification_without_motion(scan):
    manager, _, adapter, _ = scan
    manager.matcher = lambda *args, **kwargs: candidate([320, 240])
    run = wait(manager, start_legacy(scan, max_tiles=4))
    assert run["status"] == "completed", run["message"]
    assert not adapter.moves and len(adapter.commands) == 1
    assert run["views_used"] == 2
    assert run["latest_observation"]["id"] != run["tiles"][0]["observation_id"]


def test_legacy_stage_native_tolerance_does_not_cause_repeated_tiny_centering_moves(scan):
    manager, _, adapter, _ = scan
    stage = adapter.stage

    def loose():
        state = stage()
        for motor in state["motors"]:
            motor["tolerance"] = 0.03
        return state

    adapter.stage = loose
    manager.matcher = lambda *args, **kwargs: candidate([322, 240])
    run = wait(manager, start_legacy(scan, max_tiles=5, centering_tolerance_px=1))
    assert run["status"] == "paused" and run["reason"] == "centering_resolution"
    assert not adapter.moves and run["views_used"] == 2


def test_legacy_no_progress_toward_distant_target_pauses_after_one_capture(scan):
    manager, _, adapter, _ = scan
    stage = adapter.stage

    def loose():
        state = stage()
        for motor in state["motors"]:
            motor["tolerance"] = 0.03
        return state

    def accepted_without_motion(page, target, check):
        check()
        adapter.moves.append(target)
        check()

    adapter.stage, adapter.move = loose, accepted_without_motion
    manager.matcher = target_match(
        adapter, {"x": adapter.position["x"] + 0.5, "y": adapter.position["y"] + 0.5}
    )
    run = wait(manager, start_legacy(scan, max_tiles=10, step_px=1))
    assert run["status"] == "paused" and run["reason"] == "no_encoder_progress"
    assert len(adapter.moves) == len(run["motion_views"]) == 1
    assert run["views_used"] == 2


@pytest.mark.parametrize("changed", ["autofocus_run", "visual_focus"])
def test_software_focus_change_while_paused_blocks_resume_even_without_motor_position(
    scan, changed
):
    manager, _, adapter, _ = scan
    microscope = adapter.microscope
    state = {"autofocus_run": {"id": "original", "verified": False}, "visual_focus": None}

    def released():
        value = microscope()
        value.update(copy.deepcopy(state), focus_position_pulses=None)
        return value

    def pause(*args, **kwargs):
        manager.pause("page", manager.current["id"])
        return no_match()

    adapter.microscope, manager.matcher = released, pause
    run = wait(manager, start(scan, max_tiles=10, initial_autofocus=False))
    assert run["status"] == "paused" and run["can_resume"]
    captured = adapter.serial
    state[changed] = {"id": "external-focus", "verified": True}
    manager.resume("page", run["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "failed" and "focus state changed" in resumed["message"]
    assert adapter.serial == captured and not adapter.commands and not adapter.moves


def test_resume_without_initial_focus_does_not_guess_or_run_autofocus(scan):
    manager, _, adapter, _ = scan

    def pause(*args, **kwargs):
        manager.pause("page", manager.current["id"])
        return no_match()

    manager.matcher = pause
    run = wait(manager, start(scan, max_tiles=10, initial_autofocus=False))
    saved = manager.records.load(run["id"])
    saved.pop("initial_focus")
    manager.records.save(saved)
    with pytest.raises(ValueError, match="cannot resume"):
        manager.resume("page", run["id"])
    assert not adapter.commands and not adapter.moves


def test_legacy_dispatch_replans_pixel_bound_after_a_fresh_encoder_read(scan, monkeypatch):
    manager, _, adapter, _ = scan
    manager.matcher = target_match(
        adapter, {"x": adapter.position["x"] + 1, "y": adapter.position["y"] + 0.5}
    )
    next_step, move = ScanRun.next_step, adapter.move
    drifted, paths = [], []

    def drift(runtime, target):
        leg = next_step(runtime, target)
        if not drifted:
            adapter.position["x"] -= 1 / 4096
            drifted.append(True)
        return leg

    def moved(page, target, check):
        paths.append(
            float(
                np.linalg.norm(MATRIX, axis=0)
                @ np.abs([target[key] - adapter.position[key] for key in ("x", "y")])
            )
        )
        return move(page, target, check)

    monkeypatch.setattr(ScanRun, "next_step", drift)
    adapter.move = moved
    run = wait(manager, start_legacy(scan, max_tiles=20, step_px=30))
    assert run["status"] == "completed", run["message"]
    assert drifted and paths and max(paths) <= 30 + 1e-8
    assert run["planned_step"]["path_px"] <= 30 + 1e-8
