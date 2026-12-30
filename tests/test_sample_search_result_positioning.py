"""Explicit saved-target moves preserve search evidence and objective offset direction."""

import copy
import threading
import time

import numpy as np
import pytest
from test_sample_search_refinement_50x import MATRIX_50X, add_50x_image, start_50x
from test_sample_search_refinement_50x import fifty as fifty
from test_sample_search_refinement_integration import (
    MATRIX_5X,
    MATRIX_20X,
    completed_5x,
    expected_center,
    start_20x,
    wait,
)
from test_sample_search_refinement_integration import refinement as refinement
from test_sample_search_scan import scan as scan
from test_sample_search_scan import scored, start

from orchestrator.sample_search.calibration_profiles import (
    edit_offset_value,
    new_calibration,
    set_offset_position,
    validate_calibration,
)
from orchestrator.sample_search.offset_positions import current_bindings


@pytest.fixture(autouse=True)
def positioning_clock(scan):
    adapter = scan[2]
    adapter.sleep = adapter.clock.sleep


def offset_profile(values, version=5):
    _, owner, adapter, _ = values
    bindings = current_bindings(adapter.stage(), adapter.microscope(), adapter.position)
    profile = new_calibration("offset", bindings=bindings)
    for objective, x, y in (("5x", 1, 2), ("20x", 1.1, 1.8), ("50x", 0.7, 2.4)):
        profile = set_offset_position(
            profile,
            objective,
            {
                "recorded_at": "2026-12-09T12:00:00+00:00",
                "position_rotations": {"x": x, "y": y, "insert": adapter.position["insert"]},
                "bindings": bindings,
                "source": "operator_record",
            },
        )
    profile["schema_version"] = version
    profile = validate_calibration(profile)
    saved = owner.stores["offset"].save(profile)
    owner.stores["offset"].select(saved["id"])
    return saved


def finished_positioning(manager):
    deadline = time.monotonic() + 10
    while manager.busy and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not manager.busy, manager.state("page")
    return manager.state("page")["positioning"]


def move_candidate(values, run, view):
    manager = values[0]
    manager.center_candidate("page", {"id": run["id"], "observation_id": view["observation_id"]})
    return finished_positioning(manager)


def move_from_5x(values, run, lens, profile):
    manager = values[0]
    manager.center_5x(
        "page",
        {
            "id": run["id"],
            "objective": lens,
            "offset_profile_id": profile["id"],
            "offset_profile_revision": profile["revision"],
        },
    )
    return finished_positioning(manager)


def move_from_parent(values, run, lens, profile):
    manager = values[0]
    manager.center_parent(
        "page",
        {
            "id": run["id"],
            "objective": lens,
            "offset_profile_id": profile["id"],
            "offset_profile_revision": profile["revision"],
        },
    )
    return finished_positioning(manager)


def completed_twenty(values, *, full_window=False):
    manager, _, adapter, _ = values
    five = completed_5x(values)
    adapter.lens = 2
    manager.matcher = lambda *args, **kwargs: scored(anchor=(350, 210), score=30)
    twenty = wait(
        manager,
        start_20x(
            values, five, search_method="full_window" if full_window else "match_current_view"
        ),
    )
    assert twenty["status"] == "completed", twenty["message"]
    return five, twenty


def assert_xy(actual, expected):
    assert set(actual) == {"x", "y"}
    assert [actual[axis] for axis in ("x", "y")] == pytest.approx(expected, abs=0.5 / 4096)


def test_each_saved_candidate_centers_its_mark_and_preserves_ranking(refinement):
    manager, _, adapter, _ = refinement
    run = completed_5x(refinement)
    candidate = run["top_candidates"][1]
    assert candidate["confidence_score"] < run["settings"]["confidence_threshold"]
    snapshot = manager.records.load(run["id"])
    adapter.moves.clear()
    initial_captures = adapter.serial
    result = move_candidate(refinement, run, candidate)
    assert result["status"] == "completed", result
    assert len(adapter.moves) == 1
    assert_xy(adapter.moves[0], expected_center(candidate, MATRIX_5X))
    assert not adapter.commands and adapter.serial == initial_captures
    stored = manager.records.load(run["id"])
    for key in ("tiles", "top_candidates", "winning_view", "selection", "grid", "result"):
        assert stored[key] == snapshot[key]
    assert stored["target_choice"]["observation_id"] == candidate["observation_id"]
    assert stored["target_choice"]["status"] == "positioned"


