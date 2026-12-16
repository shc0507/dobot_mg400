"""Match one prepared view and center once; never start a full-window scan."""

import copy
import math

from orchestrator.transfer_motion import coordinates

from .scan_refinement import marked_target
from .scan_survey import view_row

LEGACY_FALLBACK_MESSAGE = (
    "This saved current-view run used automatic full-window fallback and cannot resume. "
    "Select Full window search to start an explicit scan."
)


def legacy_fallback(run):
    alignment = (run or {}).get("alignment") or {}
    return bool(
        (run or {}).get("search_method") == "match_current_view"
        and (alignment.get("fallback_started") or alignment.get("phase") == "fallback")
    )


def target_matches(result):
    """Only geometric candidates with a finite marked point can drive centering."""
    candidates = []
    for item in result.get("candidates", []):
        anchor = item.get("anchor")
        if (
            isinstance(anchor, (list, tuple))
            and len(anchor) == 2
            and all(type(value) in (int, float) and math.isfinite(value) for value in anchor)
        ):
            candidates.append(item)
    return {**result, "candidates": candidates}


def _record(runtime, observation, result, kind):
    row = view_row(runtime.run, observation, target_matches(result))
    evidence = {
        **{
            key: copy.deepcopy(row[key])
            for key in (
                "observation_id",
                "artifact",
                "position_rotations",
                "match_status",
                "confidence_score",
                "confidence_threshold",
                "confidence_version",
            )
        },
        "kind": kind,
    }
    observations = [
        item
        for item in runtime.run["observations"]
        if (item.get("observation_id"), item.get("kind")) != (observation["id"], kind)
    ] + [evidence]
    runtime.update(observations=observations, views_used=len(observations))
    return row


def execute(runtime):
    """Durable phases ensure Resume cannot repeat a completed centering move."""
    from .scan_runtime import SearchEnd

    run = runtime.run
    if legacy_fallback(run):
        raise ValueError(LEGACY_FALLBACK_MESSAGE)

    def checkpoint(phase, **values):
        runtime.update(alignment={**run["alignment"], **values, "phase": phase})

    phase = run["alignment"]["phase"]
    if phase == "pending":
        observation = runtime.capture("capturing_current_view")
        checkpoint("captured", initial_observation=copy.deepcopy(observation))
        phase = "captured"
    if phase == "captured":
        observation = run["alignment"]["initial_observation"]
        result = runtime.match(observation)
        view = _record(runtime, observation, result, "initial_alignment")
        if view["confidence_score"] is None:
            runtime.update(
                alignment={
                    **run["alignment"],
                    "phase": "no_match",
                    "initial_view": view,
                    "fallback_started": False,
                },
                candidates=[],
                top_candidates=[],
                winning_view=None,
                selection=None,
                result={
                    "status": "current_view_no_match",
                    "survey_complete": False,
                    "objective": runtime.objective,
                    "match_status": result["status"],
                    "confidence_threshold": run["settings"]["confidence_threshold"],
                    "optical_alignment_verified": False,
                },
            )
            phase = "no_match"
        else:
            centering = marked_target(run, view)
            runtime.update(
                alignment={**run["alignment"], "phase": "centering", "initial_view": view},
                candidates=[view],
                top_candidates=[copy.deepcopy(view)],
                winning_view={**view, "footprint_rotations": copy.deepcopy(view["footprint"])},
                selection={
                    "status": "returning",
                    "observation_id": observation["id"],
                    "target_rotations": copy.deepcopy(centering["target_rotations"]),
                    "centering": centering,
                    "confidence_score": view["confidence_score"],
                },
            )
            phase = "centering"
    if phase == "no_match":
        raise SearchEnd(
            "completed",
            "current_view_no_match",
            "No usable match in the current view. No movement was sent. "
            "Select Full window search to scan the saved window.",
        )
    if phase == "centering":
        runtime.move(run["selection"]["target_rotations"], purpose="alignment_target")
        stage, _ = runtime.check(require_idle=True)
        runtime.update(
            selection={
                **run["selection"],
                "status": "positioned",
                "completion_basis": "stage_handler",
                "actual_rotations": coordinates(stage),
            },
            alignment={**run["alignment"], "phase": "review"},
        )
        phase = "review"
    if phase == "review":
        observation = runtime.capture("capturing_alignment_review")
        checkpoint("review_captured", review={"observation": copy.deepcopy(observation)})
        phase = "review_captured"
    if phase == "review_captured":
        observation = run["alignment"]["review"]["observation"]
        result = runtime.match(observation)
        view = _record(runtime, observation, result, "alignment_review")
        anchor = view["match"].get("anchor") if view["confidence_score"] is not None else None
        error = (
            [
                float(anchor[0] - observation["width"] / 2),
                float(anchor[1] - observation["height"] / 2),
            ]
            if anchor is not None
            else None
        )
        runtime.update(
            alignment={
                **run["alignment"],
                "phase": "completed",
                "review": {
                    "observation": copy.deepcopy(observation),
                    "match": result,
                    "center_error_px": error,
                },
            },
            result={
                "status": "current_view_aligned",
                "completion_basis": "stage_handler",
                "survey_complete": False,
                "objective": runtime.objective,
                "winning_view": run["winning_view"],
                "position_rotations": observation["position_rotations"],
                "confidence_threshold": run["settings"]["confidence_threshold"],
                "center_error_px": error,
                "optical_alignment_verified": False,
            },
        )
        phase = "completed"
    if phase != "completed":
        raise ValueError("The saved alignment phase is invalid. Start a new search.")
    raise SearchEnd(
        "completed",
        "current_view_aligned",
        "One centering move completed. Review the new image; no further correction was sent.",
    )
