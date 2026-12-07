"""A blurred border remains route evidence, not usable matching evidence."""

import copy

import cv2
import numpy as np
import pytest
from test_sample_search_confidence_integration import scored
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start, wait
from test_sample_search_scan_recovery import self_match

from orchestrator.sample_search.scan_visibility import analyze_visibility


def blurred_bottom():
    """A soft brown/pink-like rim against a bright upper view, without texture."""
    yy, xx = np.indices((480, 640))
    boundary = 155 + 10 * np.sin(xx / 85)
    image = np.where(yy >= boundary, 105, 250).astype(np.uint8)
    return cv2.GaussianBlur(image, (0, 0), 18)


def transit_scene(scan, bad_image, *, unusable_return=False):
    manager, _, adapter, _ = scan
    capture = adapter.capture
    interior = np.random.default_rng(426).integers(100, 220, (480, 640), dtype=np.uint8)
    events, captures, trigger = [], [], []
    frame_kinds, analyses = {}, {}
    move = adapter.move

    def moved(*args, **kwargs):
        before = copy.deepcopy(adapter.position)
        result = move(*args, **kwargs)
        events.append(("move", before, copy.deepcopy(adapter.position)))
        return result

    def captured(*args, **kwargs):
        observation = capture(*args, **kwargs)
        run = manager.current
        image = interior
        kind = "interior"
        if (
            not trigger
            and len(adapter.moves) >= 3
            and run.get("planned_step", {}).get("reaches_target") is False
        ):
            trigger.append(
                {
                    "moves": len(adapter.moves),
                    "observation": copy.deepcopy(observation),
                    "previous": copy.deepcopy(events[-1][1]),
                    "planned_step": copy.deepcopy(run["planned_step"]),
                }
            )
            image = bad_image
            kind = "edge"
        elif unusable_return and trigger and run.get("edge_return"):
            image = np.full((480, 640), 250, dtype=np.uint8)
            kind = "blank_return"
        assert cv2.imwrite(str(adapter.root / (observation["id"] + ".png")), image)
        frame_kinds[observation["id"]] = kind
        events.append(("capture", observation["id"]))
        captures.append(copy.deepcopy(observation))
        return observation

    def match(reference, image, lens, *args, **kwargs):
        if reference.name != "reference.png":
            return self_match(manager, adapter, lens)
        return scored([320, 240], 82)

    def visibility(path, observation, *, seed=False):
        # Every instance of each synthetic scene has identical pixels. Reuse its
        # real detector result so this integration test spends time on routing,
        # not repeated connected-component analysis of the same noise field.
        key = (frame_kinds[observation["id"]], seed)
        if key not in analyses:
            analyses[key] = analyze_visibility(path, observation, seed=seed)
        return copy.deepcopy(analyses[key])

    adapter.move, adapter.capture = moved, captured
    manager.visibility, manager.matcher = visibility, match
    return trigger, events, captures


@pytest.mark.parametrize("autofocus", [False, True])
def test_blurred_bottom_during_transit_returns_then_explores_other_sides(scan, autofocus):
    manager, _, adapter, _ = scan
    trigger, events, _ = transit_scene(scan, blurred_bottom())
    job = start(scan, max_tiles=12, step_px=60, initial_autofocus=autofocus)
    if job:
        # This case runs the real image detector; completion is not a speed benchmark.
        job["thread"].join(10)
    run = wait(manager, job)

    assert trigger and trigger[0]["planned_step"]["reaches_target"] is False
    assert run["workflow"] == "survey_then_best_v1"
    assert run["status"] == "incomplete", run["message"]
    assert run["reason"] == "view_budget"
    event = next(row for row in run["edge_events"] if not row.get("seed"))
    edge_pose = trigger[0]["observation"]["position_rotations"]
    assert event["observation_id"] == trigger[0]["observation"]["id"]
    assert event["edge"]["normal_px"][1] > 0.95
    assert event["edge"]["dark_fraction"] > 0.6
    edge_view = next(
        row for row in run["motion_views"] if row["observation_id"] == event["observation_id"]
    )
    assert not edge_view["usable"]
    assert edge_view["visibility"]["edge_decision"]["action"] == "turnback"

    returned = next(row for row in run["log"] if row["code"] == "edge_returned")
    return_id = returned["details"]["observation_id"]
    rows = run["motion_views"]
    edge_index = next(
        i for i, row in enumerate(rows) if row["observation_id"] == event["observation_id"]
    )
    return_index = next(i for i, row in enumerate(rows) if row["observation_id"] == return_id)
    assert return_index > edge_index
    assert all(row["purpose"] == "edge_return" for row in rows[edge_index + 1 : return_index + 1])
    assert rows[return_index]["position_rotations"] == pytest.approx(
        trigger[0]["previous"], abs=1 / 4096
    )
    assert any(row["purpose"] == "scan" for row in rows[return_index + 1 :])
    # New exploration is spatial work, not repeated capture at the returned pose.
    assert any(
        np.linalg.norm(MATRIX @ [row["position_rotations"][a] - edge_pose[a] for a in ("x", "y")])
        > 60
        for row in rows[return_index + 1 :]
    )
    move_indices = [i for i, event in enumerate(events) if event[0] == "move"]
    assert all(
        any(event[0] == "capture" for event in events[a:b])
        for a, b in zip(move_indices, move_indices[1:])
    )
    assert len(adapter.commands) == int(autofocus)
    assert all(action == "autofocus" for action, _ in adapter.commands)
    assert all(row["focus"]["status"] == "height_retained" for row in rows)
    assert run["top_candidates"] and not run.get("selection")
    assert not run["coverage"]["survey_complete"] and not run["coverage"]["coverage_complete"]
    assert adapter.position["insert"] == 3 and not adapter.stops
    saved = manager.records.load(run["id"])
    assert saved["edge_events"] == run["edge_events"]


@pytest.mark.parametrize("kind", ["blank", "gradient"])
def test_unusable_transit_without_credible_border_still_pauses(scan, kind):
    manager, _, adapter, _ = scan
    image = np.full((480, 640), 250, dtype=np.uint8)
    if kind == "gradient":
        image[:] = np.linspace(245, 80, 480).astype(np.uint8)[:, None]
    trigger, _, _ = transit_scene(scan, image)
    run = wait(manager, start(scan, max_tiles=20, step_px=60, initial_autofocus=False))
    assert trigger
    assert run["status"] == "paused" and run["reason"] == "transit_image_unusable", run["message"]
    assert len(adapter.moves) == trigger[0]["moves"]
    assert not run.get("edge_events") and not run.get("selection")
    assert not adapter.commands


def test_blurred_border_does_not_authorize_continuation_without_usable_return_image(scan):
    manager, _, adapter, _ = scan
    trigger, _, _ = transit_scene(scan, blurred_bottom(), unusable_return=True)
    run = wait(manager, start(scan, max_tiles=20, step_px=60, initial_autofocus=False))
    assert trigger and run["edge_events"]
    assert run["status"] == "paused", run["message"]
    assert not any(row["code"] == "edge_returned" for row in run["log"])
    assert all(
        row["purpose"] == "edge_return" for row in run["motion_views"][trigger[0]["moves"] :]
    )
    assert not run.get("selection") and not adapter.commands
