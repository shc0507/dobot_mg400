"""Unusable edge returns retry once, then use earlier measured interior routes."""

import copy
from types import SimpleNamespace

import numpy as np
import pytest
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start, visible


def wait(manager, job):
    if job:
        job["thread"].join(15)
        assert not job["thread"].is_alive(), {
            key: manager.current.get(key) for key in ("status", "phase", "views_used", "message")
        }
    return manager.state("page")["run"]


def return_scene(
    scan, *, bad_frames=2, all_bad=False, persistent_bad=False, arrival_offset=0.0, on_bad=None
):
    manager, _, adapter, _ = scan
    capture, move = adapter.capture, adapter.move
    scene = {"trigger": None, "frames": [], "moves": [], "bad": []}

    def moved(*args, **kwargs):
        before = copy.deepcopy(adapter.position)
        value = move(*args, **kwargs)
        if manager.current.get("edge_return") and scene["trigger"]:
            nearest = scene["trigger"]["source_pose"]
            if all(abs(adapter.position[axis] - nearest[axis]) < 1 / 4096 for axis in ("x", "y")):
                adapter.position["x"] += arrival_offset
        scene["moves"].append((before, copy.deepcopy(adapter.position)))
        return value

    def captured(*args, **kwargs):
        observation = capture(*args, **kwargs)
        run = manager.current
        value = visible(None, observation)
        kind = "interior"
        if (
            scene["trigger"] is None
            and len(adapter.moves) >= 3
            and run.get("planned_step", {}).get("reaches_target") is False
        ):
            navigation = run["navigation"]
            source = navigation["current"]
            scene["trigger"] = {
                "observation_id": observation["id"],
                "source": source,
                "source_pose": copy.deepcopy(navigation["nodes"][source]["position_rotations"]),
                "nodes": copy.deepcopy(navigation["nodes"]),
                "links": copy.deepcopy(navigation["links"]),
                "move_count": len(adapter.moves),
            }
            kind = "edge"
            value.update(
                usable=False,
                edge={"detected": True, "normal_px": [1, 0], "dark_fraction": 0.65},
            )
        elif scene["trigger"] and (run.get("edge_return") or persistent_bad):
            source = scene["trigger"]["source_pose"]
            at_source = all(
                abs(observation["position_rotations"][axis] - source[axis]) <= 4 / 4096
                for axis in ("x", "y")
            )
            if all_bad or (at_source and (persistent_bad or len(scene["bad"]) < bad_frames)):
                kind = "blank_return"
                value.update(usable=False, edge=None)
                scene["bad"].append(observation["id"])
                if on_bad:
                    on_bad(scene, observation)
        scene["frames"].append(
            {
                "id": observation["id"],
                "kind": kind,
                "position": copy.deepcopy(observation["position_rotations"]),
                "moves": len(adapter.moves),
                "edge_return": bool(run.get("edge_return")),
                "visibility": value,
            }
        )
        return observation

    def visibility(path, observation, *, seed=False):
        return copy.deepcopy(
            next(row["visibility"] for row in scene["frames"] if row["id"] == observation["id"])
        )

    adapter.move, adapter.capture = moved, captured
    manager.visibility = visibility
    return scene


