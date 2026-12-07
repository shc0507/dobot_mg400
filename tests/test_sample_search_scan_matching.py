"""Private image workers remain cancellable and preserve raw image coordinates."""

import copy

import cv2
import numpy as np
import pytest
from test_sample_search_matching import textured
from test_sample_search_scan import candidate

from orchestrator.sample_search import scan_matching
from orchestrator.sample_search.scan_candidates import mark_rim_candidates


def images(tmp_path):
    reference = textured()
    image = np.full((400, 600, 3), 35, dtype=np.uint8)
    image[120:320, 200:440] = reference
    ref, frame = tmp_path / "reference.png", tmp_path / "frame.png"
    cv2.imwrite(str(ref), reference)
    cv2.imwrite(str(frame), image)
    lens = {"anchor": [110, 90], "roi": [0, 0, 240, 200], "exclusions": []}
    return ref, frame, lens


@pytest.mark.parametrize("crop", [None, {"x": 0.25, "y": 0.2, "width": 0.6, "height": 0.7}])
def test_private_worker_returns_raw_coordinates(tmp_path, crop):
    ref, frame, lens = images(tmp_path)
    result = scan_matching.match_pair(
        ref, frame, lens, tmp_path / "jobs", lambda: None, focus_roi=crop
    )
    assert result["status"] == "matched"
    assert result["candidates"][0]["anchor"] == pytest.approx([310, 210], abs=1)
    assert len(list((tmp_path / "jobs").glob("*/result.json"))) == 1
    assert not (tmp_path / "matching").exists()


def test_private_worker_retains_candidate_below_requested_threshold(tmp_path):
    ref, frame, lens = images(tmp_path)
    result = scan_matching.match_pair(
        ref, frame, lens, tmp_path / "jobs", lambda: None, confidence_threshold=100
    )
    assert result["confidence_threshold"] == 100
    assert result["confidence_version"] == "geometric-quality-v1"
    assert result["status"] == "low_confidence"
    assert result["candidates"] and not any(item["accepted"] for item in result["candidates"])
    assert result["candidates"][0]["anchor"] == pytest.approx([310, 210], abs=1)


@pytest.mark.parametrize("reason", ["cancel", "deadline"])
def test_private_worker_terminates_when_cancelled_or_timed_out(tmp_path, monkeypatch, reason):
    ref, frame, lens = images(tmp_path)
    processes = []

    class WaitingProcess:
        returncode = None

        def __init__(self, *args, **kwargs):
            self.killed, self.waited = False, False
            processes.append(self)

        def poll(self):
            return self.returncode

        def kill(self):
            self.killed, self.returncode = True, -1

        def wait(self, timeout):
            self.waited = True

    checks = []

    def check():
        checks.append(True)
        if len(checks) > 1 and reason == "cancel":
            raise ValueError("cancelled")

    monkeypatch.setattr(scan_matching.subprocess, "Popen", WaitingProcess)
    monkeypatch.setattr(scan_matching, "MATCH_TIMEOUT", 0)
    with pytest.raises(ValueError, match="cancelled|timed out"):
        scan_matching.match_pair(ref, frame, lens, tmp_path / "jobs", check)
    assert len(processes) == 1 and processes[0].killed and processes[0].waited


def test_rim_mask_keeps_ambiguous_results_and_does_not_extrapolate_curves():
    boundary = {
        "endpoints": [[100, 50], [100, 200]],
        "polyline_px": [[100, 50], [140, 120], [100, 200]],
        "normal_px": [-1, 0],
    }
    visibility = {"boundaries": [boundary]}
    blocked = mark_rim_candidates(candidate([120, 120]), visibility)
    assert blocked["status"] == "unusable"
    assert blocked["candidates"][0]["visibility"] == "inferred_rim_overlap"
    # Endpoint-chord masking would incorrectly block this pixel on a curved opening.
    clear = mark_rim_candidates(candidate([150, 120]), visibility)
    assert clear["status"] == "matched"
    unobserved = mark_rim_candidates(candidate([20, 230]), visibility)
    assert unobserved["status"] == "matched"
    ambiguous = candidate([120, 120])
    ambiguous["status"] = "ambiguous"
    ambiguous["candidates"].append(copy.deepcopy(clear["candidates"][0]))
    result = mark_rim_candidates(ambiguous, visibility)
    assert result["status"] == "ambiguous" and len(result["candidates"]) == 2
