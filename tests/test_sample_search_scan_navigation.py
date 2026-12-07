"""Dark-edge turnback follows captured interior routes without refocusing."""

import numpy as np
import pytest
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import candidate, no_match, start, start_legacy, visible, wait
from test_sample_search_scan import scan as scan
from test_sample_search_scan_recovery import self_match
from test_sample_search_scan_steps import target_match

from orchestrator.sample_search.scan_navigation import ScanNavigation


def route_via_seed(monkeypatch):
    original = ScanNavigation.route_to

    def route(self, tile):
        if self.run["tiles"]:
            tile["supported_by"] = [self.run["tiles"][0]["observation_id"]]
        return original(self, tile)

    monkeypatch.setattr(ScanNavigation, "route_to", route)


def exterior(scan, *, usable=False):
    manager, _, adapter, _ = scan
    origin = dict(adapter.position)
    normal = []

    def visibility(path, observation, *, seed=False):
        value = visible(path, observation, seed=seed)
        delta = -MATRIX @ [observation["position_rotations"][a] - origin[a] for a in ("x", "y")]
        if not normal and np.linalg.norm(delta) > 5:
            normal.extend((delta / np.linalg.norm(delta)).tolist())
        if normal and delta @ normal > 20:
            value.update(
                usable=usable,
                edge={
                    "detected": True,
                    "normal_px": normal,
                    "dark_fraction": 0.65,
                    "source": "border_connected_dark_region",
                    "evidence": "inferred_exterior",
                    "prunable": False,
                },
            )
        return value

    manager.visibility = visibility
    return origin, normal


@pytest.mark.parametrize("usable", [True, False])
@pytest.mark.parametrize("autofocus", [True, False])
def test_edge_returns_by_native_reverse_corner_then_searches_elsewhere(scan, usable, autofocus):
    manager, _, adapter, _ = scan
    origin, normal = exterior(scan, usable=usable)
    events, travel = [], []
    move, capture = adapter.move, adapter.capture

    def moved(page, target, check):
        before = dict(adapter.position)
        events.append("move")
        move(page, target, check)
        travel.append(
            np.linalg.norm(MATRIX, axis=0) @ np.abs([target[a] - before[a] for a in ("x", "y")])
        )

    def captured(*args, **kwargs):
        value = capture(*args, **kwargs)
        events.append("capture")
        return value

    adapter.move, adapter.capture = moved, captured
    run = wait(manager, start(scan, max_tiles=12, step_px=60, initial_autofocus=autofocus))
    assert run["status"] == "incomplete", run["message"]
    assert 1 <= len(run["edge_events"]) <= 3
    assert any(item["code"] == "edge_returned" for item in run["log"])
    first = adapter.moves[0]
    assert adapter.moves[1] == pytest.approx({"x": origin["x"], "y": first["y"]}, abs=1 / 4096)
    assert adapter.moves[2] == pytest.approx({a: origin[a] for a in ("x", "y")}, abs=1 / 4096)
    assert max(travel) <= 60 + 1e-8
    assert len(adapter.commands) == int(autofocus)
    assert len(run["motion_views"]) == len(adapter.moves)
    travelled = [
        -MATRIX @ [row["position_rotations"][a] - origin[a] for a in ("x", "y")]
        for row in run["motion_views"]
    ]
    assert any(np.linalg.norm(delta) > 20 and delta @ normal < 8 for delta in travelled)
    assert not run["coverage"]["coverage_complete"]
    assert any(gap["reason"] == "detected_dark_edge" for gap in run["coverage"]["gaps"])
    positions = [i for i, event in enumerate(events) if event == "move"]
    assert all("capture" in events[a:b] for a, b in zip(positions, positions[1:]))
    saved = manager.records.load(run["id"])
    assert saved["edge_events"] == run["edge_events"]
    assert saved["edge_return"] is None or run["reason"] == "view_budget"
    assert not adapter.stops


