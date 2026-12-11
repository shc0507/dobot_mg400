"""Pause, restart and unknown command outcomes must not change search intent."""

import numpy as np
import pytest
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import candidate, start, wait
from test_sample_search_scan import scan as scan


def self_match(manager, adapter, lens):
    old = manager.current["latest_observation"]
    shift = MATRIX @ [adapter.position[key] - old["position_rotations"][key] for key in ("x", "y")]
    return candidate(np.asarray(lens["anchor"]) + shift)


def test_prior_autofocus_failure_does_not_start_or_require_another_focus(scan):
    manager, _, adapter, _ = scan
    adapter.last = {"id": "old", "action": "autofocus", "result": "failed"}

    def command(*args):
        pytest.fail("Search must not send autofocus or lens commands.")

    adapter.command = command
    run = wait(manager, start(scan))
    assert run["status"] == "completed", run["message"]
    assert manager.records.load(run["id"])["pending"] is None
    assert not adapter.commands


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
    assert run["id"] != old["id"] and run["status"] == "completed"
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
    assert run["status"] == "completed"
    assert len(manager.history()) == 1
    assert len(adapter.commands) == commands
