"""Directional use of inferred dark edges; it does not establish physical clearance."""

import numpy as np


def decision(visible, position, previous, mapping, *, latched=False):
    edge = visible.get("edge") or {}
    if edge.get("detected") is not True:
        return {"action": "continue", "reason": "no_dark_edge"}
    fraction = edge["dark_fraction"]
    before = (previous or {}).get("position_rotations", position)
    travel = -np.array(mapping) @ [position[a] - before[a] for a in ("x", "y")]
    length = float(np.linalg.norm(travel))
    outward = float(travel @ np.array(edge["normal_px"]))
    prior = (previous or {}).get("edge") or {}
    aligned = bool(prior and np.dot(prior["normal_px"], edge["normal_px"]) >= 0.9)
    growth = fraction - prior["dark_fraction"] if aligned else 0
    heading_out = outward > max(8, 0.35 * length)
    # Broad intrusion turns on at 35%; the return remains latched until a usable
    # view has less than 25% dark area. Thin side bands do not block tangent travel.
    threshold = 0.25 if latched else 0.35
    intrusive = fraction >= threshold or (aligned and fraction >= 0.2 and growth >= 0.05)
    dominating = not visible.get("usable") and fraction >= 0.45
    turn = dominating or (heading_out and intrusive)
    return {
        "action": "turnback" if turn else "continue",
        "reason": "dominant_dark_view"
        if dominating
        else "outward_dark_intrusion"
        if turn
        else "side_edge",
        "travel_px": travel.tolist(),
        "outward_px": outward,
        "dark_fraction": fraction,
        "dark_growth": growth,
    }


def overlap(before, after, mapping, dimensions):
    delta = np.array(mapping) @ [after[a] - before[a] for a in ("x", "y")]
    return bool(np.all(np.abs(delta) <= np.array(dimensions) / 2))
