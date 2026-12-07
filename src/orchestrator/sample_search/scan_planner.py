"""Bounded image-aligned coverage planning. Coordinates are encoder rotations."""

import copy
import math

import numpy as np

from .coordinates import preview_coordinates
from .registration import number, vector
from .scan_coverage import survey_coverage
from .scan_frontier import (
    boundary_summary,
    choose_direction,
    direction_priority,
    reconsider_deferred,
    record_boundary,
)
from .scan_motion import validate_step
from .stage_checks import reached

DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))
MAX_TILES = 1000


def _xy(values):
    return {axis: number(float(v)) for axis, v in zip(("x", "y"), values, strict=True)}


def _key(grid):
    return f"{grid[0]},{grid[1]}"


def _pose(plan, grid):
    origin = np.array([plan["origin"][a] for a in ("x", "y")])
    position = origin + np.array(plan["basis_rotations"]).T @ grid
    return {**_xy(position), "insert": plan["origin"]["insert"]}


def footprint(plan, position):
    """Return the actual parallelogram, not its axis-aligned bounding box."""
    origin = np.array([position[a] for a in ("x", "y")])
    inverse = np.array(plan["inverse_mapping"])
    width, height = plan["dimensions"]
    center = np.array([width / 2, height / 2])
    return [
        _xy(origin + inverse @ (center - point))
        for point in np.array([[0, 0], [width, 0], [width, height], [0, height]])
    ]


def create_plan(observation, xy_profile, limits, *, step_px=200, overlap=None, max_tiles=100):
    """Create JSON state. The operator must start at a view inside the opening.

    The inverse calibration maps an image-aligned grid into stage coordinates.
    Adjacent fields therefore overlap even when the camera is rotated. Discovery
    remains bounded by native travel limits and the number of acquired tiles.
    """
    if observation.get("objective") != "5x":
        raise ValueError("Start the automatic search with a captured 5x image.")
    preview_coordinates(
        observation, [observation["width"] / 2, observation["height"] / 2], xy_profile
    )
    if overlap is not None:
        overlap = number(overlap)
        if not 0.05 <= overlap <= 0.75:
            raise ValueError("Image overlap must be between 5% and 75%.")
    else:
        step_px = validate_step(step_px, [observation["width"], observation["height"]])
    if type(max_tiles) is not int or not 1 <= max_tiles <= MAX_TILES:
        raise ValueError(f"The search needs a limit of 1 to {MAX_TILES} views.")
    if not isinstance(limits, dict) or set(limits) != {"x", "y"}:
        raise ValueError("The search needs current X and Y travel limits.")
    limits = {a: vector(limits[a]) for a in ("x", "y")}
    position = observation["position_rotations"]
    if any(not low <= position[a] <= high or low >= high for a, (low, high) in limits.items()):
        raise ValueError("The starting view is outside the current X/Y travel limits.")
    matrix = np.array(xy_profile["lenses"]["5x"]["fit"]["matrix_px_per_rotation"])
    inverse = np.linalg.inv(matrix)
    dimensions = [observation["width"], observation["height"]]
    spacing = (
        [size * (1 - overlap) for size in dimensions] if overlap is not None else [step_px] * 2
    )
    basis = [(-inverse[:, i] * spacing[i]).tolist() for i in (0, 1)]
    if any(np.linalg.norm(b) < 2 / 4096 for b in basis):
        raise ValueError("The calibrated view spacing is below encoder resolution.")
    plan = {
        "schema_version": 1,
        "origin": copy.deepcopy(position),
        "dimensions": dimensions,
        "mapping": matrix.tolist(),
        "inverse_mapping": inverse.tolist(),
        "basis_rotations": basis,
        "limits": limits,
        "overlap": overlap,
        "step_px": step_px if overlap is None else None,
        "grid_step_px": spacing,
        "shape_hint": "circular_or_oval",
        "max_tiles": max_tiles,
        "profile": {k: xy_profile[k] for k in ("id", "revision")},
        "bindings": copy.deepcopy(observation["bindings"]),
        "tiles": {},
        "pending": [],
        "current": None,
        "boundaries": [],
        "gaps": {},
        "evidence_revision": 0,
        "support_evidence": [],
        "row_direction": 1,
        "last_grid": None,
        "boundary_evidence": {},
        "frontier_rechecks": {},
    }
    _enqueue(plan, [0, 0])
    return plan


