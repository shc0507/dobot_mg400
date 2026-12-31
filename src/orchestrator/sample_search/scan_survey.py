"""Record every planned field and rank captured views, independent of threshold."""

import copy
import math

import numpy as np

from .scan_planner import footprint
from .scan_refinement import marked_target

WORKFLOW = "fixed_window_v1"
# Scores of clear matches are nearly equal, so a small difference carries no information.
SCORE_TIE = 3.0
# Views of one target agree within this part of the shorter image side.
SAME_TARGET = 0.1
# A captured view whose image comparison has not finished.
PENDING = "comparing"


def _score(candidate):
    value = candidate.get("confidence_score")
    return (
        value
        if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 100
        else None
    )


def _match_fields(result, threshold):
    candidates = [item for item in result.get("candidates", []) if _score(item) is not None]
    candidate = max(candidates, key=_score, default=None)
    score = _score(candidate) if candidate else None
    return {
        "match_status": result["status"],
        "confidence_score": score,
        "confidence_version": result.get("confidence_version"),
        "confidence_threshold": threshold,
        "accepted": score is not None and score >= threshold,
        "match": {
            key: copy.deepcopy(value)
            for key, value in (candidate or {}).items()
            if key != "correspondences"
        },
    }


def view_row(run, observation, result, index=None):
    """Build image evidence without claiming that a grid field was visited."""
    return {
        "tile_id": str(index) if index is not None else "current_view",
        "index": index if index is not None else -1,
        "observation_id": observation["id"],
        "artifact": observation["artifact"],
        "width": observation["width"],
        "height": observation["height"],
        "captured_at": observation.get("captured_at"),
        "position_rotations": copy.deepcopy(observation["position_rotations"]),
        "capture_position_rotations": copy.deepcopy(observation["position_rotations"]),
        "target_rotations": copy.deepcopy(
            run["grid"]["points"][index] if index is not None else observation["position_rotations"]
        ),
        "footprint": footprint(run["grid"], observation["position_rotations"]),
        "focus": copy.deepcopy(observation.get("focus")),
        "movement_warning": observation.get("movement_warning"),
        **_match_fields(result, run["settings"]["confidence_threshold"]),
    }


def best_view(run):
    """Choose the view that measures the best-scoring target most accurately.

    The highest score selects the target. Views with a nearly equal score that show the
    same target differ only in how far it lies from the image center. Calibration error
    grows with that distance, so the most central view gives the best coordinates.
    """
    best = run["candidates"][0]
    try:
        reference = marked_target(run, best)
        matrix = np.asarray(run["grid"]["mapping"], dtype=float)
        near = []
        for view in run["tiles"]:
            score = view["confidence_score"]
            if score is None or score < best["confidence_score"] - SCORE_TIE:
                continue
            target = marked_target(run, view)
            apart = matrix @ [
                target["target_rotations"][axis] - reference["target_rotations"][axis]
                for axis in ("x", "y")
            ]
            if math.hypot(*apart) <= SAME_TARGET * min(view["width"], view["height"]):
                near.append((math.hypot(*target["pixel_delta"]), view))
    except (KeyError, TypeError, ValueError):
        return best  # Centering reports an unusable match with its own message.
    return min(near, key=lambda item: item[0])[1]


def _publish(runtime, rows, **values):
    distinct = {}
    for item in rows:
        if item["confidence_score"] is None:
            continue
        key = tuple(round(item["position_rotations"][axis] * 4096) for axis in ("x", "y"))
        prior = distinct.get(key)
        if prior is None or item["confidence_score"] > prior["confidence_score"]:
            distinct[key] = item
    ranked = sorted(distinct.values(), key=lambda item: (-item["confidence_score"], item["index"]))
    extra = [item for item in runtime.run.get("observations", []) if item.get("kind")]
    runtime.update(
        tiles=rows,
        observations=extra
        + [
            {
                key: item[key]
                for key in (
                    "observation_id",
                    "artifact",
                    "position_rotations",
                    "match_status",
                    "confidence_score",
                    "confidence_threshold",
                    "confidence_version",
                )
            }
            for item in rows
        ],
        candidates=ranked[:5],
        top_candidates=copy.deepcopy(ranked[:5]),
        views_used=len(extra) + len(rows),
        **values,
    )


def record_view(runtime, observation, result, index):
    """Save a captured field and advance the grid. ``result`` can still be pending."""
    with runtime.manager.lock:
        run = runtime.run
        grid = copy.deepcopy(run["grid"])
        grid.update(completed=index + 1, next_index=index + 1, remaining=grid["total"] - index - 1)
        _publish(runtime, [*run["tiles"], view_row(run, observation, result, index)], grid=grid)


def complete_view(runtime, index, result):
    """Add the finished comparison to a saved field. The grid does not change."""
    with runtime.manager.lock:
        run = runtime.run
        fields = _match_fields(result, run["settings"]["confidence_threshold"])
        rows = [{**row, **fields} if row["index"] == index else row for row in run["tiles"]]
        _publish(runtime, rows, latest_match=result)


def interrupted_selection(run):
    selection = run.get("selection")
    if run.get("workflow") != WORKFLOW or not selection or selection["status"] == "positioned":
        return
    selection["status"] = "unpositioned"
    selection["actual_rotations"] = copy.deepcopy(run["context"]["position"])
    run["result"] = {
        "status": "best_view_unpositioned",
        "survey_complete": run["grid"]["remaining"] == 0,
        "winning_view": copy.deepcopy(run.get("winning_view")),
    }
