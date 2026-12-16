"""Pinned calibration selections and evidence for image-only coordinate calculations."""

import copy
import math

from orchestrator.transfer_motion import AXES, coordinates, motors

from .calibration_profiles import calibration_compatibility, calibration_complete
from .microscope_reference import encoder_reference
from .offset_positions import current_bindings
from .registration import LENSES
from .stage_checks import reached


def selections(stores):
    return {
        "xy": {lens: stores["xy"].selected(lens) for lens in LENSES},
        "offset": stores["offset"].selected(),
    }


def selection_ids(selection):
    def identity(profile):
        return {"id": profile["id"], "revision": profile["revision"]} if profile else None

    return {
        "xy": {lens: identity(selection.get("xy", {}).get(lens)) for lens in LENSES},
        "offset": identity(selection.get("offset")),
    }


def evidence(observation):
    """Keep 1 compact geometry observation per lens; never present it as live position."""
    return {
        key: copy.deepcopy(observation[key])
        for key in (
            "id",
            "objective",
            "bindings",
            "position_rotations",
            "captured_at",
            "turret_encoder_reference",
        )
        if key in observation
    }


def _capture_compatibility(profile, bindings, *, automatic_search):
    """Only the saved XY conversion may come from a different turret profile."""
    result = calibration_compatibility(profile, bindings)
    if automatic_search and profile["kind"] == "xy" and profile.get("bindings"):
        saved = profile["bindings"]
        ignored = {
            key
            for key in ("turret_profile_id", "turret_profile_revision")
            if saved.get(key) and bindings.get(key)
        }
        result["mismatches"] = [key for key in result["mismatches"] if key not in ignored]
        result["compatible"] = not result["mismatches"]
    return result


def compatibility(
    profile, observation, stage, microscope, lens=None, latest=None, *, automatic_search=False
):
    if profile is None:
        return {"compatible": False, "mismatches": ["no_profile_selected"]}
    if profile.get("schema_version") in (4, 5) and profile.get("kind") == "offset":
        try:
            result = calibration_compatibility(
                profile, current_bindings(stage, microscope, coordinates(stage))
            )
            if not calibration_complete(profile):
                result["compatible"] = False
                result["mismatches"].append("calibration_incomplete")
            return result
        except ValueError as error:
            return {"compatible": False, "mismatches": [str(error)]}
    if observation is None:
        return {"compatible": False, "mismatches": ["fresh_capture_required"]}
    if lens and observation.get("objective") != lens:
        return {"compatible": False, "mismatches": ["capture_required_for_objective"]}
    bindings = {
        **copy.deepcopy(observation["bindings"]),
        "insert_rotations": coordinates(stage).get("insert"),
    }
    turret = microscope.get("turret_profile") or {}
    bindings.update(
        stage_instance=stage.get("instance"),
        stage_reference_revision=stage.get("reference_revision"),
        microscope_instance=microscope.get("instance"),
        camera_session=microscope.get("camera_session"),
        turret_profile_id=turret.get("id"),
        turret_profile_revision=turret.get("digest"),
    )
    # A later raw capture can reveal a geometry change in the shared camera session.
    if latest and latest["bindings"].get("camera_session") == bindings["camera_session"]:
        for key in ("width", "height", "camera_settings"):
            if key in latest["bindings"]:
                bindings[key] = copy.deepcopy(latest["bindings"][key])
    # A profile for a new setup cannot validate an image recorded in the old setup.
    changed_evidence = {
        key
        for key, value in observation["bindings"].items()
        if key != "insert_rotations" and bindings.get(key) != value
    }
    try:
        if observation.get("turret_encoder_reference") != encoder_reference(microscope):
            changed_evidence.add("turret_encoder_reference")
        result = _capture_compatibility(profile, bindings, automatic_search=automatic_search)
        # A change between capture and live readback still invalidates the image.
        result["mismatches"] = sorted(set(result["mismatches"]) | changed_evidence)
        result["compatible"] = not result["mismatches"]
        if not calibration_complete(profile, lens):
            result["compatible"] = False
            result["mismatches"].append("calibration_incomplete")
        result["observation_id"] = observation["id"]
        result["checked_at"] = observation["captured_at"]
        return result
    except ValueError as error:
        return {"compatible": False, "mismatches": [str(error)]}


def focus_evidence(stage, microscope):
    return {
        "position_rotations": coordinates(stage),
        "stage_instance": stage.get("instance"),
        "stage_reference_revision": stage.get("reference_revision"),
        "stage_stop_epoch": stage.get("stop_epoch"),
        "stage_last_command": copy.deepcopy(stage.get("last_command")),
        "microscope": {
            key: copy.deepcopy(microscope.get(key))
            for key in (
                "instance",
                "camera_session",
                "stop_epoch",
                "objective_id",
                "focus_position_pulses",
                "focus_zero_known",
                "focus_reference",
                "visual_focus",
                "motor_power",
                "autofocus_run",
                "last_command",
            )
        }
        | {"turret_encoder_reference": encoder_reference(microscope)},
        "completion": copy.deepcopy((microscope.get("last_result") or {}).get("focus_evidence")),
    }