def _enqueue(plan, grid, support=None):
    key = _key(grid)
    if key in plan["tiles"]:
        if support is not None:
            values = plan["tiles"][key].setdefault("supported_by", [])
            if support not in values:
                values.append(support)
        return
    gap = plan["gaps"].get(key)
    if gap and gap["reason"] != "deferred_visibility":
        return
    # A new usable overlapping view can support a previously deferred frontier.
    plan["gaps"].pop(key, None)
    position = _pose(plan, grid)
    if any(not low <= position[a] <= high for a, (low, high) in plan["limits"].items()):
        plan["gaps"][key] = {"grid": grid, "reason": "travel_limit"}
        return
    plan["tiles"][key] = {
        "id": key,
        "grid": list(grid),
        "target_rotations": position,
        "footprint": footprint(plan, position),
        "status": "pending",
        "supported_by": [support] if support is not None else [],
    }
    plan["pending"].append(key)


def defer_tile(plan, identifier, reason):
    """Wait for new spatial evidence instead of deleting a possible destination."""
    tile = plan["tiles"][identifier]
    tile.update(status="deferred", deferred_at=plan.get("evidence_revision", 0))
    tile.pop("retry_revision", None)
    if identifier in plan["pending"]:
        plan["pending"].remove(identifier)
    if plan["current"] == identifier:
        plan["current"] = None
    plan["gaps"][identifier] = {"grid": tile["grid"], "reason": reason}


def support_observation(plan, observation, visibility, *, connectivity=False):
    """New overlapping measured coverage can reopen a deferred destination once."""
    record_boundary(plan, observation, visibility)
    if not visibility.get("usable"):
        return
    mapping = np.array(plan["mapping"])
    pose = observation["position_rotations"]
    evidence = plan.setdefault("support_evidence", [])
    spacing = plan.get("step_px") or min(plan["grid_step_px"])
    new = all(
        np.linalg.norm(mapping @ [pose[a] - old["position_rotations"][a] for a in ("x", "y")])
        >= max(2, spacing / 4)
        for old in evidence
    )
    if new or connectivity:
        plan["evidence_revision"] = plan.get("evidence_revision", 0) + 1
    if new:
        evidence.append(
            {"observation_id": observation["id"], "position_rotations": copy.deepcopy(pose)}
        )
    revision = plan.get("evidence_revision", 0)
    # A warning arrival can shift the image by a few encoder counts. Use the
    # overlapping measured view, rather than an exact planned-radius test.
    reach = min(plan["dimensions"]) / 2
    for identifier, tile in plan["tiles"].items():
        if tile["status"] not in {"pending", "deferred"}:
            continue
        delta = mapping @ [tile["target_rotations"][a] - pose[a] for a in ("x", "y")]
        if np.linalg.norm(delta) > reach:
            continue
        supports = tile.setdefault("supported_by", [])
        if observation["id"] not in supports:
            supports.append(observation["id"])
        if (
            (new or connectivity)
            and tile["status"] == "deferred"
            and tile.get("deferred_at", -1) < revision
        ):
            tile["status"] = "pending"
            tile["retry_revision"] = revision
            plan["pending"].append(identifier)
            old = plan["gaps"].pop(identifier, None)
            tile.setdefault("deferral_history", []).append(old)


def _defer(plan, grid):
    key = _key(grid)
    if key in plan["tiles"] or key in plan["gaps"]:
        return
    position = _pose(plan, grid)
    within_bounds = all(low <= position[a] <= high for a, (low, high) in plan["limits"].items())
    plan["gaps"][key] = {
        "grid": list(grid),
        "reason": "deferred_visibility" if within_bounds else "travel_limit",
    }


