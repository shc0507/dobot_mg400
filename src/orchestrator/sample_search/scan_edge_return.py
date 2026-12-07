"""Recover an edge view through recorded routes without trusting a weak anchor."""

import copy
from collections import deque

import numpy as np

from .wizard import same_pose


def _edge(visible):
    return (visible.get("edge") or {}).get("detected") is True


def _confirmed(data, source):
    observation, visible, usable, _ = data
    old, new = source.get("edge"), visible.get("edge")
    restored = bool(
        same_pose(observation["stage_after"], source["position_rotations"])
        and old
        and new
        and np.dot(old["normal_px"], new["normal_px"]) >= 0.9
        and new["dark_fraction"] <= old["dark_fraction"] + 0.1
    )
    return usable and (not _edge(visible) or new["dark_fraction"] < 0.6 or restored)


def _initialize(navigation):
    runtime, run = navigation.runtime, navigation.run
    state = copy.deepcopy(run["edge_return"])
    event = next(
        (
            value
            for value in run.get("edge_events", [])
            if value["observation_id"] == state["edge_observation_id"]
        ),
        {},
    )
    # Earlier paused reports stored only an observation ID and the reverse path.
    state.setdefault("edge", copy.deepcopy(event.get("edge")))
    state.setdefault("edge_position_rotations", copy.deepcopy(event.get("position_rotations")))
    state.setdefault("abandoned_tile_id", event.get("abandoned_tile_id"))
    state.setdefault("failed_nodes", [])
    state.setdefault("rechecked_nodes", [])
    state.setdefault("recorded_nodes", list(navigation.state()["nodes"]))
    plan = copy.deepcopy(run.get("plan"))
    if plan and state["abandoned_tile_id"] in plan["tiles"]:
        plan.setdefault("frontier_rechecks", {})[state["abandoned_tile_id"]] = plan.get(
            "evidence_revision", 0
        )
    runtime.update(edge_return=state, plan=plan)
    return state


def _record_view(navigation, data):
    """Keep weak intermediate anchors out of normal routes, too."""
    observation = data[0]
    graph = navigation.state()
    unavailable = graph.setdefault("unavailable_nodes", {})
    for node, value in graph["nodes"].items():
        if not same_pose(observation["stage_after"], value["position_rotations"]):
            continue
        if _confirmed(data, value):
            unavailable.pop(node, None)
        else:
            unavailable[node] = {
                "node_id": node,
                "observation_id": observation["id"],
                "position_rotations": copy.deepcopy(observation["position_rotations"]),
                "edge_observation_id": navigation.run["edge_return"]["edge_observation_id"],
            }
    navigation.runtime.update(navigation=graph)


def _follow(navigation):
    """Finish the recorded path even if an intermediate frame loses the edge."""
    from .scan_runtime import SearchEnd

    runtime, run = navigation.runtime, navigation.run
    data = None
    while run["edge_return"]["waypoints"]:
        runtime.boundary()
        state = copy.deepcopy(run["edge_return"])
        target = state["waypoints"][0]
        runtime.update(
            phase="edge_backtracking",
            message="Returning through recorded views; focus is unchanged.",
        )
        if not same_pose(runtime.check()[0], target):
            leg = runtime.next_step(target)
            navigation.check_route_leg(state, leg)
            data = runtime.move_step(leg, purpose="edge_return")
            navigation.route_result(state, leg, data, "edge_return")
            _record_view(navigation, data)
            before = navigation.state()["last_step"]["before"]
            if leg["path_px"] > 0 and not any(
                abs(data[0]["position_rotations"][axis] - before[axis]) >= 0.5 / 4096
                for axis in ("x", "y")
            ):
                state["uncertain"] = True
                runtime.update(edge_return=state)
                raise SearchEnd(
                    "paused",
                    "route_no_progress",
                    "The return move made no measured encoder progress. Inspect the stage.",
                )
            if not data[2]:
                runtime.warn(
                    "edge_return_image_unusable",
                    "This return image is unusable. "
                    "Continuing only along the recorded return path.",
                    {
                        "observation_id": data[0]["id"],
                        "position_rotations": data[0]["position_rotations"],
                        "edge_observation_id": state["edge_observation_id"],
                        "edge_detected_now": _edge(data[1]),
                    },
                )
            if not leg["reaches_target"] and not same_pose(data[0]["stage_after"], target):
                continue
        state["completed_waypoints"].append(state["waypoints"].pop(0))
        runtime.update(edge_return=state)
    if data is None:
        data = runtime.image_tile(purpose="edge_return")
        _record_view(navigation, data)
    return data


