"""Single operator-recorded positions for objective-offset calibration."""

import copy

from orchestrator.transfer_profiles import _fields, _text, _timestamp

from .profiles import _json_value
from .registration import LENSES, number, vector

BINDINGS = {
    "stage_instance",
    "stage_reference_revision",
    "microscope_instance",
    "camera_session",
    "turret_profile_id",
    "turret_profile_revision",
    "insert_rotations",
}
EDIT_FIELDS = ("edited_at", "original_position_rotations", "original_source")
REFERENCES = {"5x": "5x", "20x": "5x", "50x": "20x"}


def _position(value, axes=("x", "y", "insert")):
    _fields(value, axes, "Stage position")
    result = {key: number(item) for key, item in value.items()}
    if any(abs(item) > 1_000_000 for item in result.values()):
        raise ValueError("Encoder coordinates exceed the supported range.")
    return result


def validate_bindings(value):
    if not isinstance(value, dict) or not BINDINGS <= value.keys():
        raise ValueError("Lens offset positions need stage and microscope identities.")
    result = {key: copy.deepcopy(value[key]) for key in BINDINGS}
    for key in BINDINGS - {"stage_reference_revision", "insert_rotations"}:
        result[key] = _text(result[key], key, 256)
    revision = result["stage_reference_revision"]
    if type(revision) is not int or revision < 0:
        raise ValueError("Lens offset positions need a valid stage reference revision.")
    result["insert_rotations"] = number(result["insert_rotations"])
    return result


def current_bindings(stage, microscope, position):
    turret = microscope.get("turret_profile") or {}
    return validate_bindings(
        {
            "stage_instance": stage.get("instance"),
            "stage_reference_revision": stage.get("reference_revision"),
            "microscope_instance": microscope.get("instance"),
            "camera_session": microscope.get("camera_session"),
            "turret_profile_id": turret.get("id"),
            "turret_profile_revision": turret.get("digest"),
            "insert_rotations": position.get("insert"),
        }
    )


def validate_records(records):
    if not isinstance(records, dict) or set(records) - set(LENSES):
        raise ValueError("Record positions only for 5x, 20x, and 50x.")
    result = {}
    for lens, record in records.items():
        if not isinstance(record, dict):
            raise ValueError("Provide a measured lens position.")
        optional = tuple(key for key in ("centering",) if key in record)
        edited = record.get("source") == "operator_edit"
        _fields(
            record,
            ("recorded_at", "position_rotations", "bindings", "source")
            + optional
            + (EDIT_FIELDS if edited else ()),
            "Lens position",
        )
        if record["source"] not in ("operator_record", "legacy_pair", "operator_edit"):
            raise ValueError("Keep the recorded position source explicit.")
        original_source = record["original_source"] if edited else record["source"]
        if original_source not in ("operator_record", "legacy_pair"):
            raise ValueError("Keep the original recorded position source explicit.")
        if record["recorded_at"] is None:
            if original_source != "legacy_pair":
                raise ValueError("A new position needs its recording time.")
        else:
            _timestamp(record["recorded_at"])
        position = _position(record["position_rotations"])
        bindings = validate_bindings(record["bindings"])
        if position["insert"] != bindings["insert_rotations"]:
            raise ValueError("Keep recorded Insert coordinates and their binding consistent.")
        result[lens] = {
            "recorded_at": record["recorded_at"],
            "position_rotations": position,
            "bindings": bindings,
            "source": record["source"],
        }
        if edited:
            original = _position(record["original_position_rotations"])
            if original["insert"] != position["insert"]:
                raise ValueError("An X/Y edit must preserve the original Insert coordinate.")
            result[lens].update(
                edited_at=_timestamp(record["edited_at"]),
                original_position_rotations=original,
                original_source=original_source,
            )
        if "centering" in record:
            # This is the earlier rough move, not the final hand-adjusted pose.
            result[lens]["centering"] = _json_value(record["centering"])
    return result


def edit_record(record, position, edited_at):
    """Replace operator-entered X/Y values without replacing measured evidence."""
    result = copy.deepcopy(record)
    position = _position(position, ("x", "y"))
    if result["source"] != "operator_edit":
        result["original_position_rotations"] = copy.deepcopy(result["position_rotations"])
        result["original_source"] = result["source"]
    result["position_rotations"].update(position)
    result.update(source="operator_edit", edited_at=_timestamp(edited_at))
    return result