def _outside(plan, tile):
    # Multi-view geometry supports an inferred rim, not physical identity. A
    # pruned field always remains a gap. It cannot support an exhaustive negative.
    corners = np.array([[p[a] for a in ("x", "y")] for p in tile["footprint"]])
    for boundary in plan["boundaries"]:
        if boundary["support"] < 2 or not boundary.get("prunable", True):
            continue
        normal = np.array(boundary["normal"])
        distances = corners @ normal - boundary["offset"]
        tangent = np.array([-normal[1], normal[0]])
        along = corners @ tangent
        interval = boundary["interval"]
        # A locally observed segment does not establish an infinite straight rim.
        supported_span = (
            float(along.min()) >= interval[0] - boundary["uncertainty"]
            and float(along.max()) <= interval[1] + boundary["uncertainty"]
        )
        if supported_span and float(distances.min()) > boundary["uncertainty"]:
            return True
    return False


def next_tile(plan, current_position=None):
    """Reserve one pending view. Repeat calls return it until record_tile()."""
    if plan["current"] is not None:
        return copy.deepcopy(plan["tiles"][plan["current"]])
    if sum(t["status"] == "visited" for t in plan["tiles"].values()) >= plan["max_tiles"]:
        return None
    while plan["pending"] or reconsider_deferred(plan):
        position = current_position or plan["origin"]
        pending = [plan["tiles"][key] for key in plan["pending"]]
        direction = choose_direction(plan)
        # Nearby fields minimize travel. Prefer the existing row for equal costs.
        tile = min(
            pending,
            key=lambda t: (
                _seed_preference(plan, t),
                direction_priority(t, direction),
                _row_preference(plan, t),
                _edge_preference(plan, t),
                math.hypot(*(t["target_rotations"][a] - position[a] for a in ("x", "y"))),
                abs(t["grid"][1]),
                abs(t["grid"][0]),
                t["id"],
            ),
        )
        retry = tile.pop("retry_revision", None)
        outward = _edge_outward(plan, tile) and retry is None
        if outward or _outside(plan, tile):
            defer_tile(plan, tile["id"], "inferred_edge_direction" if outward else "inferred_rim")
            continue
        plan["current"] = tile["id"]
        return copy.deepcopy(tile)
    return None


def _row_preference(plan, tile):
    last = plan.get("last_grid")
    if last is None:
        return (0, abs(tile["grid"][1]), abs(tile["grid"][0]))
    dx, dy = tile["grid"][0] - last[0], tile["grid"][1] - last[1]
    if dy == 0 and dx * plan.get("row_direction", 1) > 0:
        return (0, abs(dx), 0)
    if dy:
        return (1, abs(dy), abs(dx))
    return (2, abs(dx), 0)


def _seed_preference(plan, tile):
    if plan.get("last_grid") != [0, 0]:
        return 0
    for event in plan.get("edge_avoidance", []):
        if event.get("seed"):
            delta = -np.array(plan["mapping"]) @ [
                tile["target_rotations"][a] - event["position_rotations"][a] for a in ("x", "y")
            ]
            along = float(delta @ np.array(event["edge"]["normal_px"]))
            return 0 if along < -max(8, np.linalg.norm(delta) * 0.35) else 1
    return 0


def _edge_directions(plan, tile):
    for event in plan.get("edge_avoidance", []):
        if (event.get("decision") or {}).get("action") != "turnback":
            continue
        delta = -np.array(plan["mapping"]) @ [
            tile["target_rotations"][axis] - event["position_rotations"][axis]
            for axis in ("x", "y")
        ]
        # A local observed edge does not establish an infinite boundary.
        if np.linalg.norm(delta) <= min(plan["dimensions"]) / 2:
            normal = np.array(event["edge"]["normal_px"])
            yield float(delta @ normal), float(np.linalg.norm(delta))


def _edge_outward(plan, tile):
    return any(along > max(1.0, length * 0.25) for along, length in _edge_directions(plan, tile))


def _edge_preference(plan, tile):
    return (
        0
        if any(along < -max(1.0, length * 0.5) for along, length in _edge_directions(plan, tile))
        else 1
    )


