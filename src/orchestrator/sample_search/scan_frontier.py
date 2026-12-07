"""Inferred image-edge directions and finite reconsideration of scan frontiers."""

import copy
import math

SIDES = {"left": (0, -1), "right": (0, 1), "top": (1, -1), "bottom": (1, 1)}
SIDE_ORDER = ("right", "bottom", "left", "top")


def record_boundary(plan, observation, visibility):
    """Record one inferred side per raw image, without claiming physical coverage."""
    edge = visibility.get("edge") or {}
    normal = edge.get("normal_px")
    identifier = observation.get("id")
    if (
        edge.get("detected") is not True
        or not isinstance(identifier, str)
        or not identifier
        or not isinstance(normal, (list, tuple))
        or len(normal) != 2
        or any(type(value) not in (int, float) or not math.isfinite(value) for value in normal)
        or math.hypot(*normal) == 0
    ):
        return False
    axis = 0 if abs(normal[0]) >= abs(normal[1]) else 1
    side = (
        ("left" if normal[0] < 0 else "right")
        if axis == 0
        else ("top" if normal[1] < 0 else "bottom")
    )
    evidence = plan.setdefault("boundary_evidence", {})
    if any(identifier in row["observation_ids"] for row in evidence.values()):
        return False
    new_side = side not in evidence
    row = evidence.setdefault(side, {"observation_ids": []})
    row["observation_ids"].append(identifier)
    row.update(
        latest_observation_id=identifier,
        position_rotations=copy.deepcopy(observation.get("position_rotations")),
        normal_px=list(normal),
        dark_fraction=edge.get("dark_fraction"),
        usable=bool(visibility.get("usable")),
    )
    if new_side:
        plan["evidence_revision"] = plan.get("evidence_revision", 0) + 1
    return True


def boundary_summary(plan):
    evidence = plan.get("boundary_evidence", {})
    sides = {
        side: {
            "status": "inferred" if evidence.get(side) else "not_observed",
            "observations": len(evidence.get(side, {}).get("observation_ids", [])),
            "latest_observation_id": evidence.get(side, {}).get("latest_observation_id"),
        }
        for side in SIDES
    }
    missing = [side for side, value in sides.items() if value["status"] == "not_observed"]
    return {
        "boundary_sides": sides,
        "missing_boundary_sides": missing,
        "four_sides_observed": not missing,
    }


def _projection(grid, side):
    axis, sign = SIDES[side]
    return grid[axis] * sign


def _extent(plan, side):
    return max(
        (
            _projection(tile["grid"], side)
            for tile in plan["tiles"].values()
            if tile["status"] == "visited" and tile.get("usable")
        ),
        default=0,
    )


def choose_direction(plan):
    """Seek missing sides where a ready field extends the measured grid."""
    missing = boundary_summary(plan)["missing_boundary_sides"]
    active = plan.get("active_boundary_direction")
    order = [active] if active in missing else []
    order.extend(side for side in SIDE_ORDER if side in missing and side != active)
    for side in order:
        extent = _extent(plan, side)
        if any(_projection(plan["tiles"][key]["grid"], side) > extent for key in plan["pending"]):
            plan["active_boundary_direction"] = side
            return side, extent
    plan["active_boundary_direction"] = None
    return None


def direction_priority(tile, direction):
    if direction is None:
        return 0
    side, extent = direction
    return 0 if _projection(tile["grid"], side) > extent else 1


def reconsider_deferred(plan):
    """Grant one final route recheck per field per existing evidence revision."""
    revision = plan.get("evidence_revision", 0)
    retried = plan.setdefault("frontier_rechecks", {})
    reopened = False
    for identifier, tile in plan["tiles"].items():
        if (
            tile["status"] != "deferred"
            or not tile.get("supported_by")
            or retried.get(identifier, -1) >= revision
        ):
            continue
        retried[identifier] = revision
        tile.update(status="pending", retry_revision=revision)
        plan["pending"].append(identifier)
        old = plan["gaps"].pop(identifier, None)
        tile.setdefault("deferral_history", []).append(old)
        reopened = True
    return reopened