def _focus_completed(saved, before, after):
    """Use native completion evidence when motor release clears the relative reference."""
    prior = saved["microscope"]
    position = prior.get("focus_position_pulses")
    if type(position) in (int, float) and math.isfinite(position):
        return True
    proof = saved.get("completion")
    run = prior.get("autofocus_run") or {}
    if (
        position is not None
        or run.get("phase") != "complete"
        or not isinstance(proof, dict)
        or type(proof.get("objective_id")) is not int
        or proof["objective_id"] != prior.get("objective_id")
        or proof != (before.get("last_result") or {}).get("focus_evidence")
    ):
        return False
    quality = proof.get("quality")
    if (
        not isinstance(quality, (list, tuple))
        or len(quality) != 2
        or not all(type(value) in (int, float) and math.isfinite(value) for value in quality)
    ):
        return False
    return all(
        "focus_position_pulses" in state
        and state["focus_position_pulses"] is None
        and state.get("focus_zero_known") is False
        and state.get("focus_reference") == "relative_command"
        and (state.get("visual_focus") or {}).get("phase") == "idle_released"
        and ((state.get("motor_power") or {}).get("focus") or {}).get("enabled") is False
        for state in (prior, before, after)
    )


def finish_record(observation, context, before, after):
    """Attach frozen selection data; only link focus with uninterrupted evidence."""
    context = context or {}
    observation["selection"] = copy.deepcopy(context.get("selection", {"xy": {}, "offset": None}))
    observation["selection_ids"] = selection_ids(observation["selection"])
    observation["calibration_status"] = {}
    binding = {
        **observation["bindings"],
        "insert_rotations": observation["position_rotations"]["insert"],
    }
    for kind, profile in (
        ("xy", observation["selection"]["xy"].get(observation["objective"])),
        ("offset", observation["selection"].get("offset")),
    ):
        observation["calibration_status"][kind] = (
            _capture_compatibility(profile, binding, automatic_search=bool(context.get("scan_id")))
            if profile
            else {"compatible": False, "mismatches": ["no_profile_selected"]}
        )
        ready = bool(
            profile
            and calibration_complete(profile, observation["objective"] if kind == "xy" else None)
        )
        observation["calibration_status"][kind]["ready"] = ready
        if profile and not ready:
            observation["calibration_status"][kind]["compatible"] = False
            observation["calibration_status"][kind]["mismatches"].append("calibration_incomplete")
    saved = context.get("focus_evidence")
    focus = {
        "status": "unverified",
        "verified": False,
        "source": "prior_operation",
        "prior_operation": copy.deepcopy(after.get("autofocus_run")),
        "message": "Focus was not checked for this capture.",
    }
    if saved:
        prior = saved["microscope"]
        run = prior.get("autofocus_run") or {}
        valid = run.get("verified") is True and _focus_completed(saved, before, after)
        valid = valid and all(
            isinstance(prior.get(key), str) and prior[key] for key in ("instance", "camera_session")
        )
        valid = (
            valid
            and type(prior.get("stop_epoch")) is int
            and type(prior.get("objective_id")) is int
        )
        command = prior.get("last_command") or {}
        valid = (
            valid
            and bool(command.get("id"))
            and command.get("action") == "autofocus"
            and command.get("result") == "ok"
        )
        valid = valid and run.get("objective_id") == prior.get("objective_id")
        keys = (
            "instance",
            "camera_session",
            "stop_epoch",
            "objective_id",
            "focus_position_pulses",
            "autofocus_run",
        )
        valid = valid and all(
            state.get(key) == prior.get(key) for state in (before, after) for key in keys
        )
        valid = valid and all(
            encoder_reference(state) == prior.get("turret_encoder_reference")
            for state in (before, after)
        )
        # A completed intermediate command (even a jog back to the same count) breaks continuity.
        valid = valid and before.get("last_command") == prior.get("last_command")
        stage = observation.get("stage_before") or {}
        valid = valid and isinstance(stage.get("instance"), str) and bool(stage["instance"])
        valid = (
            valid
            and type(stage.get("reference_revision")) is int
            and type(stage.get("stop_epoch")) is int
        )
        valid = (
            valid
            and bool(saved.get("stage_last_command"))
            and stage.get("last_command") == saved["stage_last_command"]
        )
        valid = valid and all(
            stage.get(key) == saved.get("stage_" + key)
            for key in ("instance", "reference_revision", "stop_epoch")
        )
        valid = (
            valid
            and bool(motors(stage))
            and all(
                reached(axis, saved["position_rotations"][AXES[name]])
                for name, axis in motors(stage).items()
            )
        )
        if valid:
            focus.update(
                status="verified",
                verified=True,
                source="autofocus_before_capture",
                message="Autofocus verified before capture. Recorded settings are unchanged.",
                evidence=copy.deepcopy(saved),
            )
    observation["focus"] = focus
    return observation
