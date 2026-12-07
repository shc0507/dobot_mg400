"""Retained image candidates and bounded, restart-aware 5x centering."""

import copy
import math

import numpy as np

from .coordinates import preview_coordinates
from .wizard import same_pose


def accepted_candidates(result):
    """Use scored acceptance, while keeping pre-confidence reports readable."""
    candidates = result.get("candidates", [])
    if "confidence_version" in result or any("accepted" in item for item in candidates):
        return [item for item in candidates if item.get("accepted") is True]
    # Old workers retained only candidates that passed their fixed acceptance checks.
    return candidates if result.get("status") in {"matched", "ambiguous"} else []


def _unconfirmed_message(result):
    scores = [
        item["confidence_score"]
        for item in result.get("candidates", [])
        if type(item.get("confidence_score")) in (int, float)
    ]
    threshold = result.get("confidence_threshold")
    if result.get("status") == "low_confidence" and scores and type(threshold) in (int, float):
        return (
            f"Best candidate confidence is {max(scores):.1f} / 100; this search requires "
            f"{threshold:g}. Centering paused. Inspect the latest image and match."
        )
    return "The candidate could not be confirmed. Inspect the latest image and match."


def mark_rim_candidates(result, visibility, *, preserve_match_status=False):
    """Retain evidence, but do not center an anchor on an inferred opaque side."""
    result = copy.deepcopy(result)
    accepted = {id(item) for item in accepted_candidates(result)}
    blocked = False
    for candidate in result.get("candidates", []):
        pixel = candidate["anchor"]
        for boundary in visibility.get("boundaries", []):
            normal = boundary["normal_px"]
            if boundary.get("polyline_px"):
                curve = np.array(boundary["polyline_px"])
                axis = 0 if normal[0] else 1
                if not curve[0, 1 - axis] <= pixel[1 - axis] <= curve[-1, 1 - axis]:
                    continue  # A partial arc must not be extrapolated.
                trace = np.interp(pixel[1 - axis], curve[:, 1 - axis], curve[:, axis])
                distance = (pixel[axis] - trace) * normal[axis]
            else:
                distance = np.dot(np.subtract(pixel, boundary["endpoints"][0]), normal)
            if distance >= 0:
                candidate["visibility"] = "inferred_rim_overlap"
                blocked = blocked or id(candidate) in accepted
                break
    if blocked and result.get("status") == "matched" and not preserve_match_status:
        result.update(
            status="unusable",
            message="The image candidate overlaps an inferred opaque rim. It was not followed.",
        )
    # Never turn an ambiguous multi-candidate result into a unique match by masking.
    return result


def retain_candidates(runtime, observation, result):
    from .scan_survey import is_survey

    if is_survey(runtime.run):
        # New surveys record every processed capture centrally, exactly once.
        return
    run = runtime.run
    retained = copy.deepcopy(run["candidates"])
    matrix = run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"]
    tolerance = (
        float(np.linalg.norm(np.linalg.inv(matrix), ord=2))
        * run["settings"]["centering_tolerance_px"]
    )
    for item in result.get("candidates", []):
        preview = preview_coordinates(observation, item["anchor"], run["pinned"]["xy"])
        value = {
            "id": f"{observation['id']}-{len(retained)}",
            "observation_id": observation["id"],
            "artifact": observation["artifact"],
            "pixel": item["anchor"],
            "position_rotations": preview["target_rotations"],
            "status": "low_confidence" if item.get("accepted") is False else result["status"],
            "error_px": math.dist(item["anchor"], preview["image_center_px"]),
            "match": item,
        }
        duplicate = next(
            (
                old
                for old in retained
                if math.dist(
                    [old["position_rotations"][key] for key in ("x", "y")],
                    [value["position_rotations"][key] for key in ("x", "y")],
                )
                <= tolerance
            ),
            None,
        )
        if duplicate:
            duplicate["observations"] = duplicate.get("observations", 1) + 1
            score = item.get("confidence_score")
            previous_score = duplicate.get("match", {}).get("confidence_score")
            if score is not None and (previous_score is None or score > previous_score):
                # This is a history representative, not the current verification result.
                # Replace its image and coordinates together; preserve its spatial ID.
                duplicate.update({**value, "id": duplicate["id"]})
        else:
            retained.append(value)
    runtime.update(candidates=retained)


def _same_candidate(run, continuation, target):
    """Check world position before accepting a newly centered repeated pattern."""
    matrix = np.asarray(run["pinned"]["xy"]["lenses"]["5x"]["fit"]["matrix_px_per_rotation"])
    origin = continuation["original_observation"]
    initial = continuation["original_rotations"]
    difference = matrix @ [target[key] - initial[key] for key in ("x", "y")]
    # This tolerance measures repeatability, not image centering or physical clearance.
    residual = run["pinned"]["xy"]["lenses"]["5x"]["fit"].get("max_px", 0)
    tolerance = min(
        max(3 * run["settings"]["centering_tolerance_px"], 3 * residual, 10),
        min(origin["width"], origin["height"]) * 0.1,
    )
    pixel = np.array([origin["width"] / 2, origin["height"] / 2]) - matrix @ [
        target[key] - origin["position_rotations"][key] for key in ("x", "y")
    ]
    return bool(
        np.linalg.norm(difference) <= tolerance
        and 0 <= pixel[0] < origin["width"]
        and 0 <= pixel[1] < origin["height"]
    )


