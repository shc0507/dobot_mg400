"""Marked targets and linked objective scans use measured, objective-specific geometry."""

import copy
import threading
from uuid import uuid4

import numpy as np
import pytest
from test_sample_search_scan import no_match, scored, start
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.calibration_profiles import (
    calculate_profile,
    new_calibration,
    set_points,
)
from orchestrator.sample_search.scan import ScanManager
from orchestrator.sample_search.scan_planner import footprint
from stage_controller.protocol import target_counts

MATRIX_5X = np.array([[-800.0, 200.0], [100.0, 900.0]])
# Independent synthetic optics keep the full workflow small; no nominal lens
# magnification ratio is assumed by the implementation or these tests.
MATRIX_20X = np.array([[-920.0, 250.0], [180.0, 1050.0]])
CENTER = np.array([320.0, 240.0])


def wait(manager, job):
    # Objective refinement writes more real checkpoints than the small 5x fixture.
    if job:
        job["thread"].join(60)
        assert not job["thread"].is_alive(), manager.current
    return manager.state("page")["run"]


@pytest.fixture
def refinement(scan):
    manager, owner, adapter, reference = scan
    original = owner.stores["xy"].selected("5x")
    for objective, matrix in (("5x", MATRIX_5X), ("20x", MATRIX_20X)):
        points = copy.deepcopy(original["lenses"]["5x"]["points"])
        for point in points:
            position = point["position_rotations"]
            delta = np.array([position[axis] - base for axis, base in (("x", 1), ("y", 2))])
            point["pixel"] = (CENTER + MATRIX_5X @ delta).tolist()
            stage_delta = np.linalg.solve(matrix, MATRIX_5X @ delta)
            for axis, base, displacement in zip(("x", "y"), (1, 2), stage_delta):
                position[axis] = float(base + displacement)
        draft = new_calibration("xy", bindings=original["bindings"], objective=objective)
        profile = calculate_profile(set_points(draft, objective, points), objective)
        saved = owner.stores["xy"].save(profile)
        owner.stores["xy"].select(saved["id"], objective)
    image = manager.references.image_path(reference["lenses"]["5x"]["image_id"]).read_bytes()
    reference = manager.references.update(
        reference["id"], reference["revision"], objective="5x", anchor=[70, 120]
    )
    reference = manager.references.update(
        reference["id"], reference["revision"], objective="20x", image=image, anchor=[90, 110]
    )
    return manager, owner, adapter, reference


def completed_5x(values, *, anchor=(400, 180), score=45):
    manager, _, _, _ = values
    calls = []

    def match(*args, **kwargs):
        calls.append(True)
        return scored(anchor=anchor, score=score if len(calls) == 1 else 1)

    manager.matcher = match
    result = wait(manager, start(values, step_px=240, confidence_threshold=99))
    assert result["status"] == "completed", result["message"]
    return result


def start_20x(values, parent, **extra):
    manager, _, _, reference = values
    manager.start(
        "page",
        {
            "objective": "20x",
            "parent_run_id": parent["id"],
            "reference_id": reference["id"],
            "reference_revision": reference["revision"],
            "step_px": 240,
            **extra,
        },
    )
    return manager.active


def expected_center(view, matrix):
    pose = np.array([view["capture_position_rotations"][axis] for axis in ("x", "y")])
    return pose + np.linalg.solve(matrix, CENTER - np.array(view["match"]["anchor"]))


def native_xy(vector):
    return {axis: target_counts(float(value)) / 4096 for axis, value in zip(("x", "y"), vector)}


def test_marked_center_uses_matched_raw_anchor_full_affine_and_ignores_threshold(refinement):
    manager, _, adapter, reference = refinement
    run = completed_5x(refinement)
    best = run["winning_view"]
    expected = expected_center(best, MATRIX_5X)
    assert best["match"]["anchor"] != reference["lenses"]["5x"]["anchor"]
    assert best["confidence_score"] < run["settings"]["confidence_threshold"]
    assert run["result"]["status"] == "target_centered"
    assert run["grid"]["remaining"] == 0
    assert adapter.moves[-1] == native_xy(expected)
    assert best["footprint_rotations"] == footprint(run["grid"], best["capture_position_rotations"])
    assert best["footprint_rotations"] != footprint(run["grid"], adapter.position)
    assert not adapter.commands
    assert manager.state("page")["refinement"]["ready"]