def _boundary(plan, candidate, observation):
    endpoints = np.array([vector(p) for p in candidate["endpoints"]])
    center = np.array(plan["dimensions"]) / 2
    pose = np.array([observation["position_rotations"][a] for a in ("x", "y")])
    points = pose + (np.array(plan["inverse_mapping"]) @ (center - endpoints).T).T
    normal_image = np.array(vector(candidate["normal_px"]))
    normal = -np.array(plan["mapping"]).T @ normal_image
    length = float(np.linalg.norm(normal))
    if length <= 0 or not math.isfinite(length):
        return
    normal /= length
    offset = float(points.mean(axis=0) @ normal)
    tangent = np.array([-normal[1], normal[0]])
    interval = sorted((points @ tangent).tolist())
    uncertainty = max(np.linalg.norm(plan["basis_rotations"], axis=1)) * 0.05
    # Parallax and calibration error are not corrected by pretending this line
    # lies on the chip. This band remains explicit in the coverage result.
    entry = {
        "normal": normal.tolist(),
        "offset": offset,
        "interval": interval,
        "uncertainty": float(uncertainty),
        "support": 1,
        "observations": [observation["id"]],
        "positions": [pose.tolist()],
        "evidence": "inferred_rim",
        "prunable": candidate.get("prunable", True) and not candidate.get("polyline_px"),
    }
    if candidate.get("polyline_px"):
        trace = np.array([vector(p) for p in candidate["polyline_px"]])
        entry["polyline_rotations"] = (
            pose + (np.array(plan["inverse_mapping"]) @ (center - trace).T).T
        ).tolist()
        # A partial curved rim does not authorize extrapolating a half-plane.
        # Keep each measured trace instead of joining its endpoints into a chord.
        plan["boundaries"].append(entry)
        return
    for existing in plan["boundaries"]:
        if (
            not existing.get("polyline_rotations")
            and existing.get("prunable", True) == entry["prunable"]
            and np.dot(existing["normal"], normal) > 0.99
            and abs(existing["offset"] - offset) <= uncertainty
            and min(existing["interval"][1], interval[1])
            - max(existing["interval"][0], interval[0])
            > 0.2 * min(np.ptp(existing["interval"]), np.ptp(interval))
        ):
            if observation["id"] in existing["observations"]:
                return
            if min(np.linalg.norm(pose - p) for p in existing["positions"]) <= uncertainty:
                return
            existing["observations"].append(observation["id"])
            existing["positions"].append(pose.tolist())
            existing["support"] += 1
            existing["interval"] = [
                min(existing["interval"][0], interval[0]),
                max(existing["interval"][1], interval[1]),
            ]
            return
    plan["boundaries"].append(entry)


def record_tile(plan, tile_id, observation, visibility, *, usable, match_status="no_match"):
    """Save observed geometry and queue neighbors without changing equipment."""
    if tile_id != plan["current"] or tile_id not in plan["tiles"]:
        raise ValueError("The captured view does not belong to the pending search position.")
    identifier = observation.get("id")
    if (
        not isinstance(identifier, str)
        or not identifier
        or len(identifier) > 128
        or any(
            view.get("observation_id") == identifier
            for tile in plan["tiles"].values()
            for view in (tile, *tile.get("history", []))
        )
    ):
        raise ValueError("The search view needs a new captured image identity.")
    if (
        observation.get("objective") != "5x"
        or observation.get("image_space") != "raw"
        or [observation.get("width"), observation.get("height")] != plan["dimensions"]
        or observation.get("bindings") != plan["bindings"]
    ):
        raise ValueError("The captured view no longer matches the search image setup.")
    if not isinstance(visibility, dict) or type(usable) is not bool:
        raise ValueError("Each search view needs explicit visibility and image quality.")
    if not isinstance(match_status, str) or len(match_status) > 64:
        raise ValueError("The matching status is invalid.")
    tile = plan["tiles"][tile_id]
    record_boundary(plan, observation, visibility)
    previous = plan.get("last_grid")
    if previous and tile["grid"][1] != previous[1]:
        plan["row_direction"] = -plan.get("row_direction", 1)
    elif previous and tile["grid"][0] != previous[0]:
        plan["row_direction"] = 1 if tile["grid"][0] > previous[0] else -1
    plan["last_grid"] = tile["grid"].copy()
    tile.update(
        status="visited",
        observation_id=observation["id"],
        position_rotations=copy.deepcopy(observation["position_rotations"]),
        footprint=footprint(plan, observation["position_rotations"]),
        visibility=copy.deepcopy(visibility),
        usable=usable,
        match_status=match_status,
    )
    plan["pending"].remove(tile_id)
    plan["current"] = None
    if usable:
        support_observation(plan, observation, visibility)
    if not usable or visibility.get("classification") != "opening":
        plan["gaps"]["view:" + tile_id] = {
            "grid": tile["grid"],
            "reason": "unusable_image" if not usable else "uncertain_visibility",
        }
    for boundary in visibility.get("boundaries", [])[:4]:
        _boundary(plan, boundary, observation)
    expand = usable or visibility.get("classification") == "opening"
    for dx, dy in DIRECTIONS:
        grid = [tile["grid"][0] + dx, tile["grid"][1] + dy]
        # A blank edge is not outside, but it cannot justify driving farther into
        # unobserved space. Continue frontier views supported by other tiles.
        if expand:
            _enqueue(plan, grid, support=observation["id"])
        else:
            _defer(plan, grid)


