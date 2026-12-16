"""Search threshold labels scores without excluding the best captured view."""

import pytest
from test_sample_search_scan import candidate, start, wait
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.match_confidence import CONFIDENCE_VERSION
from orchestrator.sample_search.scan import settings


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
    run = wait(manager, start(scan, confidence_threshold=65, initial_autofocus=False))
    assert run["status"] == "completed", run["message"]
    assert len(seen) > 1 and set(seen) == {65}
    assert adapter.moves and not adapter.commands
    assert run["settings"]["confidence_threshold"] == 65
    assert run["candidates"]
    assert all(item["match_status"] == "low_confidence" for item in run["candidates"])
    assert all(item["match"]["confidence_score"] == 59 for item in run["candidates"])
    report = manager.records.load(run["id"])
    assert report["settings"]["confidence_threshold"] == 65
    assert report["latest_match"]["confidence_version"] == CONFIDENCE_VERSION