def test_usable_edge_keeps_match_evidence_but_does_not_center(scan):
    manager, _, adapter, _ = scan
    exterior(scan, usable=True)
    matched = []

    def match(*args, **kwargs):
        if len(adapter.moves) == 1:
            matched.append(True)
            return candidate([300, 220])
        return no_match()

    manager.matcher = match
    run = wait(manager, start(scan, max_tiles=7, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    assert matched and run["candidates"][0]["match"]["edge_observation"]
    assert not run.get("result") and not run.get("continuation")
    assert run["motion_views"][1]["purpose"] == "edge_return"


def test_edge_budget_never_dispatches_a_return_without_capture_capacity(scan):
    manager, _, adapter, _ = scan
    exterior(scan)
    run = wait(manager, start(scan, max_tiles=2, step_px=60, initial_autofocus=False))
    assert run["reason"] == "view_budget"
    assert len(adapter.moves) == len(run["motion_views"]) == 1
    assert run["edge_return"]["waypoints"] and run["edge_events"]
    assert not any(entry["code"] == "edge_returned" for entry in run["log"])


def test_generic_unusable_final_view_pauses_before_using_stale_interior_node(scan):
    manager, _, adapter, _ = scan

    def visibility(path, observation, *, seed=False):
        value = visible(path, observation, seed=seed)
        value["usable"] = not adapter.moves
        return value

    manager.visibility = visibility
    run = wait(manager, start(scan, max_tiles=8, step_px=60, initial_autofocus=False))
    assert run["status"] == "paused", run["message"]
    assert len(adapter.moves) == 1 and not run.get("edge_events")
    assert run["reason"] in {"image_unusable", "transit_image_unusable"}


def test_pause_and_resume_finishes_saved_edge_route_without_second_autofocus(scan):
    manager, _, adapter, _ = scan
    exterior(scan)
    moved = adapter.move
    paused = []

    def move(*args, **kwargs):
        value = moved(*args, **kwargs)
        if len(adapter.moves) == 2 and not paused:
            paused.append(True)
            manager.pause("page", manager.current["id"])
        return value

    def match(reference, image, lens, *args, **kwargs):
        return (
            self_match(manager, adapter, lens) if reference.name != "reference.png" else no_match()
        )

    adapter.move, manager.matcher = move, match
    run = wait(manager, start(scan, max_tiles=12, step_px=60))
    assert run["status"] == "paused" and run["edge_return"]
    assert len(adapter.moves) == 2 and run["edge_return"]["completed_waypoints"]
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["status"] == "incomplete", run["message"]
    assert len(adapter.commands) == 1
    assert adapter.moves[2] != adapter.moves[1]
    assert any(item["code"] == "edge_returned" for item in run["log"])


def test_native_tolerance_return_remains_connected_to_source_route(scan):
    manager, _, adapter, _ = scan
    origin, _ = exterior(scan)
    moved = adapter.move

    def move(*args, **kwargs):
        value = moved(*args, **kwargs)
        if len(adapter.moves) == 3:
            adapter.position["x"] += 1 / 4096
        return value

    adapter.move = move
    run = wait(manager, start(scan, max_tiles=10, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    saved = manager.records.load(run["id"])
    returned = next(row for row in run["log"] if row["code"] == "edge_returned")
    observation = returned["details"]["observation_id"]
    node = saved["navigation"]["observations"][observation]
    assert saved["navigation"]["nodes"][node]["position_rotations"] == origin


@pytest.mark.parametrize("failure", ["fault", "unknown", "cancel"])
def test_edge_return_keeps_native_failure_and_stop_guards(scan, failure):
    manager, _, adapter, _ = scan
    exterior(scan)
    moved, stage = adapter.move, adapter.stage

    def move(*args, **kwargs):
        if len(adapter.moves) == 1 and failure == "unknown":
            raise ValueError("Unknown native return outcome")
        value = moved(*args, **kwargs)
        if len(adapter.moves) == 2 and failure == "cancel":
            manager.cancel()
        return value

    def status():
        value = stage()
        if len(adapter.moves) == 1 and failure == "fault":
            value["motors"][0]["fault"] = "encoder_fault"
        return value

    adapter.move, adapter.stage = move, status
    run = wait(manager, start(scan, max_tiles=10, step_px=60, initial_autofocus=False))
    assert run["status"] in {"failed", "cancelled"}
    assert len(adapter.moves) <= 2
    assert not any(item["code"] == "edge_returned" for item in run["log"])


def test_warned_edge_leg_retains_measured_approximate_return_evidence(scan):
    manager, _, adapter, _ = scan
    exterior(scan)
    moved = adapter.move

    def move(*args, **kwargs):
        value = moved(*args, **kwargs)
        adapter.position["x"] += 0.03
        return value

    adapter.move = move
    run = wait(manager, start(scan, max_tiles=10, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    assert len(adapter.moves) > 3
    links = manager.records.load(run["id"])["navigation"]["links"]
    assert any(link.get("approximate") for link in links)
    assert any(row["code"] == "edge_returned" for row in run["log"])


def test_legacy_edge_during_centering_abandons_candidate_and_continues_frontier(scan):
    manager, _, adapter, _ = scan
    exterior(scan)
    desired = {"x": adapter.position["x"] + 0.6, "y": adapter.position["y"] + 0.6}
    matched = target_match(adapter, desired)

    def match(*args, **kwargs):
        value = matched(*args, **kwargs)
        x, y = value["candidates"][0]["anchor"]
        return value if 0 <= x < 640 and 0 <= y < 480 else no_match()

    manager.matcher = match
    run = wait(manager, start_legacy(scan, max_tiles=10, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    assert run["edge_events"] and any(row["code"] == "edge_returned" for row in run["log"])
    saved = manager.records.load(run["id"])
    assert saved["blocked_candidates"] and saved["continuation"] is None
    assert len(adapter.moves) > 3 and not run.get("result")
    assert adapter.moves[3] != adapter.moves[0]


def test_usable_seed_edge_directs_first_search_step_away(scan):
    manager, _, adapter, _ = scan
    origin = dict(adapter.position)

    def visibility(path, observation, *, seed=False):
        value = visible(path, observation, seed=seed)
        if seed:
            value["edge"] = {"detected": True, "normal_px": [1, 0], "dark_fraction": 0.4}
        return value

    manager.visibility = visibility
    run = wait(manager, start(scan, max_tiles=4, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    first = -MATRIX @ [adapter.moves[0][a] - origin[a] for a in ("x", "y")]
    assert first[0] < 0
    assert run["edge_events"][0]["seed"]
    assert not run.get("edge_return")
    assert manager.records.load(run["id"])["plan"]["row_direction"] == -1


def test_new_dominant_edge_on_recorded_route_defers_that_corridor(scan, monkeypatch):
    route_via_seed(monkeypatch)
    manager, _, adapter, _ = scan
    detected = []
    origin, stage = dict(adapter.position), adapter.stage

    def limited():
        value = stage()
        for motor in value["motors"]:
            axis = {"top": "x", "bottom": "y"}.get(motor["id"])
            if axis:
                motor["lower_limit_rotations"] = origin[axis] - 0.35
                motor["upper_limit_rotations"] = origin[axis] + 0.35
        return value

    adapter.stage = limited

    def visibility(path, observation, *, seed=False):
        value = visible(path, observation, seed=seed)
        route = manager.current.get("route_continuation")
        if route and route["waypoints"] and not detected:
            detected.append(route["waypoints"][0]["link"])
            value.update(
                usable=False, edge={"detected": True, "normal_px": [1, 0], "dark_fraction": 0.65}
            )
        return value

    manager.visibility = visibility
    run = wait(manager, start(scan, max_tiles=12, step_px=60, initial_autofocus=False))
    assert detected, run["message"]
    assert run["status"] == "incomplete", run["message"]
    saved = manager.records.load(run["id"])
    assert any(link.get("blocked_by_edge") for link in saved["navigation"]["links"])
    assert any(item["code"] == "edge_returned" for item in run["log"])


def test_warned_return_corner_resumes_from_actual_pose_without_target_replay(scan):
    manager, _, adapter, _ = scan
    exterior(scan)
    moved = adapter.move

    def move(*args, **kwargs):
        value = moved(*args, **kwargs)
        if len(adapter.moves) == 2:
            adapter.position["x"] += 0.03
            manager.pause("page", manager.current["id"])
        return value

    def match(reference, image, lens, *args, **kwargs):
        return (
            self_match(manager, adapter, lens) if reference.name != "reference.png" else no_match()
        )

    adapter.move, manager.matcher = move, match
    run = wait(manager, start(scan, max_tiles=10, step_px=60, initial_autofocus=False))
    assert run["status"] == "paused"
    assert len(adapter.moves) == 2 and run["edge_return"]["approximate"]
    missed = adapter.moves[-1]
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["status"] == "incomplete", run["message"]
    assert len(adapter.moves) > 2 and adapter.moves[2] != missed
    assert any(row["code"] == "edge_returned" for row in run["log"])


def test_usable_partial_edge_seed_can_be_restored_without_false_pause(scan):
    manager, _, adapter, _ = scan
    origin = dict(adapter.position)

    def visibility(path, observation, *, seed=False):
        value = visible(path, observation, seed=seed)
        at_seed = all(
            abs(observation["position_rotations"][a] - origin[a]) < 0.001 for a in ("x", "y")
        )
        if at_seed or len(adapter.moves) == 1:
            value["edge"] = {
                "detected": True,
                "normal_px": [1, 0],
                "dark_fraction": 0.4 if at_seed else 0.65,
            }
            value["usable"] = at_seed
        return value

    manager.visibility = visibility
    run = wait(manager, start(scan, max_tiles=8, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    assert run["edge_events"][0]["seed"]
    assert any(row["code"] == "edge_returned" for row in run["log"])
    assert len(adapter.moves) >= 3 and run["edge_return"] is None


def test_warned_final_return_retains_approximate_measured_anchor_association(scan):
    manager, _, adapter, _ = scan
    origin, _ = exterior(scan)
    moved = adapter.move

    def move(*args, **kwargs):
        value = moved(*args, **kwargs)
        if len(adapter.moves) == 3:
            adapter.position["x"] += 0.03
        return value

    adapter.move = move
    run = wait(manager, start(scan, max_tiles=8, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    saved = manager.records.load(run["id"])
    returned = next(row for row in run["log"] if row["code"] == "edge_returned")
    node_id = saved["navigation"]["observations"][returned["details"]["observation_id"]]
    node = saved["navigation"]["nodes"][node_id]
    assert node["position_rotations"]["x"] == pytest.approx(origin["x"] + 0.03, abs=1 / 4096)
    seed_node = next(
        key
        for key, value in saved["navigation"]["nodes"].items()
        if value["position_rotations"] == origin
    )
    association = next(
        link
        for link in saved["navigation"]["links"]
        if {link["from"], link["to"]} == {seed_node, node_id}
    )
    assert association["approximate"]
    assert association["evidence"] == "overlapping_return_anchor_association"
    assert association["commanded_corner"] is None
    assert len(adapter.moves) > 3


def test_legacy_uncertain_interior_route_checkpoint_blocks_resume_centering(scan):
    manager, _, adapter, _ = scan

    def pause(*args, **kwargs):
        manager.pause("page", manager.current["id"])
        return no_match()

    manager.matcher = pause
    run = wait(manager, start(scan, max_tiles=12, step_px=60, initial_autofocus=False))
    # Explicit uncertain checkpoints from earlier versions remain fenced before
    # Resume matching; a new healthy arrival warning alone no longer creates one.
    assert run["status"] == "paused"
    manager.current["route_continuation"] = {"uncertain": True, "tile_id": "0,1", "waypoints": []}
    manager.records.save(manager.current)
    moves = len(adapter.moves)

    def match(reference, image, lens, *args, **kwargs):
        return (
            self_match(manager, adapter, lens)
            if reference.name != "reference.png"
            else candidate([300, 220])
        )

    manager.matcher = match
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["reason"] == "interior_route_uncertain"
    assert len(adapter.moves) == moves and not run.get("continuation")


def test_small_native_arrival_warnings_keep_connected_measured_routes(scan):
    manager, _, adapter, _ = scan
    moved = adapter.move

    def move(*args, **kwargs):
        value = moved(*args, **kwargs)
        if len(adapter.moves) % 2 == 0:
            adapter.position["y"] += 5 / 4096
        return value

    adapter.move = move
    run = wait(manager, start(scan, max_tiles=8, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    graph = manager.records.load(run["id"])["navigation"]
    assert any(link["approximate"] for link in graph["links"])
    connected = {next(iter(graph["nodes"]))}
    while True:
        expanded = connected | {
            node
            for link in graph["links"]
            if link["from"] in connected or link["to"] in connected
            for node in (link["from"], link["to"])
        }
        if expanded == connected:
            break
        connected = expanded
    assert connected == set(graph["nodes"])
    assert not any(gap["reason"] == "interior_route_unavailable" for gap in run["coverage"]["gaps"])
    assert all(
        link["arrival_rotations"] == graph["nodes"][link["to"]]["position_rotations"]
        for link in graph["links"]
    )


def test_thin_side_edges_do_not_interrupt_usable_scan_routes(scan):
    manager, _, adapter, _ = scan
    origin, stage = dict(adapter.position), adapter.stage

    def limited():
        value = stage()
        value["motors"][0]["lower_limit_rotations"] = origin["x"] - 0.35
        value["motors"][0]["upper_limit_rotations"] = origin["x"] + 0.35
        return value

    adapter.stage = limited

    def visibility(path, observation, *, seed=False):
        value = visible(path, observation, seed=seed)
        value["edge"] = {"detected": True, "normal_px": [-0.9963, 0.0856], "dark_fraction": 0.12}
        return value

    manager.visibility = visibility
    run = wait(manager, start(scan, max_tiles=8, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", run["message"]
    assert len(adapter.moves) > 3 and not run.get("edge_return")
    assert all(event.get("seed") for event in run.get("edge_events", []))
    graph = manager.records.load(run["id"])["navigation"]
    assert all(not link.get("blocked_by_edge") for link in graph["links"])
    assert all(
        row["visibility"]["edge_decision"]["action"] == "continue" for row in run["motion_views"]
    )
    assert len({row["position_rotations"]["y"] for row in run["motion_views"]}) > 2
    plan = manager.records.load(run["id"])["plan"]
    assert (
        len({tile["grid"][1] for tile in plan["tiles"].values() if tile["status"] == "visited"}) > 1
    )


def test_route_without_overlapping_images_keeps_existing_inspection_pause(scan, monkeypatch):
    route_via_seed(monkeypatch)
    manager, _, adapter, _ = scan
    moved, shifted = adapter.move, []

    def move(*args, **kwargs):
        value = moved(*args, **kwargs)
        if manager.current.get("route_continuation") and not shifted:
            adapter.position["x"] += 5
            shifted.append(True)
        return value

    adapter.move = move
    run = wait(manager, start(scan, max_tiles=12, step_px=60, initial_autofocus=False))
    assert shifted and run["status"] == "paused", run["message"]
    assert run["reason"] == "route_overlap_unverified"
    assert any(row["code"] == "route_overlap_unverified" for row in run["log"])
    assert run["latest_observation"]["position_rotations"] == adapter.position
    assert not adapter.stops