@pytest.mark.parametrize("arrival_offset", [0, 3 / 4096])
@pytest.mark.parametrize("initial_autofocus", [False, True])
def test_unusable_nearest_anchor_with_no_edge_retries_then_returns_farther_inside(
    scan, arrival_offset, initial_autofocus
):
    manager, _, adapter, _ = scan
    scene = return_scene(scan, arrival_offset=arrival_offset, persistent_bad=True)
    run = wait(manager, start(scan, max_tiles=16, step_px=60, initial_autofocus=initial_autofocus))
    assert scene["trigger"] and len(scene["trigger"]["nodes"]) >= 2
    assert run["status"] == "incomplete", (run["reason"], run["message"])
    assert run["reason"] == "view_budget"
    assert len(scene["bad"]) == 2
    bad = [row for row in scene["frames"] if row["kind"] == "blank_return"]
    assert bad[0]["moves"] == bad[1]["moves"]  # The retry captures without moving.
    assert bad[0]["position"] == bad[1]["position"]
    assert sum(row["code"] == "edge_return_image_retry" for row in run["log"]) == 1
    assert sum(row["code"] == "edge_return_fallback" for row in run["log"]) >= 1
    returned = next(row for row in run["log"] if row["code"] == "edge_returned")
    restored = next(
        row for row in scene["frames"] if row["id"] == returned["details"]["observation_id"]
    )
    old = scene["trigger"]
    assert restored["kind"] == "interior"
    assert any(
        all(
            abs(restored["position"][axis] - node["position_rotations"][axis]) < 4 / 4096
            for axis in ("x", "y")
        )
        for identifier, node in old["nodes"].items()
        if identifier != old["source"]
    )
    restored_index = scene["frames"].index(restored)
    assert any(
        not row["edge_return"] and row["moves"] > restored["moves"]
        for row in scene["frames"][restored_index + 1 :]
    )
    assert all(row["kind"] != "blank_return" for row in scene["frames"][restored_index + 1 :])
    bad_ids = set(scene["bad"])
    assert not any(
        row.get("usable") for row in run["motion_views"] if row["observation_id"] in bad_ids
    )
    saved = manager.records.load(run["id"])
    assert not bad_ids.intersection(saved["navigation"]["observations"])
    assert saved["edge_events"] == run["edge_events"]
    assert run["edge_events"][0]["observation_id"] == old["observation_id"]
    assert not run["coverage"]["coverage_complete"]
    assert len(adapter.commands) == int(initial_autofocus)
    assert all(action == "autofocus" for action, params in adapter.commands)
    assert adapter.position["insert"] == 3
    assert max(
        np.linalg.norm(MATRIX, axis=0) @ np.abs([after[axis] - before[axis] for axis in ("x", "y")])
        for before, after in scene["moves"]
    ) <= 60 + 1e-8 + abs(arrival_offset) * np.linalg.norm(MATRIX[:, 0])


def test_single_fresh_retry_can_restore_nearest_anchor_without_extra_retreat(scan):
    manager, _, adapter, _ = scan
    scene = return_scene(scan, bad_frames=1)
    run = wait(manager, start(scan, max_tiles=14, step_px=60, initial_autofocus=False))
    assert run["status"] == "incomplete", (run["reason"], run["message"])
    assert len(scene["bad"]) == 1
    bad_index = next(
        index for index, row in enumerate(scene["frames"]) if row["kind"] == "blank_return"
    )
    before, after = scene["frames"][bad_index : bad_index + 2]
    assert before["moves"] == after["moves"]
    assert after["kind"] == "interior"
    assert any(row["code"] == "edge_returned" for row in run["log"])
    assert not adapter.commands


def test_all_recorded_returns_unusable_exhausts_without_a_loop_or_false_success(scan):
    manager, _, adapter, _ = scan
    scene = return_scene(scan, all_bad=True)
    run = wait(manager, start(scan, max_tiles=40, step_px=60, initial_autofocus=False))
    assert run["status"] == "paused", (run["reason"], run["message"])
    assert len(scene["bad"]) >= 2 and run["edge_events"]
    assert len(scene["bad"]) < 20
    assert not any(row["code"] == "edge_returned" for row in run["log"])
    assert not run.get("selection") and not adapter.commands
    grouped = {}
    for row in scene["frames"]:
        if row["kind"] == "blank_return":
            key = tuple(round(row["position"][axis] * 4096) for axis in ("x", "y"))
            grouped[key] = grouped.get(key, 0) + 1
    assert max(grouped.values()) <= 2
    assert not run["coverage"]["coverage_complete"]


