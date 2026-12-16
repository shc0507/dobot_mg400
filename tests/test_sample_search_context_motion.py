"""Scan pose evidence does not add a second X/Y admission or arrival check."""

import copy

import pytest
from test_sample_search_scan import no_match, start, wait
from test_sample_search_scan import scan as scan


@pytest.mark.parametrize("delta", [(0, -5 / 4096), (0.25, -0.125)])
def test_stationary_xy_change_during_capture_keeps_measured_evidence_and_finishes(scan, delta):
    manager, _, adapter, _ = scan
    captured = []

    def changed_sample(check):
        # The native request already succeeded and the stage settled. A new
        # stationary sample differs from the saved pose when capture starts.
        adapter.position["x"] += delta[0]
        adapter.position["y"] += delta[1]
        captured.append(dict(adapter.position))
        check()

    adapter.capture_hook = changed_sample
    run = wait(manager, start(scan))

    assert run["status"] == "completed", run["message"]
    assert adapter.moves == run["grid"]["points"]
    assert len(captured) == run["grid"]["total"] == run["grid"]["completed"]
    assert [row["position_rotations"] for row in run["tiles"]] == captured
    assert not adapter.stops and not adapter.commands
    assert not {"stage_target_mismatch", "no_encoder_progress"}.intersection(
        row["code"] for row in run["log"]
    )


def test_resume_accepts_changed_xy_without_rewriting_saved_pose_or_replaying_capture(scan):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, pause_after=1))
    assert run["status"] == "paused" and run["reason"] == "operator_pause"
    original = copy.deepcopy(manager.records.load(run["id"]))
    adapter.position["x"] += 0.5
    adapter.position["y"] += 0.25
    assert original["context"]["position"] != adapter.position
    manager.matcher = no_match

    manager.resume("page", run["id"])
    resumed = wait(manager, manager.active)

    assert resumed["status"] == "completed", resumed["message"]
    assert resumed["tiles"][0] == original["tiles"][0]
    assert resumed["grid"]["completed"] == resumed["grid"]["total"]
    assert len(resumed["tiles"]) == resumed["grid"]["total"]
    assert not adapter.stops and not adapter.commands


@pytest.mark.parametrize(
    "blocker, message",
    [
        ("control", "control was lost"),
        ("stage_instance", "revision changed"),
        ("stage_reference", "revision changed"),
        ("stop", "revision changed"),
        ("microscope", "revision changed"),
        ("insert", "Insert changed"),
        ("limits", "travel limits changed"),
        ("profile", "XY calibration changed"),
        ("fault", "encoder_fault"),
    ],
)
def test_ignoring_xy_pose_changes_does_not_ignore_other_capture_guards(scan, blocker, message):
    manager, owner, adapter, _ = scan
    original_stage = adapter.stage
    captured_before = adapter.serial
    changed = False

    def stage():
        value = original_stage()
        if changed:
            if blocker == "stage_instance":
                value["instance"] = "restarted-stage"
            elif blocker == "limits":
                value["motors"][0]["upper_limit_rotations"] -= 1
            elif blocker == "fault":
                value["motors"][0]["fault"] = "encoder_fault"
        return value

    def change(check):
        nonlocal changed
        changed = True
        adapter.position["x"] += 0.25
        adapter.position["y"] -= 0.125
        if blocker == "control":
            adapter.control = False
        elif blocker == "stage_reference":
            adapter.revision += 1
        elif blocker == "stop":
            adapter.epoch += 1
        elif blocker == "microscope":
            adapter.instance = "restarted-microscope"
        elif blocker == "insert":
            adapter.position["insert"] += 0.25
        elif blocker == "profile":
            owner.stores["xy"].select(None, "5x")
        check()

    adapter.stage, adapter.capture_hook = stage, change
    run = wait(manager, start(scan))

    assert run["status"] == "failed", run["message"]
    assert message in run["message"]
    assert len(adapter.moves) == 1 and not run["tiles"]
    assert adapter.serial == captured_before


@pytest.mark.parametrize("problem", ["stale", "moving", "unavailable_encoder"])
def test_changed_xy_does_not_skip_capture_readiness_deadline(scan, problem):
    manager, _, adapter, _ = scan
    original_stage = adapter.stage
    capture_started = None
    captured_before = adapter.serial

    def stage():
        value = original_stage()
        if capture_started is not None:
            axis = value["motors"][0]
            if problem == "stale":
                axis["telemetry_fresh"] = False
            elif problem == "moving":
                axis["mode"] = "decelerating"
            else:
                axis["encoder"] = "unavailable"
        return value

    def change(check):
        nonlocal capture_started
        capture_started = manager.clock()
        adapter.position["x"] += 0.25
        check()

    adapter.stage, adapter.capture_hook = stage, change
    run = wait(manager, start(scan))

    assert run["status"] == "failed" and run["reason"] == "readiness_timeout", run["message"]
    assert manager.clock() - capture_started == pytest.approx(10)
    assert len(adapter.moves) == 1 and not run["tiles"]
    assert adapter.serial == captured_before
    assert adapter.stops == ["stage", "microscope"]
