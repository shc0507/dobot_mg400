"""A saved confidence setting controls target acceptance, not device admission."""

import copy
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import candidate, no_match, start, start_legacy, wait
from test_sample_search_scan import scan as scan  # noqa: F401

from orchestrator.sample_search.coordinates import preview_coordinates
from orchestrator.sample_search.match_confidence import CONFIDENCE_VERSION
from orchestrator.sample_search.scan import settings
from orchestrator.sample_search.scan_candidates import (
    accepted_candidates,
    mark_rim_candidates,
    retain_candidates,
)


def scored(anchor, score, threshold=60):
    result = candidate(anchor)
    result.update(confidence_threshold=threshold, confidence_version=CONFIDENCE_VERSION)
    result["candidates"][0].update(confidence_score=score, accepted=score >= threshold)
    result["status"] = "matched" if score >= threshold else "low_confidence"
    return result


@pytest.mark.parametrize("value", [True, False, None, "60", -1, 101, float("nan"), float("inf")])
def test_invalid_threshold_rejected_before_search_uses_devices(scan, value):
    manager, _, adapter, _ = scan
    with pytest.raises(ValueError, match="Confidence threshold"):
        start(scan, confidence_threshold=value)
    assert not manager.busy and not adapter.moves and not adapter.commands


def test_confidence_defaults_and_endpoints():
    assert settings({})["confidence_threshold"] == 60
    for value in (0, 62.5, 100):
        assert settings({"confidence_threshold": value})["confidence_threshold"] == value


