"""Constant capture spacing is validated before hardware admission."""

import pytest
from test_sample_search_scan import no_match, start, wait
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.scan import ScanManager, settings


@pytest.mark.parametrize("value", [None, True, False, 0, -1, 2001, 1.5, "200", float("nan")])
def test_scan_step_requires_bounded_integer_raw_pixels(value):
    with pytest.raises(ValueError, match="step_px"):
        settings({"step_px": value})


def test_new_search_defaults_to_constant_spacing_and_has_no_focus_setting():
    result = settings({})
    assert result["step_px"] == 642
    assert "scan_pace" not in result
    assert "initial_autofocus" not in result
    assert "overlap" not in result


@pytest.mark.parametrize(
    ("dimensions", "expected"),
    [((2592, 1944), 642), ((480, 640), 158), ((800, 650), 215), ((8192, 8192), 2000)],
)
def test_default_step_rounds_33_percent_of_shorter_side_and_keeps_pixel_overrides(
    dimensions, expected
):
    assert settings({}, dimensions=dimensions)["step_px"] == expected
    assert settings({"step_px": 123}, dimensions=dimensions)["step_px"] == 123
    assert (
        settings({"search_method": "match_current_view"}, dimensions=dimensions)["step_px"] == 200
    )


def test_preview_and_start_use_selected_raw_frame_geometry(scan):
    manager, owner, _, _ = scan
    window = owner.window_profiles.selected()
    preview = manager.plan(
        "page",
        {"window_profile_id": window["id"], "window_profile_revision": window["revision"]},
    )
    state = manager.state("page")
    profile = state["selected_xy_profiles"]["5x"]
    assert state["defaults"]["step_px"] == 642
    assert profile == preview["xy_profile"]
    assert [profile["width"], profile["height"]] == preview["grid"]["dimensions"] == [640, 480]
    run = wait(manager, start(scan))
    assert run["status"] == "completed", run["message"]
    assert run["settings"]["step_px"] == run["grid"]["step_px"] == preview["grid"]["step_px"] == 158
    assert run["grid"]["points"] == preview["grid"]["points"]
    assert not any(entry["code"] == "storage_error" for entry in run["log"])


def test_capture_timing_retains_only_totals_and_rebuilds_from_current_run_on_restart(scan):
    manager, owner, adapter, _ = scan
    delay = 1

    def timed_match(*args, **kwargs):
        adapter.clock.sleep(delay)
        return no_match()

    manager.matcher = timed_match
    paused = wait(manager, start(scan, pause_after=1))
    assert paused["status"] == "paused" and paused["elapsed_s"] > 0
    assert manager.state("page")["seconds_per_capture_by_objective"] == {}
    manager.matcher = timed_match
    first = wait(manager, start(scan))
    assert first["status"] == "completed"
    cleared = manager.clear("page", first["id"])
    assert cleared["seconds_per_capture_by_objective"] == {
        "5x": pytest.approx(first["elapsed_s"] / first["grid"]["completed"])
    }
    delay = 3
    second = wait(manager, start(scan, step_px=50))
    assert second["status"] == "completed"
    captures = first["grid"]["completed"] + second["grid"]["completed"]
    expected = (first["elapsed_s"] + second["elapsed_s"]) / captures
    state = manager.state("page")
    assert state["history"] == []
    assert state["seconds_per_capture_by_objective"] == {"5x": pytest.approx(expected)}
    restarted = ScanManager(owner, manager.records.root, manager.references)
    try:
        assert restarted.state("page")["seconds_per_capture_by_objective"] == {
            "5x": pytest.approx(second["elapsed_s"] / second["grid"]["completed"])
        }
    finally:
        restarted.close()


@pytest.mark.parametrize("value", [None, True, 0, 5, 10])
def test_retired_scan_pace_is_rejected_even_if_value_was_previously_valid(value):
    with pytest.raises(ValueError, match="scan_pace is no longer supported"):
        settings({"scan_pace": value})


def test_constant_step_settings_cannot_mix_with_retired_pace():
    assert settings({"step_px": 123})["step_px"] == 123
    assert "scan_pace" not in settings({"step_px": 123})
    with pytest.raises(ValueError, match="scan_pace is no longer supported"):
        settings({"step_px": 200, "scan_pace": 5})


def test_retired_pace_plan_or_start_never_captures_or_dispatches(scan):
    manager, owner, adapter, _ = scan
    window = owner.window_profiles.selected()
    serial = adapter.serial
    with pytest.raises(ValueError, match="constant step_px"):
        manager.plan(
            "page",
            {
                "window_profile_id": window["id"],
                "window_profile_revision": window["revision"],
                "scan_pace": 5,
            },
        )
    with pytest.raises(ValueError, match="supported automatic search fields"):
        start(scan, scan_pace=5)
    assert serial == adapter.serial and not adapter.moves and not adapter.commands


def test_oversized_frame_step_rejected_before_any_capture_or_motion(scan):
    manager, _, adapter, _ = scan
    serial = adapter.serial
    with pytest.raises(ValueError, match="half the raw image"):
        start(scan, step_px=241)
    assert not adapter.commands and not adapter.moves
    assert adapter.serial == serial
    assert manager.current is None


def test_old_overlap_request_requires_refresh_without_dispatch(scan):
    _, _, adapter, _ = scan
    serial = adapter.serial
    with pytest.raises(ValueError, match="supported automatic search fields"):
        start(scan, overlap=0.25)
    assert not adapter.commands and not adapter.moves
    assert adapter.serial == serial
