"""The default survey explores before selecting a fixed best target."""

import copy

import numpy as np
import pytest
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import candidate, no_match, visible, wait
from test_sample_search_scan import scan as scan
from test_sample_search_scan_recovery import self_match


def start_survey(scan, **extra):
    manager, _, _, reference = scan
    manager.start(
        "page",
        {
            "reference_id": reference["id"],
            "reference_revision": reference["revision"],
            "max_tiles": 150,
            "step_px": 60,
            "initial_autofocus": False,
            **extra,
        },
    )
    return manager.active


def scored(anchor=(320, 240), score=75, *, ambiguous=False):
    result = candidate(anchor)
    result.update(confidence_threshold=60, confidence_version="test-confidence-v1")
    result["candidates"][0].update(confidence_score=score, accepted=score >= 60)
    if ambiguous:
        other = copy.deepcopy(result["candidates"][0])
        other.update(anchor=[float(anchor[0]) + 50, float(anchor[1])], confidence_score=score - 1)
        result["candidates"].append(other)
        result["status"] = "ambiguous"
    return result


def small_window(scan):
    """A compact synthetic opening produces real four-sided frontier evidence."""
    manager, _, adapter, _ = scan
    adapter.position.update(x=10, y=10)
    origin = dict(adapter.position)

    def displacement(observation):
        return -MATRIX @ [observation["position_rotations"][a] - origin[a] for a in ("x", "y")]

    def visibility(path, observation, *, seed=False):
        value = visible(path, observation, seed=seed)
        delta = displacement(observation)
        if max(abs(delta)) > 20:
            axis = int(np.argmax(abs(delta)))
            normal = [0, 0]
            normal[axis] = 1 if delta[axis] > 0 else -1
            value["edge"] = {
                "detected": True,
                "normal_px": normal,
                "dark_fraction": 0.65,
                "source": "border_connected_dark_region",
                "evidence": "inferred_exterior",
                "prunable": False,
            }
        return value

    manager.visibility = visibility
    return origin, displacement


@pytest.mark.parametrize(
    ("initial_ambiguous", "return_outcome"),
    [(False, "arrived"), (True, "arrived"), (False, "pause"), (False, "missed")],
)
def test_default_survey_explores_all_sides_then_moves_to_later_best(
    scan, monkeypatch, initial_ambiguous, return_outcome
):
    manager, _, adapter, _ = scan
    origin, _ = small_window(scan)
    # Exercise the real planner and captured route graph without serializing the
    # growing checkpoint at each in-memory update. Storage has separate tests.
    save_checkpoint = manager.records.save
    monkeypatch.setattr(manager.records, "save", lambda record: None)
    captures = []
    before_return = []
    final_targets, pauses = [], []
    move = adapter.move

    def moved(*args, **kwargs):
        if manager.current.get("selection") and not before_return:
            before_return.append(copy.deepcopy(manager.current))
        before = copy.deepcopy(adapter.position)
        result = move(*args, **kwargs)
        selection = manager.current.get("selection") or {}
        if selection.get("status") == "positioning":
            final_targets.append(copy.deepcopy(args[1]))
            if return_outcome == "missed":
                adapter.position = before
            elif return_outcome == "pause" and not pauses:
                pauses.append(copy.deepcopy(selection))
                manager.pause("page", manager.current["id"])
        return result

    def match(reference, image, lens, *args, **kwargs):
        if reference.name != "reference.png":
            return self_match(manager, adapter, lens)
        delta = -MATRIX @ [adapter.position[a] - origin[a] for a in ("x", "y")]
        selection = manager.current.get("selection")
        if selection:
            target = selection["target_rotations"]
            anchor = np.array([320, 240]) + MATRIX @ [
                adapter.position[a] - target[a] for a in ("x", "y")
            ]
            return scored(anchor, 99)
        captures.append((copy.deepcopy(adapter.position), float(np.linalg.norm(delta))))
        if max(abs(delta)) > 20:
            return no_match()
        return scored(
            anchor=(325, 245),
            score=70 + min(len(captures) / 10, 20),
            ambiguous=initial_ambiguous and len(captures) == 1,
        )

    manager.matcher, adapter.move = match, moved
    job = start_survey(scan, max_tiles=150)
    job["thread"].join(30)
    run = wait(manager, job)
    if return_outcome == "pause":
        assert run["status"] == "paused", run["message"]
        assert run["selection"]["target_rotations"] == pauses[0]["target_rotations"]
        assert run["selection"]["candidate_id"] == pauses[0]["candidate_id"]
        save_checkpoint(manager.current)
        manager.resume("page", run["id"])
        run = wait(manager, manager.active)
    assert run["workflow"] == "survey_then_best_v1"
    assert run["status"] == "completed", (run["message"], run.get("coverage"))
    assert run["coverage"]["survey_complete"]
    assert run["coverage"]["four_sides_observed"]
    assert not run["coverage"]["coverage_complete"]
    assert run["coverage"]["ready"] == 0
    assert len(captures) > 4
    assert run["selection"]["candidate"]["confidence_score"] > 70.1
    eligible = [row for row in run["candidates"] if row["eligible"] and row["accepted"]]
    assert run["selection"]["candidate"]["confidence_score"] == max(
        row["confidence_score"] for row in eligible
    )
    assert before_return and before_return[0]["coverage"]["survey_complete"]
    assert before_return[0]["selection"]["candidate_id"] == run["selection"]["candidate_id"]
    assert run["selection"]["candidate"]["confidence_score"] < 99
    assert run["selection"]["verification"]["confidence_score"] == 99
    if return_outcome == "missed":
        assert len(final_targets) == 1, "A missed final target must not be sent repeatedly."
        assert run["result"]["status"] == "survey_best_unconfirmed"
        assert run["selection"]["arrival_within_tolerance"] is False
        assert run["selection"]["actual_rotations"] != run["selection"]["target_rotations"]
        assert any(row["code"] == "stage_target_mismatch" for row in run["log"])
    else:
        assert run["result"]["status"] == "survey_best_positioned"
    assert len(run["top_candidates"]) == min(5, len(run["candidates"]))
    assert not adapter.commands and not adapter.stops
    assert adapter.position["insert"] == origin["insert"]