@pytest.mark.parametrize("lens, delta", [("20x", [0.1, -0.2]), ("50x", [-0.3, 0.4])])
@pytest.mark.parametrize("version", [4, 5])
def test_offset_move_adds_recorded_lens_minus_5x_and_never_accumulates(
    refinement, lens, delta, version
):
    manager, _, adapter, _ = refinement
    run = completed_5x(refinement)
    profile = offset_profile(refinement, version)
    adapter.lens = {"20x": 2, "50x": 3}[lens]
    adapter.moves.clear()
    adapter.position.update(x=8, y=9)
    expected = expected_center(run["winning_view"], MATRIX_5X) + np.array(delta)
    captures = adapter.serial
    for _ in range(2):
        result = move_from_5x(refinement, run, lens, profile)
        assert result["status"] == "completed", result
        assert_xy(adapter.moves[-1], expected)
    assert len(adapter.moves) == 2
    assert not adapter.commands and adapter.serial == captures
    assert manager.records.load(run["id"])["winning_view"] == run["winning_view"]


def test_manual_choice_is_used_by_offset_move_and_new_20x_window(refinement):
    manager, _, adapter, _ = refinement
    run = completed_5x(refinement)
    candidate = run["top_candidates"][1]
    result = move_candidate(refinement, run, candidate)
    assert result["status"] == "completed", result
    selected = manager.records.load(run["id"])["target_choice"]
    profile = offset_profile(refinement)
    adapter.lens = 2
    adapter.moves.clear()
    result = move_from_5x(refinement, run, "20x", profile)
    assert result["status"] == "completed", result
    assert_xy(adapter.moves[-1], expected_center(candidate, MATRIX_5X) + [0.1, -0.2])
    manager.matcher = lambda *args, **kwargs: scored(anchor=(320, 240), score=30)
    child = wait(manager, start_20x(refinement, run, search_method="match_current_view"))
    assert child["status"] == "completed", child["message"]
    assert child["grid"]["polygon"] == selected["view"]["footprint_rotations"]
    assert child["grid"]["polygon"] != run["winning_view"]["footprint_rotations"]


def test_20x_candidate_centers_with_20x_mapping_and_changes_only_selected_target(fifty):
    manager, _, adapter, _ = fifty
    _, twenty = completed_twenty(fifty, full_window=True)
    candidate = twenty["top_candidates"][1]
    saved = manager.records.load(twenty["id"])
    adapter.moves.clear()
    captures = adapter.serial
    result = move_candidate(fifty, twenty, candidate)
    assert result["status"] == "completed", result
    assert result["objective"] == result["source_objective"] == "20x"
    assert result["offset_profile"] is None
    assert len(adapter.moves) == 1
    assert_xy(adapter.moves[0], expected_center(candidate, MATRIX_20X))
    assert not adapter.commands and adapter.serial == captures
    updated = manager.records.load(twenty["id"])
    for key in ("tiles", "top_candidates", "winning_view", "selection", "grid", "result"):
        assert updated[key] == saved[key]
    selected = updated["target_choice"]
    assert selected["observation_id"] == candidate["observation_id"]
    assert selected["view"]["footprint_rotations"] == candidate["footprint"]
    assert selected["actual_rotations"]["x"] == adapter.position["x"]
    values = add_50x_image(fifty)
    adapter.lens = 3
    fifty_run = wait(manager, start_50x(values, updated, search_method="match_current_view"))
    assert fifty_run["status"] == "completed", fifty_run["message"]
    assert fifty_run["grid"]["polygon"] == candidate["footprint"]
    assert (
        manager.records.load(fifty_run["id"])["pinned"]["parent"]["winning_view"]["observation_id"]
        == candidate["observation_id"]
    )


