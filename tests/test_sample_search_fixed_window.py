"""Fixed windows complete the survey before returning to a captured 5x view."""

import copy

import numpy as np
import pytest
from test_sample_search_scan import no_match, scored, start, wait
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.scan import ScanManager
from orchestrator.sample_search.scan_motion import motion_step, next_leg
from orchestrator.sample_search.scan_planner import create_plan, footprint


def test_grid_is_serpentine_native_quantized_and_includes_both_bounds(scan):
    manager, owner, _, _ = scan
    profile = owner.stores["xy"].selected("5x")
    grid = create_plan(
        {"x": [1, 2], "y": [2, 3]}, profile, {"x": [0, 10], "y": [0, 10]}, step_px=50
    )
    assert grid["total"] == grid["rows"] * grid["columns"]
    assert grid["rows"] > 2 and grid["columns"] > 2
    assert grid["points"][0] == {"x": 1, "y": 2}
    assert grid["points"][grid["columns"] - 1]["x"] == 2
    assert grid["points"][grid["columns"]]["x"] == 2
    assert grid["points"][-1]["y"] == 3
    matrix = np.asarray(grid["mapping"])
    for first, second in zip(grid["points"], grid["points"][1:]):
        displacement = np.array([second[k] - first[k] for k in ("x", "y")])
        assert np.linalg.norm(matrix @ displacement) <= 50 + 1e-9
        assert sum(displacement != 0) == 1
    assert not manager.busy


def test_grid_rejects_excessive_size_before_allocating_or_using_devices(scan):
    _, owner, adapter, _ = scan
    profile = owner.stores["xy"].selected("5x")
    with pytest.raises(ValueError, match="Increase the pixel step"):
        create_plan(
            {"x": [0, 100], "y": [0, 100]}, profile, {"x": [0, 100], "y": [0, 100]}, step_px=1
        )
    assert not adapter.moves and not adapter.commands


def test_entire_rectangle_matched_then_best_target_below_threshold_is_centered(scan):
    manager, _, adapter, _ = scan
    poses = []
    scores = [12, 33, 22, 15]

    def match(*args, **kwargs):
        poses.append(copy.deepcopy(adapter.position))
        assert manager.current.get("selection") is None
        # A nearby off-center feature uses the winning capture's measured pose.
        return scored(anchor=(310, 230), score=scores[len(poses) - 1])

    manager.matcher = match
    run = wait(manager, start(scan, initial_autofocus=False, confidence_threshold=90))
    assert run["status"] == "completed", run["message"]
    assert run["grid"]["completed"] == run["grid"]["total"] == len(poses) == 4
    assert run["grid"]["remaining"] == 0
    assert run["winning_view"]["capture_position_rotations"] == poses[1]
    target = np.array([poses[1][axis] for axis in ("x", "y")]) + np.asarray(
        run["grid"]["inverse_mapping"]
    ) @ [10, 10]
    assert [adapter.position[axis] for axis in ("x", "y")] == pytest.approx(target, abs=1 / 4096)
    assert run["result"]["status"] == "target_centered"
    assert run["winning_view"]["confidence_score"] == 33
    assert not run["winning_view"]["accepted"]
    assert run["selection"]["status"] == "positioned"
    assert len(run["winning_view"]["footprint_rotations"]) == 4
    assert all(
        item["position_rotations"] == item["capture_position_rotations"]
        for item in run["top_candidates"]
    )
    assert len(poses) == 4, "Returning does not run target confirmation or rematching."
    assert not adapter.commands


def test_blank_images_and_no_match_complete_grid_without_edge_detection(scan):
    manager, _, adapter, _ = scan
    manager.matcher = lambda *args, **kwargs: {**no_match(), "status": "no_features"}
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "completed" and run["reason"] == "no_scored_view"
    assert len(run["tiles"]) == run["grid"]["total"]
    assert all(row["confidence_score"] is None for row in run["tiles"])
    assert not run["selection"] and not adapter.commands
    assert not any(key in run for key in ("edge_return", "navigation", "coverage", "plan"))


def test_window_revision_change_blocks_future_grid_motion(scan):
    manager, owner, adapter, _ = scan

    def match(*args, **kwargs):
        profile = owner.window_profiles.selected()
        profile["name"] = "edited during search"
        owner.window_profiles.save(profile)
        return scored()

    manager.matcher = match
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "failed" and "window profile changed" in run["message"]
    assert len(adapter.moves) == 1  # Initial native request; no move after the change.


