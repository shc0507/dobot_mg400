"""The third objective uses its immediate parent's measured image footprint."""

import copy
import io
from uuid import uuid4

import numpy as np
import pytest
from PIL import Image
from test_sample_search_refinement_integration import (
    CENTER,
    MATRIX_20X,
    completed_5x,
    expected_center,
    native_xy,
    start_20x,
    wait,
)
from test_sample_search_refinement_integration import refinement as refinement
from test_sample_search_scan import no_match, scored
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.calibration_profiles import (
    calculate_profile,
    new_calibration,
    set_points,
)
from orchestrator.sample_search.scan import ScanManager
from orchestrator.sample_search.scan_planner import footprint

MATRIX_50X = np.array([[-1200.0, -180.0], [270.0, 1300.0]])


@pytest.fixture
def fifty(refinement):
    _, owner, _, _ = refinement
    original = owner.stores["xy"].selected("5x")
    points = copy.deepcopy(original["lenses"]["5x"]["points"])
    for point in points:
        delta = np.linalg.solve(MATRIX_50X, np.asarray(point["pixel"]) - CENTER)
        point["position_rotations"].update(x=float(1 + delta[0]), y=float(2 + delta[1]))
    draft = new_calibration("xy", bindings=original["bindings"], objective="50x")
    profile = calculate_profile(set_points(draft, "50x", points), "50x")
    saved = owner.stores["xy"].save(profile)
    owner.stores["xy"].select(saved["id"], "50x")
    return refinement


def add_50x_image(values):
    manager, owner, adapter, reference = values
    image = io.BytesIO()
    Image.new("RGB", (640, 480), (160, 70, 100)).save(image, format="PNG")
    reference = manager.references.update(
        reference["id"],
        reference["revision"],
        objective="50x",
        image=image.getvalue(),
        anchor=[45, 60],
    )
    return manager, owner, adapter, reference


def completed_20x(values):
    manager, _, adapter, _ = values
    five = completed_5x(values)
    adapter.lens = 2  # Simulate the human's lens selection, without a device command.
    manager.matcher = lambda *args, **kwargs: scored(anchor=(350, 210), score=40)
    twenty = wait(manager, start_20x(values, five, confidence_threshold=99))
    assert twenty["status"] == "completed", twenty["message"]
    return five, twenty


def start_50x(values, parent, **extra):
    manager, _, _, reference = values
    manager.start(
        "page",
        {
            "objective": "50x",
            "parent_run_id": parent["id"],
            "reference_id": reference["id"],
            "reference_revision": reference["revision"],
            "step_px": 240,
            **extra,
        },
    )
    return manager.active


def test_50x_uses_20x_capture_footprint_own_image_and_affine_center_after_full_sweep(fifty):
    manager, owner, adapter, _ = fifty
    five, twenty = completed_20x(fifty)
    saved_twenty = manager.records.load(twenty["id"])
    twenty_centered_pose = dict(adapter.position)
    values = add_50x_image(fifty)  # The 50x image can be added after the 20x scan.
    reference = values[3]
    adapter.lens = 3
    calls = []

    def match(*args, **kwargs):
        calls.append(args[2])
        assert args[2] == reference["lenses"]["50x"]
        score = 25 if len(calls) == manager.current["grid"]["total"] else 8
        return scored(anchor=(390, 180), score=score)

    manager.matcher = match
    child = wait(manager, start_50x(values, twenty, confidence_threshold=99))
    assert child["status"] == "completed", child["message"]
    assert child["objective"] == "50x" and child["parent_run_id"] == twenty["id"]
    assert len(calls) == len(child["tiles"]) == child["grid"]["total"]
    assert child["grid"]["remaining"] == 0
    assert np.allclose(child["grid"]["mapping"], MATRIX_50X)
    assert child["xy_profile"]["id"] == owner.stores["xy"].selected("50x")["id"]
    assert child["grid"]["polygon"] == twenty["winning_view"]["footprint_rotations"]
    assert child["grid"]["polygon"] != five["winning_view"]["footprint_rotations"]
    assert child["grid"]["polygon"] != footprint(twenty["grid"], twenty_centered_pose)
    origin = np.array(
        [twenty["winning_view"]["capture_position_rotations"][axis] for axis in ("x", "y")]
    )
    for point in child["grid"]["points"]:
        raw = CENTER - MATRIX_20X @ (np.array([point["x"], point["y"]]) - origin)
        assert -1 <= raw[0] <= 641 and -1 <= raw[1] <= 481
    best = child["winning_view"]
    assert best["index"] == child["grid"]["total"] - 1
    assert best["confidence_score"] == 25 and not best["accepted"]
    assert best["match"]["anchor"] != reference["lenses"]["50x"]["anchor"]
    assert adapter.moves[-1] == native_xy(expected_center(best, MATRIX_50X))
    assert child["result"]["status"] == "target_centered"
    assert child["selection"]["completion_basis"] == "stage_handler"
    assert child["reference"]["revision"] != twenty["reference"]["revision"]
    assert child["latest_observation"]["objective"] == "50x"
    assert manager.records.load(twenty["id"]) == saved_twenty
    assert not adapter.commands

    # Independent tabs and their parent links survive a Console restart.
    restarted = ScanManager(owner, manager.records.root, manager.references)
    try:
        state = restarted.state("page")
        assert {key: run["id"] for key, run in state["runs_by_objective"].items()} == {
            "5x": five["id"],
            "20x": twenty["id"],
            "50x": child["id"],
        }
        refinements = state["refinements_by_objective"]
        assert refinements["20x"]["parent_run_id"] == five["id"]
        assert refinements["50x"]["parent_run_id"] == twenty["id"]
        assert state["refinement"] == refinements["20x"]
    finally:
        restarted.close()
    cleared = manager.clear("page", child["id"])
    assert cleared["runs_by_objective"]["50x"] is None
    assert cleared["runs_by_objective"]["20x"]["id"] == twenty["id"]
    assert cleared["runs_by_objective"]["5x"]["id"] == five["id"]