@pytest.mark.parametrize("change", ["cancel", "reference", "stop", "insert", "control", "limits"])
def test_edge_recovery_does_not_continue_across_context_or_stop_changes(scan, change):
    manager, _, adapter, _ = scan

    def interrupt(scene, observation):
        if change == "cancel":
            manager.cancel()
        elif change == "reference":
            adapter.revision += 1
        elif change == "stop":
            adapter.epoch += 1
        elif change == "insert":
            adapter.position["insert"] += 0.1
        elif change == "limits":
            stage = adapter.stage

            def changed():
                value = stage()
                value["motors"][0]["upper_limit_rotations"] -= 1
                return value

            adapter.stage = changed
        else:
            adapter.control = False

    scene = return_scene(scan, on_bad=interrupt)
    run = wait(manager, start(scan, max_tiles=24, step_px=60, initial_autofocus=False))
    assert scene["bad"]
    first_bad = next(row for row in scene["frames"] if row["kind"] == "blank_return")
    assert len(adapter.moves) == first_bad["moves"]
    assert run["status"] in {"failed", "cancelled"}, (run["reason"], run["message"])
    assert not any(row["code"] == "edge_returned" for row in run["log"])
    assert not adapter.commands


def test_fallback_without_measured_progress_does_not_repeat_targets(scan):
    manager, _, adapter, _ = scan
    scene = return_scene(scan, persistent_bad=True)
    move = adapter.move
    failed_moves = []

    def stuck(*args, **kwargs):
        before = dict(adapter.position)
        value = move(*args, **kwargs)
        if len(scene["bad"]) >= 2 and manager.current.get("edge_return"):
            failed_moves.append(copy.deepcopy(adapter.moves[-1]))
            adapter.position.update(before)
        return value

    adapter.move = stuck
    run = wait(manager, start(scan, max_tiles=24, step_px=60, initial_autofocus=False))
    assert len(failed_moves) == 1  # A failed return cannot authorize a different anchor.
    assert run["status"] in {"paused", "failed"}, (run["reason"], run["message"])
    assert "progress" in run["reason"] or "progress" in run["message"].lower()
    targets = [tuple(move[axis] for axis in ("x", "y")) for move in failed_moves]
    assert len(targets) == len(set(targets))
    assert not any(row["code"] == "edge_returned" for row in run["log"])
    assert not adapter.commands


@pytest.mark.parametrize("blocked", [False, True])
def test_fallback_never_guesses_a_route_to_a_disconnected_earlier_anchor(scan, blocked):
    manager, _, adapter, _ = scan

    def remove_route(scene, observation):
        if len(scene["bad"]) != 2:
            return
        navigation = manager.current["navigation"]
        if blocked:
            for link in navigation["links"]:
                link["blocked_by_edge"] = "previous-edge"
        else:
            navigation["links"].clear()

    scene = return_scene(scan, persistent_bad=True, on_bad=remove_route)
    run = wait(manager, start(scan, max_tiles=24, step_px=60, initial_autofocus=False))
    assert len(scene["bad"]) == 2
    assert run["status"] == "paused", (run["reason"], run["message"])
    last_bad = next(row for row in reversed(scene["frames"]) if row["kind"] == "blank_return")
    assert len(adapter.moves) == last_bad["moves"]
    assert not any(row["code"] == "edge_returned" for row in run["log"])
    assert not adapter.commands


def test_recovery_stops_before_moving_when_view_budget_has_no_capture_capacity(scan):
    manager, _, adapter, _ = scan
    scene = return_scene(scan, persistent_bad=True)
    run = wait(manager, start(scan, max_tiles=6, step_px=60, initial_autofocus=False))
    assert scene["trigger"]
    assert run["status"] == "incomplete" and run["reason"] == "view_budget", run["message"]
    assert run["views_used"] == 6
    assert len(scene["frames"]) == 6
    assert len(adapter.moves) == len(run["motion_views"])
    assert not adapter.commands


