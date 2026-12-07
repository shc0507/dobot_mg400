"""Survey candidate returns reuse measured paths and preserve command admission."""

import copy

import pytest
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start, wait

from orchestrator.sample_search.scan_runtime import ScanRun, SearchEnd


def completed_walk(scan):
    manager, _, adapter, _ = scan
    job = start(scan, max_tiles=5, step_px=80, initial_autofocus=False)
    run = wait(manager, job)
    first = run["tiles"][0]["observation_id"]
    # This simulated second phase has room for fresh route captures.
    job["run"]["settings"]["max_tiles"] = 40
    return ScanRun(manager, job), adapter, first


def test_candidate_return_follows_saved_route_and_keeps_insert_and_focus(scan):
    runtime, adapter, first = completed_walk(scan)
    origin = copy.deepcopy(runtime.run["tiles"][0]["position_rotations"])
    before = len(adapter.moves)
    runtime.navigation.route_to_observation(first)
    assert len(adapter.moves) > before
    assert adapter.position == pytest.approx(origin, abs=1 / 4096)
    assert not adapter.commands and not adapter.stops
    assert runtime.run["route_continuation"] is None
    assert all(view["focus"]["status"] == "height_retained" for view in runtime.run["motion_views"])


def test_candidate_return_does_not_guess_a_route_across_a_blocked_link(scan):
    runtime, adapter, first = completed_walk(scan)
    for link in runtime.run["navigation"]["links"]:
        link["blocked_by_edge"] = "observed-edge"
    before = copy.deepcopy(adapter.moves)
    with pytest.raises(SearchEnd) as failure:
        runtime.navigation.route_to_observation(first)
    assert failure.value.reason == "candidate_return_route_unavailable"
    assert adapter.moves == before and not adapter.commands


def test_candidate_return_honors_cancellation_before_any_command(scan):
    runtime, adapter, first = completed_walk(scan)
    before = copy.deepcopy(adapter.moves)
    runtime.job["cancel"].set()
    with pytest.raises(ValueError, match="cancelled"):
        runtime.navigation.route_to_observation(first)
    assert adapter.moves == before and not adapter.commands


def test_candidate_return_does_not_reopen_completed_exploration(scan):
    runtime, adapter, first = completed_walk(scan)
    runtime.run["selection"] = {"candidate_id": "pinned"}
    plan = copy.deepcopy(runtime.run["plan"])
    runtime.navigation.route_to_observation(first)
    assert runtime.run["plan"] == plan
    assert adapter.position == pytest.approx(
        runtime.run["tiles"][0]["position_rotations"], abs=1 / 4096
    )
