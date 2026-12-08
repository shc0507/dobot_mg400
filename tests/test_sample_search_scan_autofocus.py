"""Only the initial view may use explicitly requested operator-assumed focus."""

import pytest
from test_sample_search_scan import no_match, start, wait
from test_sample_search_scan import scan as scan
from test_sample_search_scan_recovery import self_match

from orchestrator.sample_search.acquisition import KnownCommandFailure
from orchestrator.sample_search.scan import settings


def test_initial_autofocus_defaults_on(scan):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan))
    assert run["status"] == "completed", run["message"]
    assert run["settings"]["initial_autofocus"] is True
    assert run["initial_focus"]["verified"] is True
    assert run["tiles"][0]["focus"]["status"] == "height_retained"
    assert [action for action, _ in adapter.commands] == ["autofocus"]


@pytest.mark.parametrize("value", [None, 0, 1, "false", "true", [], {}])
def test_initial_autofocus_accepts_only_boolean(value):
    with pytest.raises(ValueError, match="initial_autofocus"):
        settings({"initial_autofocus": value})


def test_initial_autofocus_off_uses_survey_without_claiming_verified_focus(scan):
    manager, _, adapter, _ = scan
    serial = adapter.serial
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "completed", run["message"]
    assert not adapter.commands and adapter.moves
    assert adapter.serial == serial + run["grid"]["total"] + 1
    assert run["settings"]["initial_autofocus"] is False
    assert run["initial_view_started"] is True
    focus = run["initial_focus"]["focus"]
    assert focus["status"] == "operator_assumed" and focus["verified"] is False
    assert focus["source"] == "operator_initial_view"
    assert run["tiles"][0]["focus"]["initial_status"] == "operator_assumed"
    saved = manager.records.load(run["id"])
    assert saved["settings"]["initial_autofocus"] is False
    assert saved["tiles"][0]["focus"]["verified"] is False


def test_initial_autofocus_off_keeps_height_at_later_scan_positions(scan):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "completed", run["message"]
    assert len(adapter.moves) >= 1
    assert [action for action, _ in adapter.commands] == []
    assert run["tiles"][0]["focus"]["status"] == "height_retained"
    assert run["tiles"][1]["focus"]["status"] == "height_retained"
    assert run["tiles"][1]["focus"]["verified"] is False


@pytest.mark.parametrize("old_settings", [False, True])
def test_resume_never_runs_autofocus(scan, old_settings):
    manager, _, adapter, _ = scan
    capture = adapter.capture

    def pause_capture(*args, **kwargs):
        value = capture(*args, **kwargs)
        manager.pause("page", manager.current["id"])
        return value

    adapter.capture = pause_capture
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "paused" and not adapter.commands
    adapter.capture = capture

    def match(reference, image, lens, *args, **kwargs):
        return (
            self_match(manager, adapter, lens) if reference.name != "reference.png" else no_match()
        )

    manager.matcher = match
    if old_settings:
        saved = manager.records.load(run["id"])
        saved["settings"].pop("initial_autofocus")
        saved.pop("initial_view_started")
        manager.records.save(saved)
    manager.resume("page", run["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "completed", resumed["message"]
    assert [action for action, _ in adapter.commands] == []
    assert resumed["settings"]["initial_autofocus"] is old_settings
    assert resumed["latest_observation"]["focus"]["status"] == "height_retained"


@pytest.mark.parametrize("failure", ["autofocus_failed", "focus_not_verified"])
def test_initial_autofocus_failure_reports_specific_reason(scan, failure):
    manager, _, adapter, _ = scan
    if failure == "autofocus_failed":

        def failed(*args):
            adapter.last = {"id": "failed-current", "action": "autofocus", "result": "failed"}
            raise KnownCommandFailure("autofocus", "failed-current", "Focus scores were flat.")

        adapter.command = failed
    else:
        capture = adapter.capture

        def unverified(*args, **kwargs):
            observed = capture(*args, **kwargs)
            observed["focus"] = {"verified": False, "status": "unverified"}
            return observed

        adapter.capture = unverified
    run = wait(manager, start(scan))
    assert run["status"] == "paused" and run["reason"] == failure
    assert run["message"]
    assert not adapter.moves