def center_candidate(runtime, observation, visible, result):
    from .scan_runtime import SearchEnd

    run = runtime.run
    if run.get("centering_skipped_observation") == observation["id"]:
        return observation, visible, True, result
    continuation = copy.deepcopy(run.get("continuation"))
    if not continuation:
        accepted = accepted_candidates(result)
        if result.get("status") != "matched" or len(accepted) != 1:
            raise SearchEnd(
                "paused",
                "candidate_unconfirmed",
                _unconfirmed_message(result),
            )
        preview = preview_coordinates(observation, accepted[0]["anchor"], run["pinned"]["xy"])
        if runtime.navigation.candidate_blocked(preview["target_rotations"]):
            runtime.update(centering_skipped_observation=observation["id"])
            return observation, visible, True, result
        continuation = {
            "kind": "center",
            "corrections": 0,
            "segments": 0,
            "target_reached": False,
            "original_rotations": preview["target_rotations"],
            "original_observation": observation,
        }
        runtime.update(continuation=continuation)
    while True:
        runtime.boundary()
        accepted = accepted_candidates(result)
        if result.get("status") != "matched" or len(accepted) != 1:
            raise SearchEnd(
                "paused",
                "candidate_unconfirmed",
                _unconfirmed_message(result),
            )
        candidate = accepted[0]
        preview = preview_coordinates(observation, candidate["anchor"], run["pinned"]["xy"])
        if not _same_candidate(run, continuation, preview["target_rotations"]):
            raise SearchEnd(
                "paused",
                "candidate_changed",
                "The candidate position changed during verification. Inspect the match.",
            )
        error = math.dist(candidate["anchor"], preview["image_center_px"])
        freshly_checked = continuation.get("segments", 0) or continuation.get("stationary_check")
        if freshly_checked and error <= run["settings"]["centering_tolerance_px"]:
            runtime.update(
                result={
                    "status": "candidate_centered_5x",
                    "objective": "5x",
                    "observation_id": observation["id"],
                    "artifact": observation["artifact"],
                    "position_rotations": observation["position_rotations"],
                    "target_rotations": preview["target_rotations"],
                    "error_px": error,
                    "footprint": preview["image_footprint_rotations"],
                    "match": candidate,
                    **{
                        key: result[key]
                        for key in ("confidence_threshold", "confidence_version")
                        if key in result
                    },
                    "coverage_complete": False,
                },
                continuation=None,
            )
            raise SearchEnd(
                "completed",
                "candidate_centered",
                "A 5x image candidate was centered and checked in a fresh image. "
                "Higher-magnification refinement remains separate.",
            )
        if same_pose(runtime.check()[0], preview["target_rotations"]) or (
            error <= run["settings"]["centering_tolerance_px"]
        ):
            if continuation.get("stationary_check"):
                raise SearchEnd(
                    "paused",
                    "centering_resolution",
                    "The target is within native stage tolerance, but image alignment remains "
                    "outside its tolerance. Inspect calibration and positioning tolerance.",
                )
            continuation["stationary_check"] = True
            runtime.update(continuation=copy.deepcopy(continuation))
            observation, visible, usable, result = runtime.image_tile()
            retain_candidates(runtime, observation, result)
            if not usable:
                raise SearchEnd(
                    "paused",
                    "candidate_unconfirmed",
                    "The stationary verification image is not usable. Inspect the latest view.",
                )
            continue
        if continuation.get("target_reached") and continuation["corrections"] >= 3:
            raise SearchEnd(
                "paused",
                "centering_incomplete",
                "The candidate remains outside tolerance after 3 final corrections. "
                "Inspect calibration and backlash; start a new search after correction.",
            )
        advanced = copy.deepcopy(continuation)
        leg = runtime.next_step(preview["target_rotations"])
        if any(
            all(
                math.floor(previous[axis] * 4096 + 0.5)
                == math.floor(leg["target_rotations"][axis] * 4096 + 0.5)
                for axis in ("x", "y")
            )
            for previous in continuation.get("warned_targets", [])
        ):
            message = (
                "Centering would repeat a target whose measured arrival differed. "
                "The candidate remains uncentered; search continues with other views."
            )
            details = {
                "observation_id": observation["id"],
                "target_rotations": leg["target_rotations"],
                "actual_rotations": observation["position_rotations"],
                "error_px": error,
            }
            runtime.warn("centering_target_not_retried", message, details)
            runtime.update(
                continuation=None,
                centering_skipped_observation=observation["id"],
                centering_outcomes=[
                    *run.get("centering_outcomes", []),
                    {"status": "uncentered", **details},
                ],
            )
            return observation, visible, True, result
        observation, visible, usable, result = runtime.move_step(
            leg, continuation=advanced, purpose="centering"
        )
        continuation = copy.deepcopy(runtime.run["continuation"])
        retain_candidates(runtime, observation, result)
        if not usable:
            raise SearchEnd(
                "paused",
                "candidate_unconfirmed",
                "The centered view is not usable at the retained focus height. "
                "Inspect illumination, or start a new search after adjusting focus.",
            )
