"""Record every planned field and rank captured views, independent of threshold."""

import copy
import math

from .scan_planner import footprint

WORKFLOW = "fixed_window_v1"


def _score(candidate):
    value = candidate.get("confidence_score")
    return (
        value
        if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 100
        else None
    )


def view_row(run, observation, result, index=None):
    """Build image evidence without claiming that a grid field was visited."""
    candidates = [item for item in result.get("candidates", []) if _score(item) is not None]
    candidate = max(candidates, key=_score, default=None)
    score = _score(candidate) if candidate else None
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
        "match_status": result["status"],
        "confidence_score": score,
        "confidence_version": result.get("confidence_version"),
        "confidence_threshold": run["settings"]["confidence_threshold"],
        "accepted": score is not None and score >= run["settings"]["confidence_threshold"],
        "movement_warning": observation.get("movement_warning"),
        "match": {
            key: copy.deepcopy(value)
            for key, value in (candidate or {}).items()
            if key != "correspondences"
        },
    }


def record_view(runtime, observation, result, index):
    run = runtime.run
    row = view_row(run, observation, result, index)
    rows = [*run["tiles"], row]
    distinct = {}
    for item in rows:
        if item["confidence_score"] is None:
            continue
        key = tuple(round(item["position_rotations"][axis] * 4096) for axis in ("x", "y"))
        prior = distinct.get(key)
        if prior is None or item["confidence_score"] > prior["confidence_score"]:
            distinct[key] = item
    ranked = sorted(distinct.values(), key=lambda item: (-item["confidence_score"], item["index"]))
    grid = copy.deepcopy(run["grid"])
    grid.update(completed=index + 1, next_index=index + 1, remaining=grid["total"] - index - 1)
    extra = [item for item in run.get("observations", []) if item.get("kind")]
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
        grid=grid,
        views_used=len(extra) + len(rows),
    )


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
