"""Validate a route against its latest measured image, not an older graph pose."""

import copy

from .scan_diagnostics import arrival_diagnostics
from .wizard import same_pose


def check_anchor(navigation):
    from .scan_candidates import accepted_candidates, center_candidate
    from .scan_runtime import SearchEnd
    from .scan_survey import is_survey

    runtime, run = navigation.runtime, navigation.run
    state = navigation.state()
    source = state["current"]
    historical = state["nodes"].get(source)
    accepted = state.get("anchor")
    if accepted is None:
        latest = run.get("latest_observation") or {}
        if state["observations"].get(latest.get("id")) == source and source is not None:
            accepted = {
                "observation_id": latest["id"],
                "position_rotations": copy.deepcopy(latest["position_rotations"]),
                "artifact": latest["artifact"],
                "node_id": source,
            }
        elif historical:
            accepted = copy.deepcopy(historical)
    # This check retains the run's position guard. A movement outside its native
    # tolerance, fault, identity or control change must not become anchor recovery.
    stage, _ = runtime.check(require_idle=True)
    details = {
        "historical_node_id": source,
        "accepted_observation_id": (accepted or {}).get("observation_id"),
        "stage_sequence": stage.get("seq"),
        "historical_comparison": arrival_diagnostics(stage, historical["position_rotations"])
        if historical
        else None,
        "accepted_comparison": arrival_diagnostics(stage, accepted["position_rotations"])
        if accepted
        else None,
    }
    if accepted and same_pose(stage, accepted["position_rotations"]):
        if historical and not same_pose(stage, historical["position_rotations"]):
            runtime.warn(
                "route_anchor_historical_difference",
                "Fresh readings match the accepted image position. "
                "The older graph pose is retained as history.",
                details,
            )
        state["anchor"] = accepted
        state["anchor_comparison"] = details
        runtime.update(navigation=state)
        return None
    runtime.warn(
        "route_anchor_recheck",
        "Checking a fresh image against the accepted measured position before routing.",
        details,
    )
    data = runtime.image_tile(purpose="anchor_recheck")
    observation, visible, usable, result = data
    if not usable:
        raise SearchEnd(
            "paused",
            "route_anchor_image_unusable",
            "The measured anchor image is unusable. Inspect illumination and focus.",
        )
    reference = accepted or historical
    if reference and not navigation.overlapping(reference["position_rotations"], observation):
        raise SearchEnd(
            "paused",
            "route_overlap_unverified",
            "The fresh anchor image does not overlap its accepted view. Inspect the position.",
        )
    state = navigation.state()
    state["anchor_comparison"] = {
        **details,
        "rechecked_observation_id": observation["id"],
        "rechecked_position_rotations": observation["position_rotations"],
    }
    runtime.update(navigation=state)
    runtime.warn(
        "route_anchor_rechecked",
        "A fresh measured image restored the local route anchor.",
        state["anchor_comparison"],
    )
    if is_survey(run):
        return data
    if result["status"] == "matched" and len(accepted_candidates(result)) == 1:
        centered = center_candidate(runtime, observation, visible, result)
        if centered is not None:
            return centered
    elif result["status"] == "ambiguous":
        raise SearchEnd(
            "paused",
            "ambiguous_match",
            "Several candidates remain in the anchor image. Inspect the match.",
        )
    return data