@pytest.mark.parametrize(
    "lens, source_lens, delta",
    [
        ("20x", "5x", [0.1, -0.2]),
        ("50x", "20x", [-0.4, 0.6]),
    ],
)
@pytest.mark.parametrize("version", [4, 5])
def test_parent_return_uses_offset_difference_and_never_accumulates(
    fifty, lens, source_lens, delta, version
):
    manager, _, adapter, _ = fifty
    five, twenty = completed_twenty(fifty)
    parent = five if source_lens == "5x" else twenty
    profile = offset_profile(fifty, version)
    adapter.lens = {"20x": 2, "50x": 3}[lens]
    adapter.moves.clear()
    adapter.position.update(x=8, y=9)
    matrix = MATRIX_5X if source_lens == "5x" else MATRIX_20X
    base = expected_center(parent["winning_view"], matrix)
    captures = adapter.serial
    readiness = manager.state("page")["centering_by_objective"][lens]
    assert readiness["ready"] and readiness["source_objective"] == source_lens
    assert readiness["source_run_id"] == parent["id"]
    assert_xy(readiness["target_rotations"], base + delta)
    for _ in range(2):
        result = move_from_parent(fifty, parent, lens, profile)
        assert result["status"] == "completed", result
        assert result["action"] == "center_parent"
        assert result["source_objective"] == source_lens and result["objective"] == lens
        assert_xy(result["base_target_rotations"], base)
        assert_xy(result["offset_delta_rotations"], delta)
        assert_xy(adapter.moves[-1], base + delta)
    assert len(adapter.moves) == 2 and adapter.serial == captures and not adapter.commands


def test_50x_parent_return_uses_manually_selected_20x_target(fifty):
    manager, _, adapter, _ = fifty
    _, twenty = completed_twenty(fifty, full_window=True)
    candidate = twenty["top_candidates"][1]
    assert move_candidate(fifty, twenty, candidate)["status"] == "completed"
    profile = offset_profile(fifty)
    adapter.lens = 3
    adapter.moves.clear()
    result = move_from_parent(fifty, twenty, "50x", profile)
    assert result["status"] == "completed", result
    assert result["observation_id"] == candidate["observation_id"]
    assert_xy(adapter.moves[-1], expected_center(candidate, MATRIX_20X) + [-0.4, 0.6])
    assert manager.records.load(twenty["id"])["winning_view"] == twenty["winning_view"]


def test_edited_sequential_50x_offset_is_applied_once_to_20x_and_summed_from_5x(fifty):
    manager, owner, adapter, _ = fifty
    five, twenty = completed_twenty(fifty)
    profile = offset_profile(fifty)
    profile = owner.stores["offset"].save(edit_offset_value(profile, "50x", [0.2, -0.1]))
    owner.stores["offset"].select(profile["id"])
    assert profile["lenses"]["50x"]["fit"]["reference_objective"] == "20x"
    adapter.lens = 3
    adapter.moves.clear()
    result = move_from_parent(fifty, twenty, "50x", profile)
    assert result["status"] == "completed", result
    assert_xy(result["offset_delta_rotations"], [0.2, -0.1])
    assert_xy(adapter.moves[-1], expected_center(twenty["winning_view"], MATRIX_20X) + [0.2, -0.1])
    result = move_from_5x(fifty, five, "50x", profile)
    assert result["status"] == "completed", result
    assert_xy(result["offset_delta_rotations"], [0.3, -0.3])
    assert_xy(adapter.moves[-1], expected_center(five["winning_view"], MATRIX_5X) + [0.3, -0.3])


def test_completed_20x_current_view_can_center_again_then_return_at_50x(fifty):
    manager, _, adapter, _ = fifty
    _, twenty = completed_twenty(fifty)
    assert twenty["search_method"] == "match_current_view"
    assert twenty["result"]["status"] == "current_view_aligned"
    candidate = twenty["top_candidates"][0]
    expected = expected_center(candidate, MATRIX_20X)
    captures = adapter.serial
    adapter.moves.clear()
    for _ in range(2):
        result = move_candidate(fifty, twenty, candidate)
        assert result["status"] == "completed", result
        assert_xy(adapter.moves[-1], expected)
    profile = offset_profile(fifty)
    adapter.lens = 3
    result = move_from_parent(fifty, twenty, "50x", profile)
    assert result["status"] == "completed", result
    assert_xy(adapter.moves[-1], expected + [-0.4, 0.6])
    assert len(adapter.moves) == 3 and adapter.serial == captures and not adapter.commands
    assert manager.records.load(twenty["id"])["winning_view"] == twenty["winning_view"]


