"""Pause, restart and unknown command outcomes must not change search intent."""

import numpy as np
import pytest
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import candidate, start, wait
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.acquisition import KnownCommandFailure


def self_match(manager, adapter, lens):
    old = manager.current["latest_observation"]
    shift = MATRIX @ [adapter.position[key] - old["position_rotations"][key] for key in ("x", "y")]
    return candidate(np.asarray(lens["anchor"]) + shift)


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
    assert len(adapter.commands) == commands + 1
