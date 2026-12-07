"""Fixed-distance search settings are checked before hardware admission."""

import pytest
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start

from orchestrator.sample_search.scan import settings


@pytest.mark.parametrize("value", [None, True, False, 0, -1, 2001, 1.5, "200", float("nan")])
def test_scan_step_requires_bounded_integer_raw_pixels(value):
    with pytest.raises(ValueError, match="step_px"):
        settings({"step_px": value})


def test_new_search_defaults_to_small_pixel_distance_and_one_initial_focus():
    result = settings({})
    assert result["step_px"] == 200
    assert result["initial_autofocus"] is True
    assert "overlap" not in result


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
