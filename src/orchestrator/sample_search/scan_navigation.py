"""Recorded interior routes and bounded returns from inferred dark window edges."""

import copy
from collections import deque

import numpy as np

from .scan_anchor import check_anchor
from .scan_diagnostics import arrival_diagnostics
from .scan_edge_policy import decision, overlap
from .scan_planner import defer_tile, summary, support_observation
from .wizard import same_pose


class EdgeTurnback(Exception):
    def __init__(self, data):
        self.data = data
        super().__init__("A broad dark exterior region was detected.")


def edge_detected(visible):
    return (visible.get("edge") or {}).get("detected") is True


def edge_turnback(visible):
    return (visible.get("edge_decision") or {}).get("action") == "turnback"


def _counts(pose):
    return tuple(round(pose[key] * 4096) for key in ("x", "y", "insert"))


def _corner(before, after):
    return {"x": before["x"], "y": after["y"], "insert": before["insert"]}


def _points(poses):
    values = []
    for pose in poses:
        if not values or _counts(values[-1]) != _counts(pose):
            values.append(copy.deepcopy(pose))
    return values


class ScanNavigation:
    def __init__(self, runtime):
        self.runtime, self.run = runtime, runtime.run

    def state(self):
        return copy.deepcopy(
            self.run.get("navigation")
            or {
                "nodes": {},
                "links": [],
                "observations": {},
                "current": None,
                "last_step": None,
            }
        )

    def evaluate(self, observed, visible, movement=None):
        state = self.state()
        previous = copy.deepcopy(state.get("anchor") or state["nodes"].get(state["current"], {}))
        if movement is not None:
            previous["position_rotations"] = movement
        mapping = self.run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"]
        return decision(
            visible,
            observed["position_rotations"],
            previous,
            mapping,
            latched=state.get("edge_latched", False),
        )

    def overlapping(self, before, observation):
        mapping = self.run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"]
        return overlap(
            before,
            observation["position_rotations"],
            mapping,
            [observation["width"], observation["height"]],
        )

    def observe(self, data, *, movement=None, purpose="scan"):
        observed, visible, usable, _ = data
        navigation = self.state()
        if movement is not None:
            navigation["last_step"] = {
                "from_node": navigation["current"],
                "before": copy.deepcopy(movement),
                "after": copy.deepcopy(observed["position_rotations"]),
                "observation_id": observed["id"],
                "purpose": purpose,
                "arrival_warning": bool(observed.get("movement_warning")),
                "commanded_corner": _corner(movement, self.run["planned_step"]["target_rotations"]),
            }
        if (
            not usable
            or (edge_turnback(visible) and purpose not in {"seed", "restored_anchor"})
            or purpose == "edge_return"
            or self.run.get("edge_return")
        ):
            self.runtime.update(navigation=navigation)
            return
        pose = observed["position_rotations"]
        current = navigation["current"]
        node = next(
            (
                key
                for key, value in navigation["nodes"].items()
                if _counts(value["position_rotations"]) == _counts(pose)
            ),
            None,
        )
        if (
            node is None
            and current in navigation["nodes"]
            and same_pose(
                observed["stage_after"], navigation["nodes"][current]["position_rotations"]
            )
        ):
            node = current
        created = node is None
        if created:
            node = observed["id"]
            navigation["nodes"][node] = {
                "position_rotations": copy.deepcopy(pose),
                "observation_id": observed["id"],
                "artifact": observed["artifact"],
                "edge": copy.deepcopy(visible.get("edge")),
            }
        navigation["observations"][observed["id"]] = node
        source = navigation["current"]
        connectivity = False
        if (
            movement is not None
            and source is not None
            and source != node
            and self.overlapping(movement, observed)
        ):
            corner = navigation["last_step"]["commanded_corner"]
            link = {
                "from": source,
                "to": node,
                "forward": _points([corner, pose]),
                "reverse": _points([corner, movement]),
                "departure_rotations": copy.deepcopy(movement),
                "commanded_corner": corner,
                "arrival_rotations": copy.deepcopy(pose),
                "evidence": "overlapping_captured_endpoints_planned_axis_path",
                "approximate": bool(observed.get("movement_warning")),
                "movement_warning": copy.deepcopy(observed.get("movement_warning")),
            }
            existing = next(
                (
                    value
                    for value in navigation["links"]
                    if {value["from"], value["to"]} == {source, node}
                    and not value.get("blocked_by_edge")
                ),
                None,
            )
            if existing is None:
                connectivity = not created and self._path(node) is None
                navigation["links"].append(link)
        elif movement is not None and source != node:
            self.runtime.warn(
                "route_overlap_unverified",
                "The measured views do not establish an overlapping return route.",
                {"departure_rotations": movement, "arrival_rotations": pose},
            )
        navigation["current"] = node
        navigation["anchor"] = {
            "observation_id": observed["id"],
            "position_rotations": copy.deepcopy(pose),
            "artifact": observed["artifact"],
            "node_id": node,
            "edge": copy.deepcopy(visible.get("edge")),
        }
        if not edge_detected(visible) or visible["edge"]["dark_fraction"] < 0.25:
            navigation["edge_latched"] = False
        self.runtime.update(navigation=navigation)
        if movement is None and source is not None and source != node:
            self.associate_anchor(
                source, observed, visible, "overlapping_stationary_anchor_capture"
            )
        self.support_nearby(observed, visible, connectivity=connectivity)
        if purpose == "seed" and edge_detected(visible):
            event = {
                "observation_id": observed["id"],
                "artifact": observed["artifact"],
                "position_rotations": pose,
                "edge": visible["edge"],
                "seed": True,
            }
            self.runtime.update(edge_events=[*self.run.get("edge_events", []), event])
            self.runtime.warn(
                "seed_edge_detected",
                "A usable starting view includes an edge. Search will move away from it.",
                event,
            )

    def associate_anchor(self, source, observation, visible, evidence):
        state = self.state()
        target = state["current"]
        prior = state["nodes"].get(source)
        if (
            not prior
            or source == target
            or not self.overlapping(prior["position_rotations"], observation)
        ):
            return
        if any(
            {link["from"], link["to"]} == {source, target} and not link.get("blocked_by_edge")
            for link in state["links"]
        ):
            return
        state["links"].append(
            {
                "from": source,
                "to": target,
                "forward": [copy.deepcopy(observation["position_rotations"])],
                "reverse": [copy.deepcopy(prior["position_rotations"])],
                "departure_rotations": prior["position_rotations"],
                "commanded_corner": None,
                "arrival_rotations": observation["position_rotations"],
                "approximate": True,
                "evidence": evidence,
                "movement_warning": observation.get("movement_warning"),
            }
        )
        self.runtime.update(navigation=state)
        self.support_nearby(observation, visible)
        if evidence == "overlapping_stationary_anchor_capture":
            self.runtime.warn(
                "route_anchor_reanchored",
                "A fresh measured image is associated with the historical route anchor.",
                {
                    "historical_comparison": arrival_diagnostics(
                        observation["stage_after"], prior["position_rotations"]
                    ),
                    "accepted_observation_id": observation["id"],
                    "accepted_position_rotations": observation["position_rotations"],
                },
            )

    def support_nearby(self, observation, visibility, *, connectivity=False):
        if self.run.get("workflow") == "survey_then_best_v1" and self.run.get("selection"):
            # Return captures update route evidence, not the completed survey.
            return
        plan = copy.deepcopy(self.run.get("plan"))
        if not plan:
            return
        support_observation(plan, observation, visibility, connectivity=connectivity)
        plan["approximate_routes"] = sum(
            link.get("approximate", False) for link in self.state()["links"]
        )
        self.runtime.update(plan=plan)

    def begin_edge(self, data):
        from .scan_runtime import SearchEnd

        if self.run.get("edge_return"):
            return
        observation, visible, _, _ = data
        navigation, plan = self.state(), copy.deepcopy(self.run.get("plan"))
        step = navigation.get("last_step")
        source = (step or {}).get("from_node")
        if (
            not step
            or step.get("observation_id") != observation["id"]
            or source not in navigation["nodes"]
        ):
            self.runtime.warn(
                "edge_without_return_route",
                "A dark edge was detected, but no interior return route is recorded.",
                {"observation_id": observation["id"], "edge": visible["edge"]},
            )
            raise SearchEnd(
                "paused",
                "edge_without_return_route",
                "Start from a clear interior view. No return direction was guessed.",
            )
        if not self.overlapping(step["before"], observation):
            raise SearchEnd(
                "paused",
                "route_overlap_unverified",
                "The measured edge view does not overlap its departure view. Inspect the position.",
            )
        route = self.run.get("route_continuation") or {}
        first = next(iter(route.get("waypoints", [])), {})
        blocked_link = first.get("link")
        if blocked_link:
            for link in navigation["links"]:
                if [link["from"], link["to"]] == blocked_link:
                    link["blocked_by_edge"] = observation["id"]
        tile_id = plan.get("current") if plan else None
        event = {
            "observation_id": observation["id"],
            "artifact": observation["artifact"],
            "position_rotations": observation["position_rotations"],
            "edge": visible["edge"],
            "abandoned_tile_id": tile_id,
            "decision": visible.get("edge_decision"),
        }
        if plan:
            from .scan_frontier import record_boundary

            record_boundary(plan, observation, visible)
            plan.setdefault("edge_avoidance", []).append(event)
            if tile_id:
                tile = plan["tiles"][tile_id]
                tile.update(
                    visibility=copy.deepcopy(visible),
                    observation_id=observation["id"],
                    position_rotations=copy.deepcopy(observation["position_rotations"]),
                )
                defer_tile(plan, tile_id, "detected_dark_edge")
            plan["gaps"]["edge:" + observation["id"]] = {
                "reason": "detected_dark_edge",
                "observation_id": observation["id"],
                "tile_id": tile_id,
                "position_rotations": observation["position_rotations"],
                "evidence": "inferred_exterior",
            }
        original = self.run.get("continuation")
        returned = {
            "source_node": source,
            "edge_observation_id": observation["id"],
            "waypoints": _points(
                [
                    step.get("commanded_corner", _corner(step["before"], step["after"])),
                    step["before"],
                ]
            ),
            "completed_waypoints": [],
        }
        navigation["edge_latched"] = True
        self.runtime.update(
            phase="edge_detected",
            message="Dark window edge detected. Returning along the recorded route.",
            plan=plan,
            navigation=navigation,
            coverage=summary(plan) if plan else self.run["coverage"],
            edge_events=[*self.run.get("edge_events", []), event],
            edge_return=returned,
            continuation=None,
            route_continuation=None,
            blocked_candidates=[
                *self.run.get("blocked_candidates", []),
                original["original_rotations"],
            ]
            if original
            else self.run.get("blocked_candidates", []),
        )
        self.runtime.warn(
            "edge_detected", "Dark edge detected; the outward destination was abandoned.", event
        )

    def candidate_blocked(self, target):
        mapping = np.array(
            self.run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"]
        )
        tolerance = self.run["settings"]["centering_tolerance_px"]
        return any(
            np.linalg.norm(mapping @ [target[a] - old[a] for a in ("x", "y")]) <= tolerance
            for old in self.run.get("blocked_candidates", [])
        )

    def route_result(self, state, leg, data, field):
        """Rebase a healthy arrival warning; never replay an unchanged failed leg."""
        from .scan_runtime import SearchEnd

        if not leg.get("arrival_warning"):
            return True
        state.setdefault("warned_targets", []).append(leg["target_rotations"])
        state["approximate"] = True
        state["actual_rotations"] = data[0]["position_rotations"]
        self.runtime.update(**{field: state})
        if not self.overlapping(self.state()["last_step"]["before"], data[0]):
            state["uncertain"] = True
            self.runtime.update(**{field: state})
            raise SearchEnd(
                "paused",
                "route_overlap_unverified",
                "The measured route views no longer overlap. Inspect the view.",
            )
        return True

    def check_route_leg(self, state, leg):
        from .scan_runtime import SearchEnd

        key = tuple(round(leg["target_rotations"][a] * 4096) for a in ("x", "y"))
        if any(
            key == tuple(round(old[a] * 4096) for a in ("x", "y"))
            for old in state.get("warned_targets", [])
        ):
            raise SearchEnd(
                "paused",
                "route_no_progress",
                "The route would repeat a missed target. Inspect the measured position.",
            )

    def return_inside(self):
        from .scan_runtime import SearchEnd

        if (self.run.get("edge_return") or {}).get("uncertain"):
            raise SearchEnd(
                "paused",
                "edge_return_route_uncertain",
                "The return corner was not reached. Start a new search from the inspected view.",
            )
        data = None
        while self.run.get("edge_return", {}).get("waypoints"):
            self.runtime.boundary()
            state = copy.deepcopy(self.run["edge_return"])
            target = state["waypoints"][0]
            self.runtime.update(
                phase="edge_backtracking",
                message="Returning through the recorded interior route; focus is unchanged.",
            )
            if not same_pose(self.runtime.check()[0], target):
                leg = self.runtime.next_step(target)
                self.check_route_leg(state, leg)
                data = self.runtime.move_step(leg, purpose="edge_return")
                self.route_result(state, leg, data, "edge_return")
                if not data[2] and not edge_detected(data[1]):
                    raise SearchEnd(
                        "paused",
                        "edge_return_image_unusable",
                        "The return view is unusable without clear edge evidence. Inspect it.",
                    )
                if not leg["reaches_target"] and not same_pose(data[0]["stage_after"], target):
                    continue
            state["completed_waypoints"].append(state["waypoints"].pop(0))
            self.runtime.update(edge_return=state)
        if data is None:
            data = self.runtime.image_tile(purpose="edge_return")
        observation, visible, usable, _ = data
        navigation = self.state()
        source = self.run["edge_return"]["source_node"]
        source_view = navigation["nodes"][source]
        at_source = same_pose(observation["stage_after"], source_view["position_rotations"])
        old_edge, new_edge = source_view.get("edge"), visible.get("edge")
        restored_anchor = bool(
            at_source
            and old_edge
            and new_edge
            and np.dot(old_edge["normal_px"], new_edge["normal_px"]) >= 0.9
            and new_edge["dark_fraction"] <= old_edge["dark_fraction"] + 0.1
        )
        if not usable or (
            edge_detected(visible)
            and visible["edge"]["dark_fraction"] >= 0.6
            and not restored_anchor
        ):
            raise SearchEnd(
                "paused",
                "edge_return_view_unconfirmed",
                "The saved interior position still shows an edge or unusable image. "
                "Inspect the view.",
            )
        source_overlap = self.overlapping(source_view["position_rotations"], observation)
        if not at_source and not source_overlap:
            self.runtime.warn(
                "route_overlap_unverified",
                "The measured return view has no verified connection to the old anchor. "
                "Unsupported destinations remain deferred.",
                {"position_rotations": observation["position_rotations"]},
            )
        navigation["current"] = source if at_source else None
        self.runtime.update(
            navigation=navigation,
            edge_return=None,
            phase="searching",
            message="A usable measured view is available. Continuing with another frontier.",
        )
        self.observe(data, purpose="restored_anchor")
        if not at_source and source_overlap:
            self.associate_anchor(
                source, observation, visible, "overlapping_return_anchor_association"
            )
        self.runtime.warn(
            "edge_returned",
            "A usable measured view is available; search will continue elsewhere.",
            {
                "observation_id": observation["id"],
                "position_rotations": observation["position_rotations"],
                "anchor_status": "within_native_tolerance"
                if at_source
                else "approximate"
                if source_overlap
                else "overlap_unverified",
            },
        )
        return data

    def _path(self, destination):
        navigation = self.state()
        current = navigation["current"]
        queue, seen = deque([(current, [])]), {current}
        while queue:
            node, path = queue.popleft()
            if node == destination:
                return path
            for link in navigation["links"]:
                if link.get("blocked_by_edge"):
                    continue
                if link["from"] == node:
                    other, waypoints = link["to"], link["forward"]
                elif link["to"] == node:
                    other, waypoints = link["from"], link["reverse"]
                else:
                    continue
                if other not in seen:
                    seen.add(other)
                    steps = [
                        {
                            "target_rotations": copy.deepcopy(pose),
                            "link": [link["from"], link["to"]],
                        }
                        for pose in waypoints
                    ]
                    queue.append((other, [*path, *steps]))
        return None

    def route_to(self, tile):
        from .scan_runtime import SearchEnd

        if (self.run.get("route_continuation") or {}).get("uncertain"):
            raise SearchEnd(
                "paused",
                "interior_route_uncertain",
                "The route corner was not reached. Start a new search from the inspected view.",
            )
        navigation = self.state()
        if not navigation["nodes"]:
            return
        checked = check_anchor(self)
        navigation = self.state()
        supports = tile.get("supported_by", [])
        if not supports:
            # Earlier saved plans have no support IDs. Only an observed adjacent
            # interior grid field can establish a new frontier's starting point.
            supports = [
                item.get("observation_id")
                for item in self.run["plan"]["tiles"].values()
                if item["status"] == "visited"
                and item.get("usable")
                and sum(abs(a - b) for a, b in zip(item["grid"], tile["grid"], strict=True)) == 1
            ]
        options = []
        for identifier in supports:
            node = navigation["observations"].get(identifier)
            if node is not None:
                path = self._path(node)
                if path is not None:
                    options.append(path)
        if not options:
            plan = copy.deepcopy(self.run["plan"])
            defer_tile(plan, tile["id"], "interior_route_unavailable")
            self.runtime.update(plan=plan, coverage=summary(plan), route_continuation=None)
            return False
        continuation = self.run.get("route_continuation")
        if not continuation or continuation["tile_id"] != tile["id"]:
            self.runtime.update(
                route_continuation={"tile_id": tile["id"], "waypoints": min(options, key=len)}
            )
        return self._follow_route(checked)

    def route_to_observation(self, identifier):
        """Return to a saved candidate through recorded routes, never a guessed shortcut."""
        from .scan_runtime import SearchEnd

        if (self.run.get("route_continuation") or {}).get("uncertain"):
            raise SearchEnd(
                "paused",
                "interior_route_uncertain",
                "The return route is uncertain. Inspect the measured stage position.",
            )
        checked = check_anchor(self)
        navigation = self.state()
        node = navigation["observations"].get(identifier)
        path = self._path(node) if node in navigation["nodes"] else None
        if path is None:
            raise SearchEnd(
                "paused",
                "candidate_return_route_unavailable",
                "The best candidate has no recorded return route. Ranked images remain available.",
            )
        route_id = "candidate:" + identifier
        continuation = self.run.get("route_continuation")
        if not continuation or continuation["tile_id"] != route_id:
            self.runtime.update(route_continuation={"tile_id": route_id, "waypoints": path})
        return self._follow_route(
            checked, message="Returning through recorded views to the best candidate."
        )

    def _follow_route(self, checked=None, *, message=None):
        from .scan_runtime import SearchEnd

        data = checked
        while self.run["route_continuation"]["waypoints"]:
            self.runtime.boundary()
            continuation = copy.deepcopy(self.run["route_continuation"])
            waypoint = continuation["waypoints"][0]
            target = waypoint.get("target_rotations", waypoint)
            self.runtime.update(
                phase="routing_inside",
                message=message or "Following recorded interior views to another frontier.",
            )
            if not same_pose(self.runtime.check()[0], target):
                leg = self.runtime.next_step(target)
                self.check_route_leg(continuation, leg)
                data = self.runtime.move_step(leg, purpose="interior_route")
                self.route_result(continuation, leg, data, "route_continuation")
                if not data[2]:
                    raise SearchEnd(
                        "paused",
                        "interior_route_image_unusable",
                        "A recorded interior route now has an unusable image. Inspect the view.",
                    )
                if not leg["reaches_target"] and not same_pose(data[0]["stage_after"], target):
                    continue
            continuation["waypoints"].pop(0)
            self.runtime.update(route_continuation=continuation)
        self.runtime.update(route_continuation=None)
        return data
