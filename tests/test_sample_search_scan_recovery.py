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


def test_new_search_replaces_paused_run_and_removes_all_its_evidence(scan):
    manager, _, adapter, _ = scan
    capture = adapter.capture

    def pause_capture(*args, **kwargs):
        value = capture(*args, **kwargs)
        manager.pause("page", manager.current["id"])
        return value

    adapter.capture = pause_capture
    paused = wait(manager, start(scan))
    assert paused["status"] == "paused"
    identifier = paused["id"]
    image = paused["latest_observation"]["artifact"]
    directory = manager.records.directory(identifier)
    scratch = directory / "captures" / "pending.png"
    scratch.parent.mkdir(exist_ok=True)
    scratch.write_bytes(b"unfinished capture")
    assert manager.records.thumbnail(identifier, image)
    adapter.capture = capture
    run = wait(manager, start(scan))
    assert run["id"] != identifier and run["status"] == "completed"
    assert not directory.exists() and manager.history() == []
    assert manager.artifact(run["id"], run["latest_observation"]["artifact"]).is_file()
    with pytest.raises(ValueError):
        manager.records.load(identifier)
    for name in ("report.json", "reference.png", image):
        with pytest.raises(ValueError):
            manager.artifact(identifier, name)
    with pytest.raises(ValueError):
        manager.records.thumbnail(identifier, image)
    with pytest.raises(ValueError):
        manager.resume("page", identifier)


def test_new_search_replaces_interrupted_run_without_retaining_a_history(scan):
    manager, _, adapter, _ = scan
    first = wait(manager, start(scan))
    saved = manager.records.load(first["id"])
    saved.update(status="interrupted", phase="interrupted")
    manager.records.save(saved)
    manager.current = saved
    commands = len(adapter.commands)
    run = wait(manager, start(scan))
    assert run["id"] != first["id"]
    assert run["status"] == "completed"
    assert manager.history() == []
    assert not manager.records.directory(first["id"]).exists()
    assert manager.records.current_id() == run["id"]
    assert len(adapter.commands) == commands