def test_50x_requires_a_complete_scored_20x_parent_without_sending_motion(fifty):
    values = add_50x_image(fifty)
    manager, _, adapter, _ = values
    five = completed_5x(values)
    before = len(adapter.moves)
    with pytest.raises(ValueError):
        start_50x(values, five)
    assert len(adapter.moves) == before

    adapter.lens = 2

    def pause_match(*args, **kwargs):
        manager.pause("page", manager.current["id"])
        return no_match()

    manager.matcher = pause_match
    twenty = wait(manager, start_20x(values, five))
    assert twenty["status"] == "paused"
    before = len(adapter.moves)
    with pytest.raises(ValueError):
        start_50x(values, twenty)
    assert len(adapter.moves) == before

    manager.matcher = no_match
    manager.resume("page", twenty["id"])
    twenty = wait(manager, manager.active)
    assert twenty["status"] == "completed" and not twenty["winning_view"]
    before = len(adapter.moves)
    with pytest.raises(ValueError):
        start_50x(values, twenty)
    assert len(adapter.moves) == before and not adapter.commands
    assert not manager.state("page")["refinements_by_objective"]["50x"]["ready"]


def test_50x_rejects_missing_image_wrong_parent_profile_and_missing_calibration(fifty):
    manager, owner, adapter, _ = fifty
    five, twenty = completed_20x(fifty)
    before = len(adapter.moves)
    with pytest.raises(ValueError):
        start_50x(fifty, twenty)
    values = add_50x_image(fifty)
    with pytest.raises(ValueError):
        start_50x(values, five)
    other = manager.references.create("Different target")
    image = manager.references.image_path(values[3]["lenses"]["50x"]["image_id"]).read_bytes()
    other = manager.references.update(
        other["id"],
        other["revision"],
        objective="50x",
        image=image,
    )
    with pytest.raises(ValueError):
        start_50x((*values[:3], other), twenty)
    owner.stores["xy"].select(None, "50x")
    with pytest.raises(ValueError):
        start_50x(values, twenty)
    assert len(adapter.moves) == before and not adapter.commands


def test_50x_pause_and_resume_uses_pinned_window_after_parent_is_cleared(fifty):
    manager, _, adapter, _ = fifty
    five, twenty = completed_20x(fifty)
    values = add_50x_image(fifty)
    adapter.lens = 3

    def pause_match(*args, **kwargs):
        manager.pause("page", manager.current["id"])
        return scored(anchor=(360, 200), score=30)

    manager.matcher = pause_match
    child = wait(manager, start_50x(values, twenty))
    assert child["status"] == "paused"
    pinned = manager.records.load(child["id"])
    state = manager.clear("page", twenty["id"])
    assert state["runs_by_objective"]["20x"] is None
    assert state["runs_by_objective"]["5x"]["id"] == five["id"]
    assert state["runs_by_objective"]["50x"]["id"] == child["id"]
    assert not state["refinements_by_objective"]["50x"]["ready"]
    assert state["refinements_by_objective"]["20x"]["ready"]
    assert manager.records.load(child["id"]) == pinned
    with pytest.raises(ValueError):
        start_50x(values, twenty)
    manager.matcher = lambda *args, **kwargs: scored(anchor=(360, 200), score=30)
    manager.resume("page", child["id"])
    resumed = wait(manager, manager.active)
    assert resumed["status"] == "completed", resumed["message"]
    assert resumed["grid"]["points"] == child["grid"]["points"]
    assert resumed["grid"]["polygon"] == twenty["winning_view"]["footprint_rotations"]
    assert resumed["tiles"][0] == child["tiles"][0]
    assert not adapter.commands


def test_replacing_50x_preserves_current_5x_and_20x_results(fifty):
    manager, _, _, _ = fifty
    five, twenty = completed_20x(fifty)
    old_reports = {run["id"]: manager.records.load(run["id"]) for run in (five, twenty)}
    image = manager.records.directory(twenty["id"]) / "reference.png"
    unrelated = {
        **copy.deepcopy(twenty),
        "id": uuid4().hex,
        "objective": "50x",
        "parent_run_id": None,
    }
    manager.records.create(unrelated, image)
    child = {
        **copy.deepcopy(twenty),
        "id": uuid4().hex,
        "objective": "50x",
        "parent_run_id": twenty["id"],
        "status": "paused",
    }
    manager.records.create(child, image)
    for identifier, report in old_reports.items():
        assert manager.records.load(identifier) == report
    assert manager.records.load(child["id"])["parent_run_id"] == twenty["id"]
    assert manager.records.panel_selection()["objectives"] == {
        "5x": five["id"],
        "20x": twenty["id"],
        "50x": child["id"],
    }
    assert not manager.records.directory(unrelated["id"]).exists()
    with pytest.raises(ValueError):
        manager.records.load(unrelated["id"])