def test_low_confidence_candidates_retained_while_search_continues(scan):
    manager, _, adapter, _ = scan
    seen = []

    def match(*args, **kwargs):
        seen.append(kwargs["confidence_threshold"])
        return scored([320, 240], 59, kwargs["confidence_threshold"])

    manager.matcher = match
    run = wait(manager, start(scan, confidence_threshold=65, max_tiles=4, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    assert len(seen) > 1 and set(seen) == {65}
    assert adapter.moves and not adapter.commands
    assert run["settings"]["confidence_threshold"] == 65
    assert run["candidates"]
    assert all(item["status"] == "low_confidence" for item in run["candidates"])
    assert all(item["match"]["confidence_score"] == 59 for item in run["candidates"])
    report = manager.records.load(run["id"])
    assert report["settings"]["confidence_threshold"] == 65
    assert report["latest_match"]["confidence_version"] == CONFIDENCE_VERSION


def test_legacy_unique_accepted_candidate_centers_with_rejected_alternative_first(scan):
    manager, _, adapter, _ = scan
    desired = {"x": adapter.position["x"] + 0.15, "y": adapter.position["y"] + 0.05}
    seen = []

    def match(*args, **kwargs):
        seen.append(kwargs["confidence_threshold"])
        anchor = np.array([320, 240]) + MATRIX @ [
            adapter.position[key] - desired[key] for key in ("x", "y")
        ]
        result = scored(anchor, 82, kwargs["confidence_threshold"])
        result["candidates"].insert(0, scored([10, 10], 30)["candidates"][0])
        return result

    manager.matcher = match
    run = wait(
        manager, start_legacy(scan, confidence_threshold=75, max_tiles=10, initial_autofocus=False)
    )
    assert run["status"] == "completed", run["message"]
    assert run["result"]["match"]["confidence_score"] == 82
    assert run["result"]["match"]["accepted"]
    assert len(adapter.moves) == 1 and not adapter.commands
    assert len(seen) >= 2 and set(seen) == {75}
    assert len(run["latest_match"]["candidates"]) == 2


def test_rejected_rim_alternative_does_not_block_accepted_target():
    result = scored([320, 240], 90)
    result["candidates"].append(scored([10, 240], 40)["candidates"][0])
    marked = mark_rim_candidates(
        result, {"boundaries": [{"normal_px": [-1, 0], "endpoints": [[100, 0], [100, 480]]}]}
    )
    assert marked["status"] == "matched"
    assert len(accepted_candidates(marked)) == 1
    assert marked["candidates"][1]["visibility"] == "inferred_rim_overlap"
    assert "visibility" not in result["candidates"][1]


def test_legacy_centering_pauses_when_new_image_falls_below_pinned_threshold(scan):
    manager, _, adapter, _ = scan
    seen = []

    def match(*args, **kwargs):
        seen.append(kwargs["confidence_threshold"])
        if len(seen) == 1:
            return scored([305, 235], 90, 75)
        return scored([320, 240], 54.2, 75)

    manager.matcher = match
    run = wait(
        manager, start_legacy(scan, confidence_threshold=75, max_tiles=10, initial_autofocus=False)
    )
    assert run["status"] == "paused" and run["reason"] == "candidate_unconfirmed"
    assert "54.2 / 100" in run["message"] and "75" in run["message"]
    assert run["latest_match"]["candidates"][0]["confidence_score"] == 54.2
    assert seen == [75, 75]
    assert len(adapter.moves) == 1 and not adapter.commands


def test_historical_candidate_reports_remain_readable_without_invented_scores():
    result = candidate([320, 240])
    original = copy.deepcopy(result)
    assert len(accepted_candidates(result)) == 1
    assert result == original
    assert "confidence_score" not in result["candidates"][0]


@pytest.mark.parametrize(
    "first_score, next_score, replace",
    [
        (40, 80, True),
        (80, 40, False),
        (None, 40, True),
        (80, None, False),
    ],
)
def test_legacy_retained_candidate_keeps_best_observation_as_a_coherent_record(
    scan,
    first_score,
    next_score,
    replace,
):
    manager, _, _, _ = scan
    completed = wait(manager, start_legacy(scan, initial_autofocus=False))
    report = manager.records.load(completed["id"])
    runtime = SimpleNamespace(run=report, update=lambda **value: report.update(value))
    first = copy.deepcopy(report["latest_observation"])
    later = copy.deepcopy(first)
    later.update(id="f" * 32, artifact="later.png")
    later["position_rotations"]["x"] += 0.001
    observations = [first, later]
    results = [
        candidate(anchor) if score is None else scored(anchor, score)
        for anchor, score in [([320, 240], first_score), ([322, 241], next_score)]
    ]
    retain_candidates(runtime, first, results[0])
    identity = report["candidates"][0]["id"]
    original_latest = copy.deepcopy(report["latest_match"])
    retain_candidates(runtime, later, results[1])
    assert len(report["candidates"]) == 1
    retained = report["candidates"][0]
    selected = int(replace)
    observation, result = observations[selected], results[selected]
    match = result["candidates"][0]
    assert retained["id"] == identity and retained["observations"] == 2
    assert retained["observation_id"] == observation["id"]
    assert retained["artifact"] == observation["artifact"]
    assert retained["pixel"] == match["anchor"] and retained["match"] == match
    assert retained["status"] == result["status"]
    assert (
        retained["position_rotations"]
        == preview_coordinates(
            observation,
            match["anchor"],
            report["pinned"]["xy"],
        )["target_rotations"]
    )
    assert report["latest_match"] == original_latest


@pytest.mark.parametrize(
    "rotation, ratio, expected, legacy",
    [
        (0, 0.7, "incomplete", False),
        (2, 0.7, "paused", False),
        (0, 0.39, "paused", False),
        (0, 0.7, "incomplete", True),
    ],
)
def test_resume_uses_default_confidence_and_keeps_strict_pose_checks(
    scan, rotation, ratio, expected, legacy
):
    manager, _, adapter, _ = scan
    entered, release = threading.Event(), threading.Event()
    original = adapter.capture

    def capture(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        release.wait(3)
        return result

    adapter.capture = capture
    job = start(scan, confidence_threshold=0, initial_autofocus=False, max_tiles=3)
    assert entered.wait(2)
    manager.pause("page", job["run"]["id"])
    release.set()
    run = wait(manager, job)
    assert run["status"] == "paused" and run["can_resume"]
    if legacy:
        saved = manager.records.load(run["id"])
        saved["settings"].pop("confidence_threshold")
        manager.records.save(saved)
    adapter.capture = original
    seen = []

    def match(*args, **kwargs):
        seen.append((args[0].name, kwargs["confidence_threshold"]))
        if args[0].name != "reference.png":
            value = scored([320, 240], 90)
            value["candidates"][0]["rotation_deg"] = rotation
            value["candidates"][0]["inlier_ratio"] = ratio
            return value
        return no_match()

    manager.matcher = match
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["status"] == expected, run["message"]
    assert seen[0][0] != "reference.png" and seen[0][1] == 60
    expected_threshold = 60 if legacy else 0
    assert all(
        threshold == expected_threshold for name, threshold in seen if name == "reference.png"
    )
    assert run["settings"]["confidence_threshold"] == expected_threshold
    if expected == "paused":
        assert run["reason"] == "resume_image_changed"
        assert not adapter.moves