def test_20x_sweeps_parent_capture_footprint_with_20x_mapping_and_centers(refinement):
    manager, owner, adapter, _ = refinement
    parent = completed_5x(refinement)
    saved_parent = manager.records.load(parent["id"])
    adapter.lens = 2  # The human changes the objective before starting the next scan.
    manager.matcher = lambda *args, **kwargs: scored(anchor=(350, 220), score=30)
    child = wait(manager, start_20x(refinement, parent, confidence_threshold=99))
    assert child["status"] == "completed", child["message"]
    assert child["objective"] == "20x" and child["parent_run_id"] == parent["id"]
    assert np.allclose(child["grid"]["mapping"], MATRIX_20X)
    assert child["xy_profile"]["id"] == owner.stores["xy"].selected("20x")["id"]
    assert child["grid"]["remaining"] == 0
    assert child["grid"]["total"] > parent["grid"]["total"]
    assert all(row["width"] == 640 and row["height"] == 480 for row in child["tiles"])
    parent_corners = np.array(
        [
            [point[axis] for axis in ("x", "y")]
            for point in parent["winning_view"]["footprint_rotations"]
        ]
    )
    origin = np.array(
        [parent["winning_view"]["capture_position_rotations"][axis] for axis in ("x", "y")]
    )
    for point in child["grid"]["points"]:
        raw = CENTER - MATRIX_5X @ (np.array([point["x"], point["y"]]) - origin)
        assert -1 <= raw[0] <= 641 and -1 <= raw[1] <= 481
    assert np.ptp(parent_corners[:, 0]) > 0 and np.ptp(parent_corners[:, 1]) > 0
    assert adapter.moves[-1] == native_xy(expected_center(child["winning_view"], MATRIX_20X))
    assert manager.records.load(parent["id"]) == saved_parent
    assert not adapter.commands


def test_20x_requires_completed_parent_with_a_scored_winner(refinement):
    manager, _, adapter, _ = refinement
    manager.matcher = no_match
    parent = wait(manager, start(refinement, step_px=240))
    assert parent["status"] == "completed" and not parent["winning_view"]
    count = len(adapter.moves)
    assert not manager.state("page")["refinement"]["ready"]
    with pytest.raises(ValueError):
        start_20x(refinement, parent)
    assert len(adapter.moves) == count and not adapter.commands


def test_20x_cannot_start_from_a_paused_5x_scan(refinement):
    manager, _, adapter, _ = refinement
    manager.matcher = lambda *args, **kwargs: scored()
    parent = wait(manager, start(refinement, step_px=240, pause_after=1))
    assert parent["status"] == "paused"
    count = len(adapter.moves)
    with pytest.raises(ValueError):
        start_20x(refinement, parent)
    assert len(adapter.moves) == count


