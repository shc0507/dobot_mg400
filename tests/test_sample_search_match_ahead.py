"""Sweeps compare each saved image during the next move, with the same results."""

import threading
import time

import pytest
from test_sample_search_scan import no_match, scored, start, wait
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.scan import ScanManager
from orchestrator.sample_search.scan_survey import PENDING


@pytest.fixture
def ahead(scan):
    manager, *_ = scan
    manager.match_ahead = True
    return scan


def test_only_the_private_worker_runs_beside_stage_moves(scan, tmp_path):
    manager, owner, _, _ = scan
    assert not manager.match_ahead
    default = ScanManager(owner, tmp_path / "other", manager.references)
    try:
        assert default.match_ahead
    finally:
        default.close()


def test_next_move_starts_before_the_comparison_ends(ahead):
    manager, _, adapter, _ = ahead
    second_move, seen = threading.Event(), []
    move = adapter.move

    def moved(*args):
        if adapter.moves:
            second_move.set()
        move(*args)

    def match(*args, **kwargs):
        if not seen:
            seen.append(second_move.wait(5))
        return scored()

    adapter.move, manager.matcher = moved, match
    run = wait(manager, start(ahead))
    assert run["status"] == "completed", run["message"]
    assert seen == [True]


def test_results_and_target_equal_a_sweep_that_waits(ahead):
    manager, _, adapter, _ = ahead

    def sweep(match_ahead):
        scores = iter([12, 33, None, 90])
        manager.match_ahead = match_ahead

        def match(*args, **kwargs):
            score = next(scores)
            return no_match() if score is None else scored(anchor=(310, 230), score=score)

        manager.matcher = match
        run = wait(manager, start(ahead))
        rows = [(r["index"], r["match_status"], r["confidence_score"]) for r in run["tiles"]]
        return run["status"], rows, run["grid"], run["selection"]["target_rotations"]

    assert sweep(True) == sweep(False)
    assert not adapter.stops


def test_pause_keeps_the_result_of_the_last_captured_field(ahead):
    manager, _, _, _ = ahead
    manager.matcher = lambda *args, **kwargs: scored(score=70)
    run = wait(manager, start(ahead, pause_after=1))
    assert run["status"] == "paused" and run["can_resume"]
    assert run["grid"]["completed"] == len(run["tiles"]) >= 1
    assert all(row["confidence_score"] == 70 for row in run["tiles"])
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["status"] == "completed", run["message"]
    assert [row["index"] for row in run["tiles"]] == [0, 1, 2, 3]


def test_stop_ends_the_comparison_and_the_sweep(ahead):
    manager, _, adapter, _ = ahead
    entered = threading.Event()

    def match(reference, image, lens, root, check, **kwargs):
        entered.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            check()
            time.sleep(0.01)
        raise AssertionError("Stop did not reach the comparison.")

    manager.matcher = match
    job = start(ahead)
    assert entered.wait(5)
    manager.cancel("page")
    run = wait(manager, job)
    assert run["status"] == "cancelled" and not run["selection"]
    assert adapter.stops == ["stage", "microscope"]
    assert not [t for t in threading.enumerate() if "_match" in t.name]


def test_failed_comparison_fails_the_search_without_a_final_move(ahead):
    manager, _, adapter, _ = ahead

    def match(*args, **kwargs):
        raise ValueError("Image matching failed. Inspect the reference and captured image.")

    manager.matcher = match
    run = wait(manager, start(ahead))
    assert run["status"] == "failed" and "Image matching failed" in run["message"]
    assert not run["selection"] and len(adapter.moves) < 4


def test_restart_compares_images_that_were_saved_without_a_result(ahead):
    manager, owner, adapter, _ = ahead
    manager.matcher = lambda *args, **kwargs: scored(score=70)
    run = wait(manager, start(ahead, pause_after=1))
    saved = manager.records.load(run["id"])
    saved["tiles"][0].update(match_status=PENDING, confidence_score=None, match={}, accepted=False)
    saved.update(status="running", candidates=[], top_candidates=[])
    manager.records.save(saved)
    manager.close()
    restarted = ScanManager(owner, manager.records.root, manager.references, clock=adapter.clock)
    restarted.readiness_sleep = adapter.clock.sleep
    restarted.matcher = lambda *args, **kwargs: scored(score=88)
    owner.scan = restarted
    try:
        restarted.resume("page", run["id"])
        resumed = wait(restarted, restarted.active)
        assert resumed["status"] == "completed", resumed["message"]
        assert [row["index"] for row in resumed["tiles"]] == [0, 1, 2, 3]
        assert resumed["tiles"][0]["confidence_score"] == 88
        assert all(row["match_status"] == "matched" for row in resumed["tiles"])
    finally:
        restarted.close()
