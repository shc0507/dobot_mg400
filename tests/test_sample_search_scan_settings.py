"""Constant capture spacing is validated before hardware admission."""

import pytest
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start

from orchestrator.sample_search.scan import settings


@pytest.mark.parametrize("value", [None, True, False, 0, -1, 2001, 1.5, "200", float("nan")])
def test_scan_step_requires_bounded_integer_raw_pixels(value):
    with pytest.raises(ValueError, match="step_px"):
        settings({"step_px": value})


def test_new_search_defaults_to_constant_spacing_and_has_no_focus_setting():
    result = settings({})
    assert result["step_px"] == 200
    assert "scan_pace" not in result
    assert "initial_autofocus" not in result
    assert "overlap" not in result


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