def test_20x_pause_resume_preserves_parent_grid_and_does_not_change_focus(refinement):
    manager, _, adapter, _ = refinement
    parent = completed_5x(refinement)
    adapter.lens = 2
    calls = []

    def pause_match(*args, **kwargs):
        calls.append(True)
        if len(calls) == 1:
            manager.pause("page", manager.current["id"])
        return scored(anchor=(350, 220), score=35)

    manager.matcher = pause_match
    child = wait(manager, start_20x(refinement, parent))
    assert child["status"] == "paused"
    points = copy.deepcopy(child["grid"]["points"])
    first_view = copy.deepcopy(child["tiles"][0])
    manager.matcher = lambda *args, **kwargs: scored(anchor=(350, 220), score=35)
    manager.resume("page", child["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "completed", resumed["message"]
    assert resumed["grid"]["points"] == points and resumed["tiles"][0] == first_view
    assert not adapter.commands


def test_legacy_5x_resume_keeps_original_capture_pose_return(refinement):
    manager, _, adapter, _ = refinement
    parent = completed_5x(refinement)
    saved = manager.records.load(parent["id"])
    saved.pop("finish_mode")
    saved.update(status="paused", result=None, selection=None, planned_step=None)
    manager.records.save(saved)
    manager.resume("page", saved["id"])
    resumed = wait(manager, manager.active)
    best = resumed["winning_view"]
    expected = np.array([best["capture_position_rotations"][axis] for axis in ("x", "y")])
    assert resumed["result"]["status"] == "best_view_positioned"
    assert adapter.moves[-1] == native_xy(expected)


def test_clear_parent_preserves_paused_child_and_its_pinned_window(refinement):
    manager, owner, adapter, reference = refinement
    parent = completed_5x(refinement)
    adapter.lens = 2

    def pause_match(*args, **kwargs):
        manager.pause("page", manager.current["id"])
        return scored(anchor=(350, 220), score=35)

    manager.matcher = pause_match
    child = wait(manager, start_20x(refinement, parent))
    assert child["status"] == "paused"
    saved_child = manager.records.load(child["id"])
    state = manager.clear("page", parent["id"])
    assert state["runs_by_objective"]["5x"] is None
    assert state["runs_by_objective"]["20x"]["id"] == child["id"]
    assert not state["refinement"]["ready"]
    assert manager.records.load(child["id"]) == saved_child
    assert not manager.records.directory(parent["id"]).exists()
    with pytest.raises(ValueError):
        start_20x(refinement, parent)

    manager.matcher = lambda *args, **kwargs: scored(anchor=(350, 220), score=35)
    manager.resume("page", child["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "completed", resumed["message"]
    assert resumed["grid"]["points"] == child["grid"]["points"]
    assert resumed["grid"]["polygon"] == parent["winning_view"]["footprint_rotations"]
    assert not adapter.commands

    manager.clear("page", child["id"])
    restarted = ScanManager(owner, manager.records.root, manager.references)
    try:
        cleared = restarted.state("page")
        assert cleared["runs_by_objective"] == {"5x": None, "20x": None, "50x": None}
        assert not cleared["refinement"]["ready"]
        assert manager.references.load(reference["id"]) == reference
        assert owner.stores["xy"].selected("20x") is not None
    finally:
        restarted.close()


def test_parent_profile_can_gain_20x_image_after_5x_completes(refinement):
    manager, _, adapter, reference = refinement
    parent = completed_5x(refinement)
    original = manager.records.load(parent["id"])
    updated = manager.references.update(
        reference["id"], reference["revision"], objective="20x", anchor=[160, 170]
    )
    values = (*refinement[:3], updated)
    adapter.lens = 2
    manager.matcher = lambda *args, **kwargs: scored(anchor=(320, 240), score=30)
    child = wait(manager, start_20x(values, parent))
    assert child["status"] == "completed", child["message"]
    assert child["reference"]["revision"] == updated["revision"]
    assert child["reference"]["revision"] != parent["reference"]["revision"]
    assert manager.records.load(parent["id"]) == original


def test_clear_20x_does_not_restore_an_older_child(refinement):
    manager, _, adapter, _ = refinement
    parent = completed_5x(refinement)
    adapter.lens = 2
    manager.matcher = lambda *args, **kwargs: scored(anchor=(320, 240), score=30)
    first = wait(manager, start_20x(refinement, parent))
    assert first["status"] == "completed", first["message"]
    second = wait(manager, start_20x(refinement, parent))
    assert second["status"] == "completed", second["message"]
    assert not manager.records.directory(first["id"]).exists()
    assert manager.artifact(second["id"], "report.json").exists()
    state = manager.clear("page", second["id"])
    assert state["runs_by_objective"]["20x"] is None
    assert state["runs_by_objective"]["5x"]["id"] == parent["id"]
    assert state["refinement"]["ready"]
    assert not manager.records.directory(second["id"]).exists()
    assert state["history"] == []


def test_centering_trusts_native_completion_without_correcting_measured_xy(refinement):
    manager, _, adapter, _ = refinement
    original_move = adapter.move

    def move(page, target, check):
        original_move(page, target, check)
        if manager.current.get("selection"):
            adapter.position["x"] += 0.02
            adapter.position["y"] -= 0.02

    adapter.move = move
    run = completed_5x(refinement)
    expected = native_xy(expected_center(run["winning_view"], MATRIX_5X))
    assert adapter.moves[-1] == expected
    assert run["selection"]["completion_basis"] == "stage_handler"
    assert run["selection"]["actual_rotations"]["x"] != expected["x"]
    assert not any(
        entry["code"] in {"stage_target_mismatch", "no_encoder_progress"} for entry in run["log"]
    )


def test_active_child_blocks_clearing_either_objective(refinement):
    manager, _, adapter, _ = refinement
    parent = completed_5x(refinement)
    adapter.lens = 2
    entered, release = threading.Event(), threading.Event()

    def match(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return scored()

    manager.matcher = match
    child_job = start_20x(refinement, parent)
    try:
        assert entered.wait(10)
        for identifier in (parent["id"], child_job["run"]["id"]):
            with pytest.raises(ValueError, match="Stop the current search"):
                manager.clear("page", identifier)
        assert manager.records.load(parent["id"])["status"] == "completed"
    finally:
        manager.cancel("page")
        release.set()
    stopped = wait(manager, child_job)
    assert stopped["status"] == "cancelled"


def test_replacing_20x_removes_only_the_previous_20x_result(refinement):
    manager, _, _, _ = refinement
    parent = completed_5x(refinement)
    original_parent = manager.records.load(parent["id"])
    image = manager.records.directory(parent["id"]) / "reference.png"
    unrelated = {
        **copy.deepcopy(parent),
        "id": uuid4().hex,
        "objective": "20x",
        "parent_run_id": None,
    }
    manager.records.create(unrelated, image)
    child = {
        **copy.deepcopy(parent),
        "id": uuid4().hex,
        "objective": "20x",
        "parent_run_id": parent["id"],
        "status": "paused",
    }
    manager.records.create(child, image)
    assert manager.records.load(parent["id"]) == original_parent
    assert manager.records.load(child["id"])["parent_run_id"] == parent["id"]
    assert not manager.records.directory(unrelated["id"]).exists()
    assert image.is_file()
    with pytest.raises(ValueError):
        manager.records.load(unrelated["id"])