@pytest.mark.parametrize("workflow", ["survey_then_best_v1", "adaptive_fixed_window_v1"])
def test_old_dynamic_reports_remain_readable_but_not_resumable(scan, workflow):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, initial_autofocus=False))
    report = manager.records.load(run["id"])
    report.update(workflow=workflow, status="paused")
    if workflow == "adaptive_fixed_window_v1":
        report["settings"].pop("step_px")
        report["settings"]["scan_pace"] = 5
        report["grid"].update(adaptive=True, total=None, remaining=None)
    manager.records.save(report)
    manager.current = report
    original = copy.deepcopy(report)
    assert manager.artifact(run["id"], "report.json").is_file()
    assert manager.history() == []
    state = manager.state("page")["run"]
    assert not state["can_resume"]
    assert "Start a new search with constant spacing" in state["resume_blocked_reason"]
    assert state["settings"] == original["settings"]
    assert state["grid"] == original["grid"]
    previous_moves = list(adapter.moves)
    with pytest.raises(ValueError, match="cannot resume"):
        manager.resume("page", run["id"])
    assert adapter.moves == previous_moves
    assert manager.records.load(run["id"]) == original


def test_larger_spacing_reduces_fixed_grid_count_without_changing_bounds(scan):
    manager, owner, adapter, _ = scan
    profile = owner.stores["xy"].selected("5x")
    bounds, limits = {"x": [1, 2], "y": [2, 3]}, {"x": [0, 10], "y": [0, 10]}
    dense = create_plan(bounds, profile, limits, step_px=50)
    sparse = create_plan(bounds, profile, limits, step_px=200)
    assert dense["total"] > sparse["total"]
    assert dense["bounds"] == sparse["bounds"] == bounds
    assert dense["points"][0] == sparse["points"][0] == {"x": 1, "y": 2}
    for plan in (dense, sparse):
        assert max(p["x"] for p in plan["points"]) == 2
        assert max(p["y"] for p in plan["points"]) == 3
    assert not manager.busy and not adapter.moves and not adapter.commands


@pytest.mark.parametrize("scores", [[10, 30, 50, 90], [90, 50, 30, 10], [None] * 4])
def test_matching_scores_do_not_change_planned_capture_positions(scan, scores):
    manager, owner, adapter, _ = scan
    window = owner.window_profiles.selected()
    preview = manager.plan(
        "page",
        {
            "window_profile_id": window["id"],
            "window_profile_revision": window["revision"],
            "step_px": 200,
        },
    )["grid"]
    poses = []

    def match(*args, **kwargs):
        poses.append(adapter.position.copy())
        score = scores[len(poses) - 1]
        return no_match() if score is None else scored(score=score)

    manager.matcher = match
    run = wait(manager, start(scan, step_px=200, initial_autofocus=False))
    assert run["status"] == "completed"
    assert run["workflow"] == "fixed_window_v1"
    assert len(poses) == len(preview["points"])
    for pose, target in zip(poses, preview["points"]):
        assert {axis: pose[axis] for axis in ("x", "y")} == pytest.approx(target, abs=1 / 4096)
    assert run["grid"]["points"] == preview["points"]
    assert run["grid"]["total"] == run["grid"]["completed"] == 4


def test_fixed_motion_and_retry_bound_uses_the_saved_spacing_without_200_pixel_cap():
    run = {"settings": {"step_px": 750}}
    assert motion_step(run) == 750
    leg = next_leg(
        {"x": 1, "y": 2}, {"x": 1.6, "y": 2}, [[1000, 0], [0, 1000]], step_px=motion_step(run)
    )
    assert leg["reaches_target"] and 590 < leg["path_px"] < 610


def test_restart_resume_preserves_fixed_grid_and_never_refocuses(scan):
    manager, owner, adapter, _ = scan
    run = wait(manager, start(scan, pause_after=1, initial_autofocus=False, step_px=200))
    saved = manager.records.load(run["id"])
    assert run["can_resume"] and run["grid"]["completed"] == 1
    manager.close()
    restarted = ScanManager(
        owner,
        manager.records.root,
        manager.references,
        matcher=lambda *args, **kwargs: scored(score=30),
        clock=adapter.clock,
    )
    restarted.readiness_sleep = adapter.clock.sleep
    owner.scan = restarted
    try:
        assert restarted.current["grid"] == saved["grid"]
        restarted.resume("page", run["id"])
        resumed = wait(restarted, restarted.active)
        assert resumed["status"] == "completed", resumed["message"]
        assert resumed["grid"]["total"] == resumed["grid"]["completed"] == 4
        assert resumed["tiles"][0] == saved["tiles"][0]
        assert not adapter.commands
    finally:
        restarted.close()


def test_footprint_uses_current_capture_and_matrix_not_saved_affine_offset(scan):
    _, owner, _, _ = scan
    profile = owner.stores["xy"].selected("5x")
    grid = create_plan({"x": [1, 2], "y": [2, 3]}, profile, {"x": [0, 10], "y": [0, 10]})
    pose = {"x": 6, "y": 7}
    polygon = footprint(grid, pose)
    assert np.mean([[p["x"], p["y"]] for p in polygon], axis=0) == pytest.approx([6, 7])
    image_corners = [
        np.asarray(grid["mapping"]) @ ([pose[k] - p[k] for k in ("x", "y")]) + [320, 240]
        for p in polygon
    ]
    assert np.asarray(image_corners) == pytest.approx(
        np.array([[0, 0], [640, 0], [640, 480], [0, 480]]), abs=1e-9
    )