def test_50x_parent_return_requires_current_20x_lineage_and_not_the_5x_run(fifty):
    manager, _, adapter, _ = fifty
    five, twenty = completed_twenty(fifty)
    profile = offset_profile(fifty)
    adapter.lens = 3
    count = len(adapter.moves)
    with pytest.raises(ValueError, match="current 20x"):
        move_from_parent(fifty, five, "50x", profile)
    assert len(adapter.moves) == count
    adapter.lens = 0
    assert move_candidate(fifty, five, five["top_candidates"][1])["status"] == "completed"
    saved = manager.records.load(twenty["id"])
    adapter.lens = 3
    count = len(adapter.moves)
    readiness = manager.state("page")["centering_by_objective"]["50x"]
    assert not readiness["ready"] and readiness["source_objective"] == "20x"
    with pytest.raises(ValueError, match="currently selected 5x target"):
        move_from_parent(fifty, twenty, "50x", profile)
    assert len(adapter.moves) == count
    assert manager.records.load(twenty["id"]) == saved


@pytest.mark.parametrize("method", ["full_window", "match_current_view"])
def test_50x_candidate_centers_its_mark_with_50x_mapping_without_changing_parents(fifty, method):
    manager, _, adapter, _ = fifty
    five, twenty = completed_twenty(fifty)
    values = add_50x_image(fifty)
    adapter.lens = 3
    run = wait(manager, start_50x(values, twenty, search_method=method))
    assert run["status"] == "completed", run["message"]
    candidate = run["top_candidates"][0]
    assert candidate["confidence_score"] < run["settings"]["confidence_threshold"]
    saved = manager.records.load(run["id"])
    parents = [manager.records.load(parent["id"]) for parent in (five, twenty)]
    adapter.moves.clear()
    captures = adapter.serial
    for _ in range(2):
        adapter.position.update(x=8, y=9)
        result = move_candidate(values, run, candidate)
        assert result["status"] == "completed", result
        assert result["objective"] == result["source_objective"] == "50x"
        assert result["offset_profile"] is None
        assert_xy(adapter.moves[-1], expected_center(candidate, MATRIX_50X))
    assert len(adapter.moves) == 2
    assert not adapter.commands and adapter.serial == captures
    updated = manager.records.load(run["id"])
    for key in ("tiles", "top_candidates", "winning_view", "selection", "grid", "result"):
        assert updated[key] == saved[key]
    assert updated["target_choice"]["observation_id"] == candidate["observation_id"]
    assert updated["target_choice"]["status"] == "positioned"
    assert [manager.records.load(parent["id"]) for parent in (five, twenty)] == parents


@pytest.mark.parametrize("field, value", [("x", 0), ("skip_faults", True), ("objective", "20x")])
def test_candidate_endpoint_never_accepts_client_supplied_targets(refinement, field, value):
    manager, _, adapter, _ = refinement
    run = completed_5x(refinement)
    before = len(adapter.moves)
    with pytest.raises(ValueError):
        manager.center_candidate(
            "page",
            {
                "id": run["id"],
                "observation_id": run["winning_view"]["observation_id"],
                field: value,
            },
        )
    assert len(adapter.moves) == before


def test_unlisted_candidate_identity_cannot_trigger_move(refinement):
    manager, _, adapter, _ = refinement
    run = completed_5x(refinement)
    before = len(adapter.moves)
    with pytest.raises(ValueError):
        manager.center_candidate("page", {"id": run["id"], "observation_id": "f" * 32})
    assert len(adapter.moves) == before


@pytest.mark.parametrize("source_lens", ["5x", "20x", "50x"])
@pytest.mark.parametrize("change", ["control", "reference", "stage_instance", "insert"])
def test_stale_absolute_result_or_lost_control_cannot_move(fifty, change, source_lens):
    manager, _, adapter, _ = fifty
    run = completed_5x(fifty) if source_lens == "5x" else completed_twenty(fifty)[1]
    if source_lens == "50x":
        values = add_50x_image(fifty)
        adapter.lens = 3
        run = wait(manager, start_50x(values, run, search_method="match_current_view"))
        assert run["status"] == "completed", run["message"]
    before = len(adapter.moves)
    if change == "control":
        adapter.control = False
    elif change == "reference":
        adapter.revision += 1
    elif change == "insert":
        adapter.position["insert"] += 0.5
    else:
        read = adapter.stage

        def restarted():
            return {**read(), "instance": "another-stage-instance"}

        adapter.stage = restarted
    with pytest.raises(ValueError):
        manager.center_candidate(
            "page", {"id": run["id"], "observation_id": run["winning_view"]["observation_id"]}
        )
    assert len(adapter.moves) == before


