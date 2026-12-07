"""Rank a complete 5x survey, then return to one pinned image candidate."""

import copy
import math

import numpy as np

from orchestrator.transfer_motion import coordinates

from .coordinates import preview_coordinates
from .scan_candidates import accepted_candidates
from .wizard import same_pose

WORKFLOW = "survey_then_best_v1"


def is_survey(run):
    return run.get("workflow") == WORKFLOW


def _score(value):
    return (
        value
        if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 100
        else None
    )


def _distance(run, first, second):
    matrix = run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"]
    return float(np.linalg.norm(np.asarray(matrix) @ [first[k] - second[k] for k in ("x", "y")]))


def _tolerance(run):
    residual = run["pinned"]["xy"]["lenses"]["5x"]["fit"].get("max_px", 0)
    return max(2 * run["settings"]["centering_tolerance_px"], 3 * residual, 8)


def _candidate(run, observation, item, result, usable, index):
    preview = preview_coordinates(observation, item["anchor"], run["pinned"]["xy"])
    target = preview["target_rotations"]
    score = _score(item.get("confidence_score"))
    reason = (
        "image_unusable"
        if not usable
        else "inferred_rim_overlap"
        if item.get("visibility") == "inferred_rim_overlap"
        else "outside_stage_limits"
        if any(
            not run["context"]["limits"][axis][0]
            <= target[axis]
            <= run["context"]["limits"][axis][1]
            for axis in ("x", "y")
        )
        else "confidence_unavailable"
        if score is None
        else None
    )
    # Full feature correspondences remain in the image worker's saved result. The
    # search report needs only each area's best observed geometric evidence.
    match = {key: copy.deepcopy(value) for key, value in item.items() if key != "correspondences"}
    if "confidence_score" in match:
        match["confidence_score"] = score
    return {
        "id": f"{observation['id']}-{index}",
        "observation_id": observation["id"],
        "artifact": observation["artifact"],
        "width": observation["width"],
        "height": observation["height"],
        "captured_at": observation.get("captured_at"),
        "capture_position_rotations": copy.deepcopy(observation["position_rotations"]),
        "position_rotations": target,
        "pixel": item["anchor"],
        "confidence_score": score,
        "confidence_version": result.get("confidence_version"),
        "accepted": score is not None and score >= run["settings"]["confidence_threshold"],
        "eligible": reason is None,
        "eligibility_reason": reason,
        "status": result["status"],
        "error_px": math.dist(item["anchor"], preview["image_center_px"]),
        "match": match,
        "observations": 1,
    }


def record_view(runtime, observation, result=None, *, usable=False, purpose="capture"):
    """Keep every capture, including unscored views and final-return evidence."""
    run = runtime.run
    if not is_survey(run):
        return
    result = result or {"status": "not_matched", "candidates": []}
    rows = copy.deepcopy(run.get("observations", []))
    prior = next((row for row in rows if row["observation_id"] == observation["id"]), None)
    selected = run.get("selection")
    if selected and purpose in {"interior_route", "anchor_recheck"}:
        purpose = "best_return"
    scores = [_score(item.get("confidence_score")) for item in result.get("candidates", [])]
    value = {
        "observation_id": observation["id"],
        "artifact": observation["artifact"],
        "width": observation["width"],
        "height": observation["height"],
        "captured_at": observation.get("captured_at"),
        "position_rotations": copy.deepcopy(observation["position_rotations"]),
        "purpose": purpose,
        "usable": bool(usable),
        "match_status": result["status"],
        "confidence_score": max((score for score in scores if score is not None), default=None),
        "confidence_threshold": run["settings"]["confidence_threshold"],
        "confidence_version": result.get("confidence_version"),
        "candidate_ids": [],
    }
    retained = copy.deepcopy(run["candidates"])
    # A capture is first saved before inspection. Inspection replaces that row,
    # while repeated callers cannot count the same candidate twice.
    if not selected and (prior is None or prior["match_status"] == "not_matched"):
        for index, item in enumerate(result.get("candidates", [])):
            candidate = _candidate(run, observation, item, result, usable, index)
            duplicate = next(
                (
                    old
                    for old in retained
                    if _distance(run, old["position_rotations"], candidate["position_rotations"])
                    <= _tolerance(run)
                ),
                None,
            )
            if duplicate:
                count = duplicate.get("observations", 1) + 1
                score, previous = candidate["confidence_score"], duplicate["confidence_score"]
                preferred = candidate["eligible"] and not duplicate["eligible"]
                comparable = candidate["eligible"] == duplicate["eligible"]
                if preferred or (
                    comparable and score is not None and (previous is None or score > previous)
                ):
                    candidate["id"] = duplicate["id"]
                    duplicate.update(candidate)
                duplicate["observations"] = count
                value["candidate_ids"].append(duplicate["id"])
            else:
                retained.append(candidate)
                value["candidate_ids"].append(candidate["id"])
    elif prior:
        value["candidate_ids"] = prior["candidate_ids"]
    if prior:
        prior.update(value)
    else:
        rows.append(value)
    updates = {"observations": rows}
    if not selected:
        ranked = sorted(
            retained,
            key=lambda row: (
                -(row["confidence_score"] if row["confidence_score"] is not None else -1),
                row["id"],
            ),
        )
        updates.update(candidates=retained, top_candidates=copy.deepcopy(ranked[:5]))
    runtime.update(**updates)