def revisit_tile(plan, tile_id, observation, visibility, *, usable, match_status="no_match"):
    """Refresh a visited field without erasing its earlier image or gap evidence."""
    tile = plan["tiles"].get(tile_id)
    if plan["current"] is not None or not tile or tile["status"] != "visited":
        raise ValueError("Only a visited field without a pending move can be checked again.")
    stage = observation.get("stage_after")
    axes = {axis["id"]: axis for axis in (stage or {}).get("motors", [])}
    for motor, axis in (("top", "x"), ("bottom", "y"), ("insert", "insert")):
        measured = {
            "position_rotations": number(observation["position_rotations"][axis]),
            "tolerance": axes.get(motor, {}).get("tolerance") if stage is not None else 2 / 4096,
        }
        if not reached(measured, tile["position_rotations"][axis]):
            raise ValueError("Return to the recorded field before checking its image again.")
    revised = copy.deepcopy(plan)
    earlier = copy.deepcopy(tile)
    earlier.pop("history", None)
    earlier["gap"] = revised["gaps"].pop("view:" + tile_id, None)
    revised["tiles"][tile_id].setdefault("history", []).append(earlier)
    revised["current"] = tile_id
    revised["pending"].insert(0, tile_id)
    record_tile(revised, tile_id, observation, visibility, usable=usable, match_status=match_status)
    # Validate on a copy so an invalid new frame cannot corrupt the checkpoint.
    plan.clear()
    plan.update(revised)


def summary(plan):
    """Return bounded JSON progress. Rim inference never proves target absence."""
    visited = [t for t in plan["tiles"].values() if t["status"] == "visited"]
    budget = len(visited) >= plan["max_tiles"]
    deferred = sum(t["status"] == "deferred" for t in plan["tiles"].values())
    deferred += sum(g["reason"] == "deferred_visibility" for g in plan["gaps"].values())
    reason = (
        "tile_budget"
        if budget
        else "ready"
        if plan["pending"]
        else "deferred_frontier"
        if deferred
        else "frontier_exhausted"
    )
    return {
        "status": reason,
        "visited": len(visited),
        "searched": sum(
            t.get("usable", False) and t.get("match_status") != "unusable" for t in visited
        ),
        "usable": sum(t.get("usable", False) for t in visited),
        "pending": len(plan["pending"]),
        "ready": len(plan["pending"]),
        "unresolved": len(plan["gaps"]),
        "deferred": deferred,
        "boundary_excluded": sum(
            tile["status"] == "deferred"
            and (plan["gaps"].get(tile["id"]) or {}).get("reason")
            in {"detected_dark_edge", "inferred_edge_direction", "inferred_rim"}
            for tile in plan["tiles"].values()
        ),
        "approximate_routes": plan.get("approximate_routes", 0),
        **boundary_summary(plan),
        **survey_coverage(plan),
        "coverage_complete": False,
        "coverage_message": "The observed views do not prove complete coverage of the opening.",
        "max_tiles": plan["max_tiles"],
        "overlap": plan["overlap"],
        "step_px": plan.get("step_px"),
        "grid_step_px": plan.get("grid_step_px"),
        "shape_hint": plan.get("shape_hint", "circular_or_oval"),
        "limits": copy.deepcopy(plan["limits"]),
        "tiles": copy.deepcopy(list(plan["tiles"].values())),
        "gaps": copy.deepcopy(list(plan["gaps"].values())),
        "boundaries": copy.deepcopy(plan["boundaries"]),
    }