def test_unknown_move_outcome_is_not_repeated_and_does_not_change_target_choice(refinement):
    manager, _, adapter, _ = refinement
    run = completed_5x(refinement)
    assert move_candidate(refinement, run, run["top_candidates"][0])["status"] == "completed"
    selected = copy.deepcopy(manager.records.load(run["id"])["target_choice"])
    attempted = []

    def unknown(page, target, check):
        check()
        attempted.append(copy.deepcopy(target))
        raise ValueError("Stage command outcome is unknown.")

    adapter.move = unknown
    result = move_candidate(refinement, run, run["top_candidates"][1])
    assert result["status"] in {"failed", "cancelled"}
    assert len(attempted) == 1
    assert manager.records.load(run["id"])["target_choice"] == selected


def test_active_positioning_blocks_search_capture_and_clear(refinement):
    manager, owner, adapter, _ = refinement
    run = completed_5x(refinement)
    entered, release = threading.Event(), threading.Event()
    move = adapter.move

    def delayed(page, target, check):
        entered.set()
        assert release.wait(5)
        return move(page, target, check)

    adapter.move = delayed
    manager.center_candidate(
        "page", {"id": run["id"], "observation_id": run["winning_view"]["observation_id"]}
    )
    assert entered.wait(2)
    try:
        assert manager.busy
        with pytest.raises(ValueError):
            manager.clear("page", run["id"])
        with pytest.raises(ValueError):
            owner.start("page", "capture", {})
        with pytest.raises(ValueError):
            manager.center_candidate(
                "page",
                {"id": run["id"], "observation_id": run["top_candidates"][1]["observation_id"]},
            )
    finally:
        release.set()
    assert finished_positioning(manager)["status"] == "completed"


def test_stop_during_positioning_prevents_move_and_candidate_selection(refinement):
    manager, owner, adapter, _ = refinement
    run = completed_5x(refinement)
    before = len(adapter.moves)

    def stopped(page, target, check):
        owner.stop()
        check()
        raise AssertionError("Stop must cancel before the next operation.")

    adapter.move = stopped
    result = move_candidate(refinement, run, run["top_candidates"][1])
    assert result["status"] in {"cancelled", "failed"}
    assert len(adapter.moves) == before
    assert not manager.records.load(run["id"]).get("target_choice")


def test_click_uses_fresh_stop_context_after_human_lens_change(refinement):
    manager, _, adapter, _ = refinement
    run = completed_5x(refinement)
    profile = offset_profile(refinement)
    adapter.epoch += 2
    adapter.microscope_epoch += 3
    adapter.lens = 2
    result = move_from_5x(refinement, run, "20x", profile)
    assert result["status"] == "completed", result
    assert_xy(adapter.moves[-1], expected_center(run["winning_view"], MATRIX_5X) + [0.1, -0.2])


def test_partial_result_can_center_but_cannot_resume_old_scan_position(refinement):
    manager, _, adapter, _ = refinement
    manager.matcher = lambda *args, **kwargs: scored(anchor=(400, 180), score=20)
    run = wait(manager, start(refinement, step_px=240, pause_after=1))
    assert run["status"] == "paused"
    candidate = run["top_candidates"][0]
    result = move_candidate(refinement, run, candidate)
    assert result["status"] == "completed", result
    updated = manager.records.load(run["id"])
    assert updated["status"] == "cancelled"
    assert updated["grid"] == run["grid"]
    with pytest.raises(ValueError):
        manager.resume("page", run["id"])


def test_failed_manual_move_also_supersedes_partial_scan(refinement):
    manager, _, adapter, _ = refinement
    manager.matcher = lambda *args, **kwargs: scored(anchor=(400, 180), score=20)
    run = wait(manager, start(refinement, step_px=240, pause_after=1))

    def unknown(page, target, check):
        check()
        raise ValueError("Stage command outcome is unknown.")

    adapter.move = unknown
    result = move_candidate(refinement, run, run["top_candidates"][0])
    assert result["status"] == "failed"
    updated = manager.records.load(run["id"])
    assert updated["status"] == "cancelled"
    assert not updated.get("target_choice")
    with pytest.raises(ValueError):
        manager.resume("page", run["id"])