def records(profile):
    if profile.get("schema_version") in (4, 5):
        return copy.deepcopy(profile["positions"])
    try:
        bindings = validate_bindings(profile["bindings"])
    except (ValueError, TypeError):
        return {}
    candidates = {lens: [] for lens in LENSES}
    for lens, record in profile["lenses"].items():
        for pair in record.get("pairs", []):
            candidates["5x"].append(pair["base_5x_rotations"])
            candidates[lens].append(pair["lens_rotations"])
    result = {}
    for lens, positions in candidates.items():
        # Never present averaged historical coordinates as a measured position.
        if positions and all(position == positions[0] for position in positions):
            result[lens] = {
                "recorded_at": None,
                "position_rotations": {
                    "x": positions[0][0],
                    "y": positions[0][1],
                    "insert": bindings["insert_rotations"],
                },
                "bindings": copy.deepcopy(bindings),
                "source": "legacy_pair",
            }
    return result


def lens_results(positions, *, sequential=False):
    result = {}
    for lens in LENSES:
        reference = REFERENCES[lens] if sequential else "5x"
        base = positions.get(reference)
        position = positions.get(lens)
        ready = bool(base and position)
        offset = (
            [
                position["position_rotations"][axis] - base["position_rotations"][axis]
                for axis in ("x", "y")
            ]
            if ready
            else None
        )
        result[lens] = {
            "pairs": [],
            "fit": {
                **({"reference_objective": reference} if sequential else {}),
                "offset_rotations": offset,
                "repeatability_rms_rotations": None,
                "repeatability_max_rotations": None,
                "sample_count": int(position is not None),
                "ready": ready,
                "message": (
                    "Operator-edited position."
                    if ready and any(item["source"] == "operator_edit" for item in (base, position))
                    else "Position recorded."
                    if ready
                    else "Record the missing lens position."
                ),
            },
        }
    return result


def offset_between(profile, source, destination):
    """Return a signed lens change without changing the saved offset convention."""
    if source not in LENSES or destination not in LENSES:
        raise ValueError("Choose 5x, 20x, or 50x for lens-offset positioning.")
    if source == destination:
        return [0.0, 0.0]

    def value(lens):
        fit = profile["lenses"].get(lens, {}).get("fit") or {}
        if not fit.get("ready"):
            raise ValueError(f"The {lens} lens offset is not available.")
        if profile["schema_version"] == 5 and fit.get("reference_objective") != REFERENCES[lens]:
            raise ValueError("The saved lens offset has an unsupported reference objective.")
        return vector(fit.get("offset_rotations"))

    if profile["schema_version"] != 5:
        start = [0.0, 0.0] if source == "5x" else value(source)
        end = [0.0, 0.0] if destination == "5x" else value(destination)
        return [end[i] - start[i] for i in (0, 1)]
    start, end = LENSES.index(source), LENSES.index(destination)
    edges = [value(lens) for lens in LENSES[min(start, end) + 1 : max(start, end) + 1]]
    sign = 1 if end > start else -1
    return [sign * sum(edge[i] for edge in edges) for i in (0, 1)]


def lens_change(profile, source, destination):
    """Describe one signed correction in encoder rotations for the operator."""
    if source == destination:
        raise ValueError("Choose two different objectives for lens offset correction.")
    x, y = offset_between(profile, source, destination)
    return {
        "source_objective": source,
        "destination_objective": destination,
        "offset_rotations": {"x": x, "y": y},
    }


def sequential_progress(profile):
    """Expose sequential offsets while leaving historical profile fits unchanged."""
    result = {}
    for lens, reference in REFERENCES.items():
        fit = copy.deepcopy(profile["lenses"].get(lens, {}).get("fit") or {})
        fit["reference_objective"] = reference
        try:
            if not fit.get("ready"):
                raise ValueError("Record the missing lens position.")
            fit["offset_rotations"] = offset_between(profile, reference, lens)
        except ValueError as error:
            fit.update(ready=False, offset_rotations=None, message=str(error))
        if profile["schema_version"] != 5 and lens == "50x":
            # Historical repeatability was measured relative to 5x, not 20x.
            fit.update(repeatability_rms_rotations=None, repeatability_max_rotations=None)
        result[lens] = fit
    return result