def interrupted_selection(run):
    """Report partial return honestly without destroying a resumable checkpoint."""
    selection = run.get("selection")
    if not is_survey(run) or not selection or selection["status"].startswith("positioned_"):
        return
    selection["actual_rotations"] = copy.deepcopy(run["context"]["position"])
    selection["actual_position_status"] = "last_confirmed"
    selection["interruption"] = {"status": run["status"], "reason": run.get("reason")}
    run["result"] = {
        "status": "survey_best_unpositioned",
        "objective": "5x",
        "candidate_id": selection["candidate_id"],
        "target_rotations": selection["target_rotations"],
        "position_rotations": selection["actual_rotations"],
        "position_status": "last_confirmed",
        "survey_complete": True,
        "coverage_complete": False,
    }
    if run["status"] not in {"paused", "interrupted"}:
        selection["status"] = "unpositioned"


def _finish(runtime, status, reason, message):
    from .scan_runtime import SearchEnd

    selection = runtime.run.get("selection")
    result = {
        "status": status,
        "objective": "5x",
        "confidence_threshold": runtime.run["settings"]["confidence_threshold"],
        "confidence_version": runtime.run.get("confidence_version"),
        "survey_complete": True,
        "coverage_complete": False,
    }
    if selection:
        result.update(
            candidate_id=selection["candidate_id"],
            target_rotations=selection["target_rotations"],
            position_rotations=selection.get("actual_rotations"),
            position_status=selection.get("actual_position_status", "last_confirmed"),
            verification=selection.get("verification"),
        )
    runtime.update(result=result)
    raise SearchEnd("completed", reason, message)


def _verify(runtime, data):
    run = runtime.run
    observation, _, usable, result = data
    selection = copy.deepcopy(run["selection"])
    accepted = {id(candidate) for candidate in accepted_candidates(result)}
    comparisons = []
    for candidate in result.get("candidates", []) if usable else []:
        if candidate.get("visibility") == "inferred_rim_overlap":
            continue
        preview = preview_coordinates(observation, candidate["anchor"], run["pinned"]["xy"])
        if _distance(run, preview["target_rotations"], selection["target_rotations"]) <= _tolerance(
            run
        ):
            comparisons.append(
                (
                    math.dist(candidate["anchor"], preview["image_center_px"]),
                    candidate,
                    preview["target_rotations"],
                )
            )
    closest = min(comparisons, key=lambda row: row[0]) if comparisons else None
    actual = observation["position_rotations"]
    arrived = same_pose(runtime.check()[0], selection["target_rotations"])
    verified = bool(
        arrived
        and closest
        and id(closest[1]) in accepted
        and _score(closest[1].get("confidence_score")) is not None
        and closest[1]["confidence_score"] >= run["settings"]["confidence_threshold"]
        and closest[0] <= run["settings"]["centering_tolerance_px"]
    )
    selection.update(
        status="positioned_verified" if verified else "positioned_unconfirmed",
        actual_rotations=copy.deepcopy(actual),
        actual_position_status="fresh_capture",
        arrival_error_rotations={
            axis: actual[axis] - selection["target_rotations"][axis] for axis in ("x", "y")
        },
        arrival_within_tolerance=arrived,
        verification={
            "status": "verified" if verified else "unconfirmed",
            "observation_id": observation["id"],
            "artifact": observation["artifact"],
            "match_status": result["status"],
            "confidence_score": _score(closest[1].get("confidence_score")) if closest else None,
            "confidence_version": result.get("confidence_version"),
            "error_px": closest[0] if closest else None,
            "matched_position_rotations": closest[2] if closest else None,
        },
    )
    runtime.update(selection=selection)
    if not verified:
        runtime.warn(
            "best_candidate_unconfirmed",
            "The best candidate return ended, but fresh "
            "image evidence did not confirm centering. Inspect the image and actual position.",
            selection["verification"],
        )
    _finish(
        runtime,
        "survey_best_positioned" if verified else "survey_best_unconfirmed",
        "best_candidate_verified" if verified else "best_candidate_unconfirmed",
        "Survey finished. The highest-scoring eligible candidate was centered and checked."
        if verified
        else "Survey finished. The best candidate return was not confirmed. "
        "Ranked images and the measured final position are retained. Inspect them before moving.",
    )


