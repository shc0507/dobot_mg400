"""Search trusts human preparation and never dispatches autofocus or lens selection."""

import pytest
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start, wait

from orchestrator.sample_search.scan import settings


@pytest.mark.parametrize("legacy", [None, False, True])
def test_search_has_no_initial_capture_or_focus_command(scan, legacy):
    manager, _, adapter, _ = scan
    serial = adapter.serial
    adapter.position["x"] += 1
    capture = adapter.capture
    positions = []

    def capture_after_move(*args, **kwargs):
        assert adapter.moves, "First planned field must be reached before any capture."
        positions.append(dict(adapter.position))
        return capture(*args, **kwargs)

    adapter.capture = capture_after_move
    options = {} if legacy is None else {"initial_autofocus": legacy}
    run = wait(manager, start(scan, **options))
    assert run["status"] == "completed", run["message"]
    assert "initial_autofocus" not in run["settings"]
    assert "initial_focus" not in run
    assert adapter.commands == []
    assert adapter.serial == serial + run["grid"]["total"]
    assert positions[0]["x"] == run["grid"]["points"][0]["x"]
    assert positions[0]["y"] == run["grid"]["points"][0]["y"]
    assert run["prepared_view"]["objective_basis"] == "operator_prepared"
    assert run["prepared_view"]["verified"] is False
    assert all(tile["focus"]["status"] == "height_retained" for tile in run["tiles"])
    assert all(tile["focus"]["verified"] is False for tile in run["tiles"])


@pytest.mark.parametrize("value", [None, 0, 1, "false", "true", [], {}])
def test_legacy_autofocus_setting_accepts_only_boolean(value):
    with pytest.raises(ValueError, match="initial_autofocus"):
        settings({"initial_autofocus": value})


@pytest.mark.parametrize("reported", [None, 2])
def test_search_uses_operator_prepared_5x_and_preserves_reported_objective(scan, reported):
    manager, _, adapter, _ = scan
    adapter.lens = reported
    run = wait(manager, start(scan))
    assert run["status"] == "completed", run["message"]
    assert run["prepared_view"]["reported_objective_id"] == reported
    observation = run["latest_observation"]
    assert observation["reported_objective_id"] == reported
    assert observation["objective"] == "5x"
    assert observation["objective_basis"] == "operator_prepared"
    assert adapter.commands == []


def test_actual_objective_change_during_search_still_stops(scan):
    manager, _, adapter, _ = scan
    capture = adapter.capture

    def changed(*args, **kwargs):
        value = capture(*args, **kwargs)
        adapter.lens = 2
        return value

    adapter.capture = changed
    run = wait(manager, start(scan))
    assert run["status"] == "failed"
    assert "objective changed" in run["message"]
    assert run["grid"]["completed"] == 0
    assert adapter.commands == []


@pytest.mark.parametrize("legacy", [False, True])
def test_resume_never_runs_autofocus_even_with_legacy_true_setting(scan, legacy):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, pause_after=1))
    assert run["status"] == "paused"
    saved = manager.records.load(run["id"])
    saved["settings"]["initial_autofocus"] = legacy
    manager.records.save(saved)
    # Resuming from saved history must replace the persisted panel selection.
    manager.records.panel_path.write_text('{"current": null}', encoding="utf-8")
    manager.resume("page", run["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "completed", resumed["message"]
    assert adapter.commands == []
    assert "initial_autofocus" not in resumed["settings"]
    assert manager.records.current_id() == run["id"]


def test_old_calibration_reference_run_remains_readable_but_cannot_resume(scan):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, pause_after=1))
    manager.current.pop("reference_scope")
    manager.records.save(manager.current)
    assert not manager.state("page")["run"]["can_resume"]
    assert "Operation image profile" in manager.state("page")["run"]["resume_blocked_reason"]
    before = list(adapter.moves)
    with pytest.raises(ValueError, match="Operation image profile"):
        manager.resume("page", run["id"])
    assert adapter.moves == before and adapter.commands == []
    assert manager.records.load(run["id"])["tiles"]


def test_pause_after_initial_positioning_before_first_capture_can_resume(scan):
    manager, _, adapter, _ = scan
    adapter.position["x"] += 1
    serial = adapter.serial
    move = adapter.move

    def pause_after_move(*args, **kwargs):
        move(*args, **kwargs)
        manager.pause("page", manager.current["id"])

    adapter.move = pause_after_move
    run = wait(manager, start(scan))
    assert run["status"] == "paused" and run["can_resume"], run["message"]
    assert adapter.serial == serial and run["latest_observation"] is None
    adapter.move = move
    manager.resume("page", run["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "completed", resumed["message"]
    assert adapter.serial == serial + resumed["grid"]["total"]
    assert adapter.commands == []