def test_time_allowance_pauses_and_resume_keeps_processed_fields_without_refocus(scan):
    manager, _, adapter, _ = scan
    matched = []

    def match(*args, **kwargs):
        matched.append(adapter.position.copy())
        if len(matched) == 1:
            adapter.clock.sleep(31)
        return scored(score=len(matched))

    manager.matcher = match
    run = wait(manager, start(scan, max_seconds=30, initial_autofocus=False))
    assert run["status"] == "paused" and run["reason"] == "time_budget"
    assert run["grid"]["completed"] == 1 and run["can_resume"]
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["status"] == "completed", run["message"]
    assert len(matched) == 4 and not adapter.commands


def test_owned_move_adopts_settled_pose_instead_of_first_idle_read(scan):
    manager, _, adapter, _ = scan
    read, move = adapter.stage, adapter.move
    started = None

    def moved(*args):
        nonlocal started
        move(*args)
        started = adapter.clock()

    def stage():
        if started is not None and adapter.clock() - started < 0.35:
            # Native idle precedes a small final mechanical/encoder settlement.
            adapter.position["y"] += 1 / 4096
        return read()

    adapter.move, adapter.stage = moved, stage
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "completed", run["message"]
    assert run["grid"]["completed"] == 4
    assert manager.records.load(run["id"])["context"]["position"] == adapter.position


@pytest.mark.parametrize("limit", ["image", "report"])
def test_evidence_limits_preserve_readable_partial_report_without_return(scan, monkeypatch, limit):
    from orchestrator.sample_search import scan_records

    manager, _, adapter, _ = scan
    original = manager.matcher

    def match(*args, **kwargs):
        result = original(*args, **kwargs)
        if manager.current["grid"]["completed"] == 0:
            if limit == "image":
                monkeypatch.setattr(scan_records, "MAX_RUN_BYTES", 1)
            else:
                size = len(__import__("json").dumps(manager.current).encode())
                monkeypatch.setattr(scan_records, "MAX_REPORT_BYTES", size + 65536 + 100)
        return result

    manager.matcher = match
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "incomplete" and run["reason"] == "storage_budget", run["message"]
    saved = manager.records.load(run["id"])
    assert saved["reason"] == "storage_budget" and saved["grid"]["remaining"] > 0
    assert not saved["selection"] and not adapter.stops


def test_storage_exhaustion_with_pending_physical_command_requests_owned_stops(scan):
    from orchestrator.sample_search.scan_records import StorageLimitError

    manager, _, adapter, _ = scan

    def pending(*args, **kwargs):
        raise StorageLimitError("The search report reached its storage limit.")

    adapter.move = pending
    run = wait(manager, start(scan))
    assert run["reason"] == "storage_budget" and not run["can_resume"]
    assert adapter.stops == ["stage", "microscope"]
    saved = manager.records.load(run["id"])
    assert saved["pending"]["kind"] == "moving"
    assert saved["stop_results"]


def central_view_run(rows):
    """Views on a 100 pixel per rotation grid. Each row is (score, target x, pixels off center)."""
    tiles = []
    for index, (score, x, off) in enumerate(rows):
        pose = {"x": x + off / 100, "y": 2.0, "insert": 3.0}
        tiles.append(
            {
                "index": index,
                "confidence_score": score,
                "width": 640,
                "height": 480,
                "capture_position_rotations": pose,
                "match": {"anchor": [320 + off, 240]},
            }
        )
    scoring = [row for row in tiles if row["confidence_score"] is not None]
    mapping = np.array([[100.0, 0.0], [0.0, 100.0]])
    return {
        "tiles": tiles,
        "candidates": sorted(scoring, key=lambda row: -row["confidence_score"])[:5],
        "grid": {"mapping": mapping.tolist(), "inverse_mapping": np.linalg.inv(mapping).tolist()},
    }


@pytest.mark.parametrize(
    "rows,chosen",
    [
        # Equal evidence for 1 target: the most central image measures it best.
        ([(98.6, 5, 300), (98.3, 5, 40), (98.5, 5, 120), (None, 5, 0)], 1),
        # The central image can lie outside the 5 highest scores.
        ([(99 - i / 10, 5, 300 - i) for i in range(6)] + [(97, 5, 10)], 6),
        # A clearly lower score or another target never replaces the best score.
        ([(98.6, 5, 300), (90, 5, 5)], 0),
        ([(98.6, 5, 300), (98.5, 9, 0)], 0),
    ],
)
def test_final_target_uses_the_most_central_view_of_the_best_target(rows, chosen):
    from orchestrator.sample_search.scan_survey import best_view

    assert best_view(central_view_run(rows))["index"] == chosen