def test_fallback_skips_tiny_anchor_corrections_but_keeps_their_recorded_path():
    from test_sample_search_manager import Adapter

    from orchestrator.sample_search.scan_edge_return import _fallback

    poses = {
        name: {"x": x, "y": 2.482666, "insert": 3.0}
        for name, x in (
            ("weak", 1.4152832),
            ("tiny", 1.4160),
            ("earlier", 1.45459),
            ("outward", 1.3774414),
            ("unlinked", 1.4934),
        )
    }
    graph = {
        "nodes": {key: {"position_rotations": value} for key, value in poses.items()},
        "links": [
            {
                "from": "earlier",
                "to": "tiny",
                "forward": [poses["tiny"]],
                "reverse": [poses["earlier"]],
            },
            {"from": "tiny", "to": "weak", "forward": [poses["weak"]], "reverse": [poses["tiny"]]},
            {
                "from": "weak",
                "to": "outward",
                "forward": [poses["outward"]],
                "reverse": [poses["weak"]],
                "blocked_by_edge": "edge",
            },
        ],
        "unavailable_nodes": {"weak": {}},
    }
    navigation = SimpleNamespace(
        state=lambda: copy.deepcopy(graph),
        overlapping=lambda before, observation: True,
        run={
            "pinned": {
                "xy": {
                    "lenses": {"5x": {"fit": {"matrix_px_per_rotation": [[5200, 0], [0, -5200]]}}}
                }
            },
            "settings": {"step_px": 200},
        },
    )
    state = {
        "source_node": "weak",
        "recorded_nodes": list(poses),
        "failed_nodes": ["weak"],
        "edge": {"normal_px": [1, 0]},
    }
    observed = {"position_rotations": {**poses["weak"], "x": poses["weak"]["x"] - 3 / 4096}}
    adapter = Adapter()
    adapter.position = copy.deepcopy(observed["position_rotations"])
    observed["stage_after"] = adapter.stage()
    node, path, gain = _fallback(navigation, state, observed)
    assert node == "earlier"
    assert path == [poses["tiny"], poses["earlier"]]
    assert gain > 200
    # A failed correction may be traversed, but is not another retry destination.
    state["failed_nodes"].append("tiny")
    assert _fallback(navigation, state, observed)[:2] == (node, path)
    # Neither a failed destination nor a disconnected clear view is a substitute.
    graph["unavailable_nodes"]["earlier"] = {}
    state["failed_nodes"].append("earlier")
    assert _fallback(navigation, state, observed) is None


def test_bad_intermediate_anchor_stays_out_of_normal_routes_after_clear_destination():
    from test_sample_search_manager import Adapter

    from orchestrator.sample_search.scan_edge_return import _record_view
    from orchestrator.sample_search.scan_navigation import ScanNavigation

    poses = {
        name: {"x": x, "y": 2.0, "insert": 3.0}
        for name, x in (("clear", 1.0), ("weak", 1.1), ("other", 1.2))
    }
    graph = {
        "current": "clear",
        "nodes": {name: {"position_rotations": pose} for name, pose in poses.items()},
        "links": [
            {
                "from": "clear",
                "to": "weak",
                "forward": [poses["weak"]],
                "reverse": [poses["clear"]],
            },
            {
                "from": "weak",
                "to": "other",
                "forward": [poses["other"]],
                "reverse": [poses["weak"]],
            },
        ],
    }
    run = {"navigation": copy.deepcopy(graph), "edge_return": {"edge_observation_id": "edge"}}
    navigation = ScanNavigation(
        SimpleNamespace(run=run, update=lambda **values: run.update(values))
    )
    adapter = Adapter()

    def frame(node, usable):
        adapter.position = copy.deepcopy(poses[node])
        observation = {
            "id": node + str(usable),
            "position_rotations": copy.deepcopy(poses[node]),
            "stage_after": adapter.stage(),
        }
        _record_view(navigation, (observation, {"usable": usable, "edge": None}, usable, {}))

    assert navigation._path("other")
    frame("weak", False)
    frame("clear", True)
    assert navigation.state()["nodes"] == graph["nodes"]
    assert navigation.state()["unavailable_nodes"]["weak"]["edge_observation_id"] == "edge"
    assert navigation._path("other") is None
    frame("weak", True)
    assert not navigation.state()["unavailable_nodes"]
    assert navigation._path("other")
