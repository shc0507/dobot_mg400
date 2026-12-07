"""Separate finished inferred exploration from proof of physical chip coverage."""

import math
from collections import Counter

from .scan_frontier import boundary_summary

MATCHED_VIEW = {"matched", "ambiguous", "low_confidence", "no_match"}
BOUNDARY_GAPS = {"detected_dark_edge", "inferred_edge_direction", "inferred_rim"}


def _compared(tile):
    return bool(
        tile
        and tile.get("status") == "visited"
        and tile.get("usable") is True
        and tile.get("match_status") in MATCHED_VIEW
    )


def _gap_tile(plan, key, gap):
    tiles = plan.get("tiles", {})
    identifier = gap.get("tile_id")
    if identifier in tiles:
        return tiles[identifier]
    for prefix in ("view:", "arrival:"):
        if key.startswith(prefix):
            return tiles.get(key[len(prefix) :])
    if key in tiles:
        return tiles[key]
    grid = gap.get("grid")
    return (
        next((tile for tile in tiles.values() if tile.get("grid") == grid), None) if grid else None
    )


def _arrival_cell_captured(plan, tile):
    """Require the full planned sampling cell inside a usable measured image."""
    if not _compared(tile):
        return False
    try:
        matrix = plan["mapping"]
        dimensions, spacing = plan["dimensions"], plan["grid_step_px"]
        target, measured = tile["target_rotations"], tile["position_rotations"]
        delta = [target[axis] - measured[axis] for axis in ("x", "y")]
        shift = [sum(row[index] * delta[index] for index in range(2)) for row in matrix]
        if len(matrix) != 2 or any(len(row) != 2 for row in matrix):
            return False
        if len(dimensions) != 2 or len(spacing) != 2:
            return False
        numbers = [*delta, *shift, *dimensions, *spacing]
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in numbers):
            return False
        return all(
            0 < step <= size and abs(offset) + step / 2 <= size / 2 + 1e-9
            for offset, step, size in zip(shift, spacing, dimensions, strict=True)
        )
    except (KeyError, TypeError, IndexError, ValueError, OverflowError):
        return False


def survey_coverage(plan):
    """Analyze saved evidence only; never mutate a plan or reopen destinations.

    Inferred exterior fields remain in the physical-coverage gap list. A usable
    compared frame with uncertain window classification is nevertheless searched.
    Unknown routes, unobserved interior fields, native travel limits and unusable
    interior images remain unresolved. Actual capture/time budgets are checked by
    the runtime in addition to the grid-view budget examined here.
    """
    plan = plan or {}
    tiles, gaps = plan.get("tiles", {}), plan.get("gaps", {})
    counts = {"boundary_excluded": 0, "usable_uncertain": 0, "arrival_covered": 0, "unresolved": 0}
    reasons = Counter()
    represented = set()
    for key, gap in gaps.items():
        reason = gap.get("reason", "unknown_gap")
        tile = _gap_tile(plan, key, gap)
        if tile:
            represented.add(tile.get("id"))
        if reason in BOUNDARY_GAPS:
            counts["boundary_excluded"] += 1
        elif reason == "uncertain_visibility" and _compared(tile):
            counts["usable_uncertain"] += 1
        elif reason == "stage_target_mismatch" and _arrival_cell_captured(plan, tile):
            counts["arrival_covered"] += 1
        else:
            counts["unresolved"] += 1
            reasons[reason] += 1
    for identifier, tile in tiles.items():
        if identifier in represented or tile.get("status") == "pending":
            continue
        if tile.get("status") == "deferred" or not _compared(tile):
            counts["unresolved"] += 1
            reasons[
                "deferred_without_evidence"
                if tile.get("status") == "deferred"
                else "uncompared_view"
            ] += 1
    visited = [tile for tile in tiles.values() if tile.get("status") == "visited"]
    compared = sum(_compared(tile) for tile in visited)
    maximum = plan.get("max_tiles")
    within_budget = type(maximum) is int and maximum > 0 and len(visited) < maximum
    ready = bool(plan.get("pending") or plan.get("current")) or any(
        tile.get("status") == "pending" for tile in tiles.values()
    )
    missing = boundary_summary(plan)["missing_boundary_sides"]
    status = (
        "no_compared_views"
        if not compared
        else "view_budget"
        if not within_budget
        else "searching"
        if ready
        else "edges_missing"
        if missing
        else "unresolved_areas"
        if counts["unresolved"]
        else "survey_complete"
    )
    return {
        "survey_complete": status == "survey_complete",
        "survey_status": status,
        "survey_gap_counts": counts,
        "survey_unresolved_reasons": dict(sorted(reasons.items())),
        "survey_missing_sides": missing,
    }