def _fallback(navigation, state, observation):
    """Select a recorded inward route; the edge is local recovery evidence only."""
    graph, run = navigation.state(), navigation.run
    source = state["source_node"]
    normal = (state.get("edge") or {}).get("normal_px")
    if not normal or not navigation.overlapping(
        graph["nodes"][source]["position_rotations"], observation
    ):
        return None
    mapping = np.asarray(run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"])
    normal = np.asarray(normal, dtype=float)
    origin = observation["position_rotations"]

    def inward(pose):
        # Stage displacement moves image features opposite to the camera's view.
        return float((mapping @ [pose[a] - origin[a] for a in ("x", "y")]) @ normal)

    # Failed anchors may be intermediate waypoints on an acyclic recorded path,
    # but each endpoint is tried and rechecked only once during this recovery.
    allowed = set(state["recorded_nodes"])
    queue, seen, options = deque([(source, [], 0.0)]), {source}, []
    while queue:
        node, path, cost = queue.popleft()
        gain = inward(graph["nodes"][node]["position_rotations"])
        if (
            node != source
            and node not in state["failed_nodes"]
            and gain > 2
            and not same_pose(
                observation["stage_after"], graph["nodes"][node]["position_rotations"]
            )
        ):
            options.append((node, path, cost, gain))
        for link in graph["links"]:
            if link.get("blocked_by_edge"):
                continue
            if link["from"] == node:
                other, points = link["to"], link["forward"]
            elif link["to"] == node:
                other, points = link["from"], link["reverse"]
            else:
                continue
            if other in seen or other not in allowed:
                continue
            seen.add(other)
            distance, before = cost, graph["nodes"][node]["position_rotations"]
            for target in points:
                distance += float(
                    np.linalg.norm(mapping @ [target[a] - before[a] for a in ("x", "y")])
                )
                before = target
            queue.append((other, [*path, *copy.deepcopy(points)], distance))
    if not options:
        return None
    # Tiny arrival corrections remain waypoints. Prefer a distinct earlier view
    # instead of spending a fresh-image retry at every correction node.
    meaningful = max(2, run["settings"].get("step_px", 200) / 4)
    substantial = [option for option in options if option[3] >= meaningful]
    node, path, _, gain = min(substantial or options, key=lambda option: (option[2], -option[3]))
    return node, path, gain


def _failed(navigation, data):
    runtime, run = navigation.runtime, navigation.run
    state = copy.deepcopy(run["edge_return"])
    source = state["source_node"]
    if source not in state["failed_nodes"]:
        state["failed_nodes"].append(source)
    graph = navigation.state()
    details = {
        "node_id": source,
        "observation_id": data[0]["id"],
        "position_rotations": copy.deepcopy(data[0]["position_rotations"]),
        "edge_observation_id": state["edge_observation_id"],
    }
    graph.setdefault("unavailable_nodes", {})[source] = details
    runtime.update(navigation=graph, edge_return=state)
    runtime.warn(
        "edge_return_anchor_unusable",
        "This recorded anchor is still unusable after a fresh image. Checking an earlier route.",
        details,
    )
    option = _fallback(navigation, state, data[0])
    if option is None:
        return False
    node, waypoints, gain = option
    state.update(source_node=node, waypoints=waypoints)
    runtime.update(edge_return=state)
    runtime.warn(
        "edge_return_fallback",
        "Returning farther inward through recorded waypoints to another measured anchor.",
        {**details, "next_node_id": node, "inward_gain_px": gain, "waypoints": waypoints},
    )
    return True


def _restore(navigation, data):
    runtime, run = navigation.runtime, navigation.run
    observation, visible, _, _ = data
    graph = navigation.state()
    source = run["edge_return"]["source_node"]
    prior = graph["nodes"][source]
    at_source = same_pose(observation["stage_after"], prior["position_rotations"])
    overlapping = navigation.overlapping(prior["position_rotations"], observation)
    if not at_source and not overlapping:
        runtime.warn(
            "route_overlap_unverified",
            "The measured return view has no verified connection to the old anchor. "
            "Unsupported destinations remain deferred.",
            {"position_rotations": observation["position_rotations"]},
        )
    graph["current"] = source if at_source else None
    runtime.update(
        navigation=graph,
        edge_return=None,
        phase="searching",
        message="A usable measured view is available. Continuing with another frontier.",
    )
    navigation.observe(data, purpose="restored_anchor")
    if not at_source and overlapping:
        navigation.associate_anchor(
            source, observation, visible, "overlapping_return_anchor_association"
        )
    runtime.warn(
        "edge_returned",
        "A usable measured view is available; search will continue elsewhere.",
        {
            "observation_id": observation["id"],
            "position_rotations": observation["position_rotations"],
            "anchor_status": "within_native_tolerance"
            if at_source
            else "approximate"
            if overlapping
            else "overlap_unverified",
        },
    )
    return data


def return_inside(navigation):
    from .scan_runtime import SearchEnd

    runtime, run = navigation.runtime, navigation.run
    state = _initialize(navigation)
    if state.get("uncertain"):
        raise SearchEnd(
            "paused",
            "edge_return_route_uncertain",
            "The return corner was not reached. Start a new search from the inspected view.",
        )
    while True:
        data = _follow(navigation)
        state = copy.deepcopy(run["edge_return"])
        source = navigation.state()["nodes"][state["source_node"]]
        if _confirmed(data, source):
            return _restore(navigation, data)
        if state["source_node"] not in state["rechecked_nodes"]:
            runtime.boundary()
            state["rechecked_nodes"].append(state["source_node"])
            runtime.update(edge_return=state, phase="checking_edge_return")
            runtime.warn(
                "edge_return_image_retry",
                "Checking one fresh image at this anchor without moving or changing focus.",
                {"node_id": state["source_node"], "observation_id": data[0]["id"]},
            )
            data = runtime.image_tile(purpose="edge_return")
            _record_view(navigation, data)
            if _confirmed(data, source):
                return _restore(navigation, data)
        runtime.boundary()
        if not _failed(navigation, data):
            raise SearchEnd(
                "paused",
                "edge_return_view_unconfirmed",
                "Recorded inward return routes are exhausted or unavailable. "
                "No usable return image was found. Inspect the view.",
            )
