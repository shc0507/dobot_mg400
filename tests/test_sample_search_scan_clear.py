"""Clearing a search resets its panel without moving equipment or deleting evidence."""

import copy
import threading

import pytest
from test_sample_search_scan import no_match, start, visible, wait
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.scan import ScanManager


def images(manager, identifier):
    return {
        path.name: path.read_bytes() for path in manager.records.directory(identifier).glob("*.png")
    }


def test_clear_terminal_search_keeps_evidence_settings_and_history_without_devices(
    scan, monkeypatch
):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, initial_autofocus=False, confidence_threshold=65.5))
    saved = manager.records.load(run["id"])
    before_images = images(manager, run["id"])
    adapter.control = False

    def unavailable(*args, **kwargs):
        pytest.fail("Clearing search metadata must not read or operate equipment.")

    for name in ("stage", "microscope", "move", "command", "capture", "stop", "stop_owned"):
        monkeypatch.setattr(adapter, name, unavailable)
    result = manager.clear("another-page", run["id"])
    assert result["run"] is None and not result["busy"] and not result["has_control"]
    assert manager.state("page")["run"] is None
    retained = manager.records.load(run["id"])
    assert retained["panel_cleared"] is True
    for key in (
        "settings",
        "reference",
        "xy_profile",
        "pinned",
        "context",
        "status",
        "reason",
        "tiles",
        "latest_observation",
        "latest_match",
        "candidates",
        "log",
    ):
        assert retained[key] == saved[key]
    assert images(manager, run["id"]) == before_images
    assert [row["id"] for row in manager.history()] == [run["id"]]
    assert adapter.moves == [] and adapter.commands == [] and adapter.stops == []


@pytest.mark.parametrize("status", ["paused", "interrupted"])
@pytest.mark.parametrize("pending", [None, {"action": "move", "outcome": "unknown"}])
def test_clear_inactive_continuation_cancels_resume_but_retains_pending_evidence(
    scan, status, pending
):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, initial_autofocus=False))
    manager.current.update(status=status, phase=status, pending=pending)
    manager.records.save(manager.current)
    observation = copy.deepcopy(manager.current["latest_observation"])
    before_images = images(manager, run["id"])
    manager.clear("page", run["id"])
    saved = manager.records.load(run["id"])
    assert saved["status"] == "cancelled" and saved["reason"] == "cleared"
    assert saved["pending"] == pending and saved["latest_observation"] == observation
    assert saved["panel_cleared"] is True
    assert images(manager, run["id"]) == before_images
    assert not manager.history()[0]["can_resume"]
    assert adapter.moves == [] and adapter.commands == [] and adapter.stops == []


def test_restart_does_not_restore_cleared_latest_or_an_older_search(scan):
    manager, owner, _, references = scan
    older = wait(manager, start(scan, initial_autofocus=False))
    newer = wait(manager, start(scan, initial_autofocus=False))
    manager.clear("page", newer["id"])
    restarted = ScanManager(
        owner, manager.records.root, manager.references, matcher=no_match, visibility=visible
    )
    try:
        assert restarted.state("page")["run"] is None
        assert {row["id"] for row in restarted.history()} == {older["id"], newer["id"]}
        assert not restarted.records.load(older["id"]).get("panel_cleared", False)
        assert restarted.references.load(references["id"])["revision"] == references["revision"]
    finally:
        restarted.close()


@pytest.mark.parametrize("pausing", [False, True])
def test_clear_rejects_active_worker_without_cancelling_or_stopping_it(scan, pausing):
    manager, _, adapter, _ = scan
    entered, release = threading.Event(), threading.Event()
    capture = adapter.capture

    def blocked_capture(*args, **kwargs):
        result = capture(*args, **kwargs)
        entered.set()
        assert release.wait(5)
        return result

    adapter.capture = blocked_capture
    job = start(scan, initial_autofocus=False)
    try:
        assert entered.wait(3)
        if pausing:
            manager.pause("page", manager.current["id"])
        current = copy.deepcopy(manager.current)
        with pytest.raises(ValueError):
            manager.clear("page", current["id"])
        assert manager.current == current
        assert not job["cancel"].is_set()
        assert adapter.moves == [] and adapter.commands == [] and adapter.stops == []
    finally:
        release.set()
        wait(manager, job)


def test_stale_clear_cannot_hide_a_replacement_search(scan):
    manager, _, _, _ = scan
    old = wait(manager, start(scan, initial_autofocus=False))
    current = wait(manager, start(scan, initial_autofocus=False))
    before = copy.deepcopy(manager.current)
    with pytest.raises(ValueError):
        manager.clear("page", old["id"])
    assert manager.current == before and manager.current["id"] == current["id"]
    assert not manager.records.load(current["id"]).get("panel_cleared", False)
    assert not manager.records.load(old["id"]).get("panel_cleared", False)


def test_failed_clear_checkpoint_leaves_current_search_visible(scan, monkeypatch):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, initial_autofocus=False))
    before = copy.deepcopy(manager.current)
    saved = manager.records.load(run["id"])

    def fail(*args, **kwargs):
        raise OSError("Disk unavailable")

    monkeypatch.setattr(manager.records, "save", fail)
    with pytest.raises(OSError, match="Disk unavailable"):
        manager.clear("page", run["id"])
    assert manager.current == before
    assert manager.records.load(run["id"]) == saved
    assert adapter.moves == [] and adapter.commands == [] and adapter.stops == []


def test_clear_then_start_uses_current_pose_and_new_settings_without_old_search_progress(scan):
    manager, _, adapter, _ = scan
    old = wait(manager, start(scan, initial_autofocus=False, confidence_threshold=80))
    manager.clear("page", old["id"])
    assert manager.current is None and not manager.busy
    assert adapter.moves == [] and adapter.commands == [] and adapter.stops == []
    adapter.position["x"] += 0.01
    adapter.position["y"] += 0.02
    pose = copy.deepcopy(adapter.position)
    new = wait(
        manager, start(scan, initial_autofocus=False, confidence_threshold=65.5, step_px=100)
    )
    saved = manager.records.load(new["id"])
    assert new["id"] != old["id"] and not saved.get("panel_cleared", False)
    assert new["latest_observation"]["position_rotations"] == pose
    assert new["settings"]["confidence_threshold"] == 65.5
    assert new["settings"]["step_px"] == 100
    assert len(new["tiles"]) == 1 and new["views_used"] == 1
    assert new["candidates"] == [] and new["result"] is None
    assert manager.records.load(old["id"])["panel_cleared"] is True
    assert len(manager.history()) == 2
    assert adapter.moves == [] and adapter.commands == [] and adapter.stops == []