def test_stop_does_not_wait_for_positioning_intent_disk_write(refinement):
    manager, owner, adapter, _ = refinement
    run = completed_5x(refinement)
    entered, release, stopped = threading.Event(), threading.Event(), threading.Event()
    saved, rejected = manager.records.save, []

    def blocked_write(value):
        if (value.get("positioning") or {}).get("status") == "running":
            entered.set()
            assert release.wait(5)
        return saved(value)

    def start_move():
        try:
            manager.center_candidate(
                "page",
                {"id": run["id"], "observation_id": run["top_candidates"][0]["observation_id"]},
            )
        except ValueError as error:
            rejected.append(str(error))

    def stop():
        owner.stop()
        stopped.set()

    manager.records.save = blocked_write
    before = len(adapter.moves)
    starter = threading.Thread(target=start_move)
    starter.start()
    assert entered.wait(2)
    stopper = threading.Thread(target=stop)
    stopper.start()
    try:
        assert stopped.wait(1), "Slow checkpoint storage must not delay physical Stop."
    finally:
        release.set()
        starter.join(5)
        stopper.join(5)
    assert not starter.is_alive() and not stopper.is_alive()
    assert rejected
    assert len(adapter.moves) == before
    assert manager.state("page")["positioning"]["status"] == "cancelled"


def test_changing_5x_target_invalidates_old_20x_parent_for_new_50x(fifty):
    manager, _, adapter, _ = fifty
    parent = completed_5x(fifty)
    adapter.lens = 2
    manager.matcher = lambda *args, **kwargs: scored(anchor=(330, 210), score=30)
    child = wait(manager, start_20x(fifty, parent, search_method="match_current_view"))
    assert child["status"] == "completed", child["message"]
    saved_child = manager.records.load(child["id"])
    adapter.lens = 0
    assert move_candidate(fifty, parent, parent["top_candidates"][1])["status"] == "completed"
    values = add_50x_image(fifty)
    adapter.lens = 3
    count = len(adapter.moves)
    with pytest.raises(ValueError):
        start_50x(values, child, search_method="match_current_view")
    assert len(adapter.moves) == count
    assert manager.records.load(child["id"]) == saved_child


def test_offsets_recorded_with_an_older_turret_calibration_move_to_the_parent(refinement):
    manager, owner, _, _ = refinement
    run = completed_5x(refinement)
    profile = offset_profile(refinement)
    for bindings in (profile["bindings"], *(p["bindings"] for p in profile["positions"].values())):
        bindings.update(turret_profile_id="old", turret_profile_revision="old-digest")
    profile = owner.stores["offset"].save(profile, as_new=True)
    owner.stores["offset"].select(profile["id"])
    assert manager.state("page")["centering_by_objective"]["20x"]["ready"]
    result = move_from_5x(refinement, run, "20x", profile)
    assert result["status"] == "completed", result["message"]
    assert result["offset_delta_rotations"] == pytest.approx({"x": 0.1, "y": -0.2})


@pytest.mark.parametrize("change", ["missing", "revision", "incomplete", "turret"])
def test_missing_changed_or_incompatible_offsets_block_only_offset_button(refinement, change):
    manager, owner, adapter, _ = refinement
    run = completed_5x(refinement)
    profile = offset_profile(refinement)
    count = len(adapter.moves)
    if change == "missing":
        owner.stores["offset"].select(None)
    elif change == "revision":
        profile = {**profile, "revision": "not-the-selected-revision"}
    elif change == "incomplete":
        incomplete = set_offset_position(profile, "50x", None)
        profile = owner.stores["offset"].save(incomplete)
    else:
        read = adapter.microscope

        def changed():
            state = read()
            state["turret_profile"]["digest"] = "changed-turret-calibration"
            return state

        adapter.microscope = changed
    with pytest.raises(ValueError):
        move_from_5x(refinement, run, "20x", profile)
    assert len(adapter.moves) == count
