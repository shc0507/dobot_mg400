"""Admission cannot absorb Stop or silently replace a pinned search window."""

import pytest
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start, wait


def cancel_during(monkeypatch, manager, owner, phase):
    target, name = (manager, "_admission") if phase == "admission" else (manager.records, "save")
    original = getattr(target, name)
    fired = False

    def interrupted(*args, **kwargs):
        nonlocal fired
        result = original(*args, **kwargs)
        if not fired:
            fired = True
            owner.cancel("page")
        return result

    monkeypatch.setattr(target, name, interrupted)


@pytest.mark.parametrize("phase", ["admission", "save"])
def test_stop_during_start_cannot_launch_or_leave_a_running_record(scan, monkeypatch, phase):
    manager, owner, adapter, _ = scan
    cancel_during(monkeypatch, manager, owner, phase)
    with pytest.raises(ValueError, match="cancelled"):
        start(scan, initial_autofocus=False)
    assert not manager.busy and not adapter.moves and not adapter.commands
    assert all(row["status"] != "running" for row in manager.records.all())


@pytest.mark.parametrize("phase", ["admission", "save"])
def test_stop_during_resume_cannot_launch_or_mark_a_paused_record_running(scan, monkeypatch, phase):
    manager, owner, adapter, _ = scan
    paused = wait(manager, start(scan, initial_autofocus=False, pause_after=1))
    assert paused["status"] == "paused"
    moves, commands = list(adapter.moves), list(adapter.commands)
    cancel_during(monkeypatch, manager, owner, phase)
    with pytest.raises(ValueError, match="cancelled"):
        manager.resume("page", paused["id"])
    assert not manager.busy and adapter.moves == moves and adapter.commands == commands
    assert manager.records.load(paused["id"])["status"] != "running"


def test_resume_uses_pinned_window_even_if_next_start_selection_changes(scan):
    manager, owner, adapter, _ = scan
    paused = wait(manager, start(scan, initial_autofocus=False, pause_after=1))
    pinned = paused["window_profile"]
    other = owner.window_profiles.load(pinned["id"])
    other["name"] = "Next search window"
    other = owner.window_profiles.save(other, as_new=True)
    owner.window_profiles.select(other["id"])
    manager.resume("page", paused["id"])
    completed = wait(manager, manager.active)
    assert completed["status"] == "completed", completed["message"]
    assert completed["window_profile"] == pinned
    assert owner.window_profiles.selected()["id"] == other["id"]
    assert not adapter.commands


@pytest.mark.parametrize("change", ["edit", "delete"])
def test_resume_rejects_pinned_window_file_changes_without_motion(scan, change):
    manager, owner, adapter, _ = scan
    paused = wait(manager, start(scan, initial_autofocus=False, pause_after=1))
    pinned = owner.window_profiles.load(paused["window_profile"]["id"])
    if change == "edit":
        pinned["name"] = "Edited pinned window"
        owner.window_profiles.save(pinned)
    else:
        owner.window_profiles.delete(pinned["id"])
    moves, commands = list(adapter.moves), list(adapter.commands)
    with pytest.raises(ValueError):
        manager.resume("page", paused["id"])
    assert not manager.busy and adapter.moves == moves and adapter.commands == commands
    assert manager.records.load(paused["id"])["status"] == "paused"