def finish_survey(runtime):
    """Choose once. Later captures cannot reorder or replace the selected target."""
    from .scan_runtime import SearchEnd

    run = runtime.run
    selection = copy.deepcopy(run.get("selection"))
    if selection is None:
        if not run["coverage"].get("survey_complete"):
            raise ValueError("Candidate positioning requires a finished survey.")
        ranked = sorted(
            run["candidates"],
            key=lambda row: (
                -(row["confidence_score"] if row["confidence_score"] is not None else -1),
                row["id"],
            ),
        )
        best = next((row for row in ranked if row["eligible"] and row["accepted"]), None)
        if best is None:
            _finish(
                runtime,
                "survey_no_accepted_candidate" if ranked else "survey_no_candidate",
                "no_accepted_candidate" if ranked else "no_candidate",
                "Survey finished through the inferred edges. No eligible candidate met the "
                "saved threshold. Review the ranked images; target absence is not established.",
            )
        selection = {
            "candidate_id": best["id"],
            "candidate": copy.deepcopy(best),
            "status": "returning",
            "target_rotations": copy.deepcopy(best["position_rotations"]),
            "actual_rotations": copy.deepcopy(run["context"]["position"]),
            "verification": None,
        }
        runtime.update(selection=selection, top_candidates=copy.deepcopy(ranked[:5]))
    runtime.boundary()
    if selection["status"] == "returning":
        runtime.update(
            phase="returning_best",
            message="Returning through recorded views to the best candidate.",
        )
        runtime.navigation.route_to_observation(selection["candidate"]["observation_id"])
        selection.update(status="positioning", actual_rotations=coordinates(runtime.check()[0]))
        runtime.update(selection=copy.deepcopy(selection))
    data = None
    while selection["status"] == "positioning":
        runtime.boundary()
        target = selection["target_rotations"]
        if same_pose(runtime.check()[0], target):
            break
        leg = runtime.next_step(target)
        runtime.navigation.check_route_leg(selection, leg)
        runtime.update(
            phase="positioning_best",
            message="Moving in calibrated steps to the selected candidate.",
        )
        data = runtime.move_step(leg, purpose="best_position")
        selection["actual_rotations"] = copy.deepcopy(data[0]["position_rotations"])
        if leg.get("arrival_warning"):
            selection.setdefault("warned_targets", []).append(
                copy.deepcopy(leg["target_rotations"])
            )
        runtime.update(selection=copy.deepcopy(selection))
        if leg["reaches_target"] or same_pose(runtime.check()[0], target):
            break
        if not data[2]:
            raise SearchEnd(
                "paused",
                "best_return_image_unusable",
                "The return view is unusable. The selected candidate and rankings are retained.",
            )
    selection["status"] = "verifying"
    runtime.update(selection=selection)
    runtime.boundary()
    if data is None:
        data = runtime.image_tile(purpose="best_verification")
    _verify(runtime, data)