@pytest.mark.parametrize("ambiguous", [False, True])
def test_budget_does_not_center_or_pause_for_an_early_accepted_match(scan, ambiguous):
    manager, _, adapter, _ = scan
    manager.matcher = lambda *args, **kwargs: scored(ambiguous=ambiguous)
    run = wait(manager, start_survey(scan, max_tiles=4))
    assert run["workflow"] == "survey_then_best_v1"
    assert run["status"] == "incomplete", run["message"]
    assert run["reason"] == "view_budget"
    assert not run.get("selection") and not run.get("continuation")
    assert run["candidates"] and not run["coverage"]["survey_complete"]
    assert run["observations"]
    assert not adapter.stops


def test_unscored_capture_is_saved_without_inventing_zero_confidence(scan):
    manager, _, _, _ = scan
    run = wait(manager, start_survey(scan, max_tiles=3))
    assert run["observations"]
    assert all(row["confidence_score"] is None for row in run["observations"])
    assert all(row["position_rotations"] for row in run["observations"])
    assert not run["candidates"] and not run.get("selection")


@pytest.mark.parametrize("identity", ["instance", "camera_session"])
def test_default_survey_still_stops_on_identity_change_after_a_good_match(scan, identity):
    manager, _, adapter, _ = scan

    def match(*args, **kwargs):
        setattr(adapter, identity, "restarted")
        return scored()

    manager.matcher = match
    run = wait(manager, start_survey(scan))
    assert run["status"] == "failed" and "changed" in run["message"]
    assert not adapter.moves
    assert adapter.stops == ["stage", "microscope"]


def test_default_survey_stop_after_match_does_not_send_a_move(scan):
    manager, _, adapter, _ = scan

    def match(*args, **kwargs):
        manager.cancel("page")
        return scored()

    manager.matcher = match
    run = wait(manager, start_survey(scan))
    assert run["status"] == "cancelled", run["message"]
    assert not adapter.moves and not run.get("selection")
    assert set(adapter.stops) == {"stage", "microscope"}
