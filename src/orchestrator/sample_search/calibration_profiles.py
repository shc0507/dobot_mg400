"""Separate editable XY and objective-offset calibration profiles."""

import copy
import json
from datetime import date
from uuid import uuid4

import numpy as np

from orchestrator.transfer_profiles import _fields, _identifier, _text, _timestamp

from . import offset_positions
from .calibration import INSERT_TOLERANCE, fit_points, validate_points
from .paired_calibration import METHOD, fit_pairs, validate_paired_points
from .profiles import (
    CALIBRATION_SESSION_FIELDS,
    MAX_PROFILE_BYTES,
    REQUIRED_BINDINGS,
    RegistrationProfileStore,
    _json_value,
    _lens,
    _now,
    binding_compatibility,
    validate_bindings,
    validate_profile,
)
from .registration import LENSES, fit_offsets, number, vector

FORMAT = "sample-search.calibration-profile"
KINDS = ("xy", "offset")


def _kind(kind):
    if kind not in KINDS:
        raise ValueError("Choose XY calibration or lens offsets.")
    return kind


def new_calibration(kind, name=None, bindings=None, objective="5x", method="affine_least_squares"):
    kind = _kind(kind)
    today = date.today().isoformat()
    if kind == "xy" and objective not in LENSES:
        raise ValueError("Choose 5x, 20x, or 50x for the XY profile.")
    if method not in (METHOD, "affine_least_squares"):
        raise ValueError("Unsupported XY calibration method.")
    version = (3 if method == METHOD else 2) if kind == "xy" else 5
    label = f"XY Calibration {objective}" if kind == "xy" else "Lens Offsets"
    return validate_calibration(
        {
            "format": FORMAT,
            "schema_version": version,
            **({"method": METHOD} if version == 3 else {}),
            **({"objective": objective} if kind == "xy" else {}),
            "kind": kind,
            "id": str(uuid4()),
            "revision": str(uuid4()),
            "name": name if name is not None else f"{label} {today}",
            "created_at": _now(),
            "updated_at": _now(),
            "bindings": bindings,
            "lenses": {},
            **({"positions": {}} if kind == "offset" else {}),
        }
    )


def _legacy_fit(record, lens):
    record = _lens(record, lens)
    fit, verified = record["fit"], record["verification"]
    matrix = fit["matrix_px_per_rotation"]
    ready = fit["condition"] <= 100
    warning = ready and max(fit["max_px"], verified["max_px"]) > 2
    return {
        "matrix_px_per_rotation": matrix,
        "matrix_rotations_per_px": np.linalg.inv(matrix).tolist(),
        "origin_rotations": None,
        "origin_pixel": None,
        "rms_px": fit["rms_px"],
        "max_px": fit["max_px"],
        "condition": fit["condition"],
        "sample_count": len(fit["observations"]),
        "ready": ready,
        "severity": "warning" if warning else "success" if ready else "error",
        "message": "Imported legacy mapping; absolute landmark observations are unavailable.",
        "error_code": "residual_too_large"
        if warning
        else None
        if ready
        else "legacy_mapping_failed",
        "error_type": "Calibration variation"
        if warning
        else None
        if ready
        else "Previous mapping failed its quality checks",
        "mitigation": None
        if ready and not warning
        else (
            "Review the previous calibration. Create a new 4-point profile "
            "to replace its mapping if needed."
        ),
        "residuals_px": [],
    }


def _offset_fit(pairs, lens):
    if not isinstance(pairs, list) or len(pairs) > 128:
        raise ValueError("Record at most 128 offset pairs.")
    clean = []
    for pair in pairs:
        keys = ("base_5x_rotations", "lens_rotations")
        has_centering = isinstance(pair, dict) and "centering" in pair
        _fields(pair, keys + (("centering",) if has_centering else ()), "Offset pair")
        item = {key: vector(pair[key]) for key in keys}
        if any(abs(v) > 1_000_000 for values in item.values() for v in values):
            raise ValueError("Encoder coordinates exceed the supported range.")
        if "centering" in pair:
            _fields(pair["centering"], ("base_5x", "lens"), "Offset centering evidence")
            item["centering"] = _json_value(pair["centering"])
            for role, expected_lens, position in (
                ("base_5x", "5x", item["base_5x_rotations"]),
                ("lens", lens, item["lens_rotations"]),
            ):
                evidence = item["centering"][role]
                if (
                    not isinstance(evidence, dict)
                    or evidence.get("objective") != expected_lens
                    or evidence.get("centering_assumed") is not True
                    or evidence.get("visually_verified") is not False
                ):
                    raise ValueError("Keep the objective and assumed-centering evidence explicit.")
                measured = evidence.get("measured_position_rotations", {})
                if not isinstance(measured, dict):
                    raise ValueError("Offset centering evidence needs measured stage coordinates.")
                if vector([measured.get(axis) for axis in ("x", "y")]) != position:
                    raise ValueError("Offset pairs must retain the measured centering positions.")
        clean.append(item)
    if lens == "5x" and clean:
        raise ValueError("The 5x reference offset is zero and does not use pairs.")
    fit = {
        "offset_rotations": [0.0, 0.0] if lens == "5x" else None,
        "repeatability_rms_rotations": None,
        "repeatability_max_rotations": None,
        "sample_count": len(clean),
        "ready": lens == "5x",
        "message": "5x reference offset." if lens == "5x" else "Record the lens position.",
    }
    if len(clean) == 1:
        fit["offset_rotations"] = [
            clean[0]["lens_rotations"][i] - clean[0]["base_5x_rotations"][i] for i in (0, 1)
        ]
        fit.update(ready=True, message="Recorded lens offset.")
    if len(clean) >= 2:
        result = fit_offsets(
            [{key: pair[key] for key in ("base_5x_rotations", "lens_rotations")} for pair in clean]
        )
        fit.update({key: value for key, value in result.items() if key != "pairs"})
        fit.update(
            ready=True,
            message="Repeated offset trials recorded; review the measured repeatability.",
        )
    return clean, fit


def validate_calibration(value):
    v2 = isinstance(value, dict) and value.get("schema_version") in (2, 3)
    paired = isinstance(value, dict) and value.get("schema_version") == 3
    positioned = isinstance(value, dict) and value.get("schema_version") in (4, 5)
    _fields(
        value,
        (
            "format",
            "schema_version",
            "kind",
            "id",
            "revision",
            "name",
            "created_at",
            "updated_at",
            "bindings",
            "lenses",
        )
        + (("objective",) if v2 else ())
        + (("method",) if paired else ())
        + (("positions",) if positioned else ())
        + (("legacy_profile",) if positioned and "legacy_profile" in value else ()),
        "Calibration profile",
    )
    if (
        value["format"] != FORMAT
        or type(value["schema_version"]) is not int
        or value["schema_version"] not in (1, 2, 3, 4, 5)
        or (paired and value["method"] != METHOD)
        or (v2 and value["kind"] != "xy")
        or (positioned and value["kind"] != "offset")
    ):
        raise ValueError("Unsupported calibration profile format or version.")
    result = copy.deepcopy(value)
    kind = _kind(result["kind"])
    for key in ("id", "revision"):
        result[key] = _identifier(result[key])
    result["name"] = _text(result["name"], "Calibration name", 120)
    for key in ("created_at", "updated_at"):
        _timestamp(result[key])
    if result["bindings"] is not None:
        result["bindings"] = (
            offset_positions.validate_bindings(result["bindings"])
            if positioned
            else validate_bindings(result["bindings"])
        )
        if "insert_rotations" in result["bindings"]:
            result["bindings"]["insert_rotations"] = number(result["bindings"]["insert_rotations"])
    if not isinstance(result["lenses"], dict) or set(result["lenses"]) - set(LENSES):
        raise ValueError("Calibration supports 5x, 20x, and 50x objectives.")
    if v2 and (result["objective"] not in LENSES or set(result["lenses"]) - {result["objective"]}):
        raise ValueError("An XY profile contains only its selected objective.")
    if positioned:
        result["positions"] = offset_positions.validate_records(result["positions"])
        if result["positions"] and result["bindings"] is None:
            raise ValueError("Recorded positions need stage and microscope bindings.")
        if "legacy_profile" in result:
            old = result["legacy_profile"]
            if (
                not isinstance(old, dict)
                or old.get("schema_version")
                not in ((1, 4) if result["schema_version"] == 5 else (1,))
                or old.get("kind") != "offset"
            ):
                raise ValueError("Keep the earlier offset profile unchanged as evidence.")
            result["legacy_profile"] = validate_calibration(old)
        result["lenses"] = offset_positions.lens_results(
            result["positions"], sequential=result["schema_version"] == 5
        )
        return result
    has_data = False
    for lens, record in result["lenses"].items():
        if kind == "xy":
            legacy = isinstance(record, dict) and "legacy_registration" in record
            _fields(
                record, ("points", "fit") + (("legacy_registration",) if legacy else ()), "XY lens"
            )
            if paired and legacy:
                raise ValueError("A paired profile cannot contain an earlier affine mapping.")
            points = (
                validate_paired_points(record["points"])
                if paired
                else validate_points(record["points"])
            )
            fit = (
                (fit_pairs(points) if paired else fit_points(points))
                if record["fit"] is not None
                else None
            )
            if legacy:
                old_fit = _legacy_fit(record["legacy_registration"], lens)
                if not points and record["fit"] is not None:
                    fit = old_fit
            if points and result["bindings"] is not None:
                if any(
                    p[key] != result["bindings"][key] for p in points for key in ("width", "height")
                ):
                    raise ValueError("Point dimensions differ from the calibration bindings.")
                fixed_insert = result["bindings"].get("insert_rotations")
                if fixed_insert is not None and any(
                    abs(p["position_rotations"]["insert"] - fixed_insert) > INSERT_TOLERANCE
                    for p in points
                ):
                    raise ValueError("Insert differs from the saved calibration binding.")
            has_data |= bool(points) or legacy
            record["points"] = points
        else:
            _fields(record, ("pairs", "fit"), "Offset lens")
            record["pairs"], fit = _offset_fit(record["pairs"], lens)
            has_data |= bool(record["pairs"])
        if record["fit"] is None:
            if kind != "xy" or not v2:
                raise ValueError("Previous calibration profiles require fit diagnostics.")
        else:
            # Old files lack the new explanatory fields. Recompute all numeric results.
            extra = {"error_code", "error_type", "mitigation", "residuals_px", "severity"}
            required = set(fit) - (extra if not v2 else {"severity"} if not paired else set())
            if not isinstance(record["fit"], dict) or not required <= set(record["fit"]) <= set(
                fit
            ):
                raise ValueError("Calibration diagnostics contain missing or unknown fields.")
            _json_value(record["fit"])
        record["fit"] = fit
    if has_data and result["bindings"] is None:
        raise ValueError("Measured calibration data needs camera and stage bindings.")
    return result


def set_points(profile, lens, points):
    result = validate_calibration(profile)
    if result["kind"] != "xy" or lens not in LENSES:
        raise ValueError("Choose a supported objective in an XY calibration.")
    if result.get("objective") != lens:
        raise ValueError("Choose the objective assigned to this XY profile.")
    clean = (
        validate_paired_points(points) if result["schema_version"] == 3 else validate_points(points)
    )
    record = {"points": clean, "fit": None}
    result["lenses"][lens] = record
    result["updated_at"] = _now()
    return validate_calibration(result)


def calculate_profile(profile, lens):
    """Explicitly calculate a fit; point collection alone never marks a draft ready."""
    result = validate_calibration(profile)
    if result["kind"] != "xy" or result.get("objective") != lens:
        raise ValueError("Choose the objective assigned to this XY profile.")
    record = result["lenses"].setdefault(lens, {"points": [], "fit": None})
    if record.get("legacy_registration") and not record["points"]:
        raise ValueError(
            "This imported mapping has no absolute points. "
            "Record at least 4 new points before recalibrating."
        )
    record["fit"] = (
        fit_pairs(record["points"])
        if result["schema_version"] == 3
        else fit_points(record["points"])
    )
    result["updated_at"] = _now()
    return validate_calibration(result)


def separate_objective(profile, objective):
    """Read an old combined profile as a new single-lens draft; never overwrite it."""
    profile = validate_calibration(profile)
    if profile["kind"] != "xy" or objective not in LENSES:
        raise ValueError("Choose 5x, 20x, or 50x for the XY profile.")
    if profile.get("objective"):
        if profile["objective"] != objective:
            raise ValueError("This XY profile belongs to a different objective.")
        return profile
    result = new_calibration(
        "xy",
        f"{profile['name'][:110]} {objective}",
        profile["bindings"],
        objective,
        method="affine_least_squares",
    )
    if objective in profile["lenses"]:
        result["lenses"][objective] = copy.deepcopy(profile["lenses"][objective])
    return validate_calibration(result)


def set_offset_pairs(profile, lens, pairs):
    result = validate_calibration(profile)
    if result["schema_version"] in (4, 5):
        raise ValueError("Update the lens position instead of adding offset pairs.")
    if result["kind"] != "offset" or lens not in LENSES:
        raise ValueError("Choose a supported objective in a lens-offset calibration.")
    clean, fit = _offset_fit(pairs, lens)
    result["lenses"][lens] = {"pairs": clean, "fit": fit}
    result["updated_at"] = _now()
    return validate_calibration(result)


def set_offset_position(profile, lens, record, bindings=None):
    result = validate_calibration(profile)
    if result["kind"] != "offset" or lens not in LENSES:
        raise ValueError("Choose 5x, 20x, or 50x for the recorded position.")
    if result["schema_version"] != 5:
        old = copy.deepcopy(result)
        result.update(schema_version=5, positions=offset_positions.records(old), legacy_profile=old)
        result["bindings"] = offset_positions.validate_bindings(bindings or old["bindings"])
    if record is None:
        result["positions"].pop(lens, None)
    else:
        result["positions"][lens] = copy.deepcopy(record)
        if result["bindings"] is None:
            result["bindings"] = copy.deepcopy(record["bindings"])
    result["updated_at"] = _now()
    return validate_calibration(result)


def edit_offset_position(profile, lens, position):
    result = validate_calibration(profile)
    if result["kind"] != "offset" or lens not in LENSES:
        raise ValueError("Choose 5x, 20x, or 50x for the recorded position.")
    record = offset_positions.records(result).get(lens)
    if record is None:
        raise ValueError("Record this lens position before editing its X/Y values.")
    return set_offset_position(result, lens, offset_positions.edit_record(record, position, _now()))


def edit_offset_value(profile, lens, offset):
    """Apply a relative offset through the existing recorded-position editor."""
    result = validate_calibration(profile)
    if result["kind"] != "offset" or lens not in ("20x", "50x"):
        raise ValueError("Edit the 20x or 50x offset. The 5x offset is the zero reference.")
    values = vector(offset)
    reference = offset_positions.REFERENCES[lens]
    base = offset_positions.records(result).get(reference)
    if base is None:
        raise ValueError(f"Record the {reference} position before editing this offset.")
    position = {
        axis: base["position_rotations"][axis] + value
        for axis, value in zip(("x", "y"), values, strict=True)
    }
    return edit_offset_position(result, lens, position)


def calibration_complete(profile, objective=None):
    profile = validate_calibration(profile)
    if profile["schema_version"] in (4, 5):
        return bool(profile["bindings"]) and set(profile["positions"]) == set(LENSES)
    required = ("20x", "50x")
    if profile["kind"] == "xy":
        lens = objective or profile.get("objective")
        if lens and (lens not in LENSES or profile.get("objective", lens) != lens):
            return False
        required = (lens,) if lens else LENSES
    return (
        bool(profile["bindings"])
        and all(
            profile["bindings"].get(key) is not None
            for key in REQUIRED_BINDINGS - CALIBRATION_SESSION_FIELDS
        )
        and all(
            (profile["lenses"].get(lens, {}).get("fit") or {}).get("ready", False)
            for lens in required
        )
    )


def calibration_compatibility(profile, bindings, *, allow_stage_reuse=True):
    profile = validate_calibration(profile)
    saved = profile["bindings"]
    if saved is None or bindings is None:
        return {"compatible": False, "mismatches": ["bindings"]}
    current = (
        offset_positions.validate_bindings(bindings)
        if profile["schema_version"] in (4, 5)
        else validate_bindings(bindings)
    )
    return binding_compatibility(saved, current, allow_stage_reuse=allow_stage_reuse)


def without_turret_profile(result, profile, bindings):
    """Ignore which turret calibration was active when a profile was saved.

    XY conversions and lens offsets stay valid after a new turret calibration. Missing
    identities stay mismatches, and all other bindings keep their checks.
    """
    saved = profile.get("bindings") or {}
    ignored = {
        key
        for key in ("turret_profile_id", "turret_profile_revision")
        if saved.get(key) and bindings.get(key)
    }
    mismatches = [key for key in result["mismatches"] if key not in ignored]
    return {**result, "mismatches": mismatches, "compatible": not mismatches}


def offset_compatibility(profile, bindings):
    """Check whether saved lens offsets can move the stage in the current setup."""
    return without_turret_profile(calibration_compatibility(profile, bindings), profile, bindings)


def import_legacy(profile, kind, objective="5x"):
    old = validate_profile(profile)
    result = new_calibration(
        kind,
        old["name"],
        old["bindings"] if kind == "xy" else None,
        objective,
        method="affine_least_squares",
    )
    if kind == "offset":
        # Preserve the original image bindings while retaining historical pairs.
        result.update(schema_version=1, bindings=copy.deepcopy(old["bindings"]), lenses={})
        result.pop("positions")
    for lens, record in old["lenses"].items():
        if kind == "xy":
            if lens != objective:
                continue
            result["lenses"][lens] = {
                "points": [],
                "fit": _legacy_fit(record, lens),
                "legacy_registration": copy.deepcopy(record),
            }
        else:
            result = set_offset_pairs(result, lens, record["offsets"]["pairs"])
    return validate_calibration(result)


class CalibrationProfileStore(RegistrationProfileStore):
    """Atomic edits retain IDs and refuse stale revisions; uploads create copies."""

    def __init__(self, root, kind):
        super().__init__(root)
        self.kind = _kind(kind)

    def load(self, identifier):
        try:
            return super().load(identifier)
        except FileNotFoundError as error:
            raise ValueError("The calibration profile no longer exists.") from error

    def _parse(self, payload):
        if not isinstance(payload, bytes) or not 0 < len(payload) <= MAX_PROFILE_BYTES:
            raise ValueError("Upload a calibration JSON file of at most 256 KiB.")

        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Duplicate JSON fields are not supported.")
                result[key] = value
            return result

        try:
            result = validate_calibration(
                json.loads(payload.decode("utf-8-sig"), object_pairs_hook=unique)
            )
        except (UnicodeError, RecursionError) as error:
            raise ValueError("Upload valid UTF-8 calibration JSON.") from error
        if result["kind"] != self.kind:
            raise ValueError("This profile belongs to the other calibration type.")
        return result

    def save(self, profile, expected_revision=None, as_new=False):
        with self.lock:
            candidate = validate_calibration(profile)
            if candidate["kind"] != self.kind:
                raise ValueError("This profile belongs to the other calibration type.")
            if type(as_new) is not bool:
                raise ValueError("Save-as-new must be a boolean.")
            if expected_revision is not None:
                expected_revision = _identifier(expected_revision)
            path = self.root / "profiles" / (candidate["id"] + ".json")
            if as_new:
                candidate.update(id=str(uuid4()), created_at=_now())
            elif path.exists() or path.is_symlink():
                current = self.load(candidate["id"])
                if current["revision"] != (expected_revision or candidate["revision"]):
                    raise ValueError(
                        "Calibration changed since it was loaded. Reload before saving."
                    )
                candidate["created_at"] = current["created_at"]
            elif expected_revision is not None:
                raise ValueError(
                    "The calibration was deleted or its expected revision is unavailable."
                )
            candidate.update(revision=str(uuid4()), updated_at=_now())
            self._write(self.root / "profiles" / (candidate["id"] + ".json"), candidate)
            return candidate

    def upload(self, payload, objective="5x"):
        profile = self._parse(payload)
        if self.kind == "xy":
            profile = separate_objective(profile, objective)
        return self.save(profile, as_new=True)

    def selections(self):
        """Read new per-lens selection or the previous shared selection without migration."""
        with self.lock:
            try:
                with (self.root / "selection.json").open("rb") as stream:
                    raw = stream.read(1025)
                if len(raw) > 1024:
                    raise ValueError("The saved calibration selection is invalid.")
                value = json.loads(raw)
            except FileNotFoundError:
                return dict.fromkeys(LENSES)
            if isinstance(value, dict) and "profile_id" in value:
                _fields(value, ("profile_id",), "Previous calibration selection")
                identifier = _identifier(value["profile_id"]) if value["profile_id"] else None
                if identifier is None:
                    return dict.fromkeys(LENSES)
                profile = self.load(identifier)
                return {
                    lens: identifier if calibration_complete(profile, lens) else None
                    for lens in LENSES
                }
            _fields(value, ("profile_ids",), "Calibration selections")
            _fields(value["profile_ids"], LENSES, "Objective selections")
            return {
                lens: _identifier(identifier) if identifier is not None else None
                for lens, identifier in value["profile_ids"].items()
            }

    def selection(self, objective="5x"):
        if self.kind != "xy":
            return super().selection()
        if objective not in LENSES:
            raise ValueError("Choose 5x, 20x, or 50x for the XY profile.")
        return self.selections()[objective]

    def selected(self, objective="5x"):
        with self.lock:
            identifier = self.selection(objective)
            return self.load(identifier) if identifier else None

    def select(self, identifier, objective="5x"):
        with self.lock:
            if self.kind != "xy":
                if identifier is None:
                    self._write(self.root / "selection.json", {"profile_id": None})
                    return None
                return super().select(identifier)
            if objective not in LENSES:
                raise ValueError("Choose 5x, 20x, or 50x for the XY profile.")
            profile = self.load(identifier) if identifier is not None else None
            if profile and not calibration_complete(profile, objective):
                raise ValueError(
                    "Select a calibrated profile for this objective. Complete the capture pairs, "
                    "select Calibrate, then save a usable result."
                )
            selected = self.selections()
            selected[objective] = profile["id"] if profile else None
            self._write(self.root / "selection.json", {"profile_ids": selected})
            return profile

    def delete(self, identifier):
        if self.kind != "xy":
            return super().delete(identifier)
        with self.lock:
            profile = self.load(identifier)
            previous = self.selections()
            selected = {
                lens: None if value == profile["id"] else value for lens, value in previous.items()
            }
            if selected != previous:
                self._write(self.root / "selection.json", {"profile_ids": selected})
            try:
                (self.root / "profiles" / (profile["id"] + ".json")).unlink()
            except OSError:
                if selected != previous:
                    self._write(self.root / "selection.json", {"profile_ids": previous})
                raise

    def list(self, *, include_changes=False):
        with self.lock:
            result = []
            for path in (self.root / "profiles").glob("*.json"):
                try:
                    profile = self.load(path.stem)
                except (ValueError, OSError):
                    continue
                result.append(
                    {key: profile[key] for key in ("id", "revision", "kind", "name", "updated_at")}
                    | {
                        "complete": calibration_complete(profile),
                        "lenses": list(profile["lenses"]),
                        "objective": profile.get("objective"),
                        "schema_version": profile["schema_version"],
                        "method": profile.get(
                            "method",
                            "affine_least_squares"
                            if profile["kind"] == "xy"
                            else "objective_offsets",
                        ),
                        "combined": profile["kind"] == "xy" and profile["schema_version"] == 1,
                        "complete_by_objective": {
                            lens: calibration_complete(profile, lens) for lens in LENSES
                        }
                        if profile["kind"] == "xy"
                        else {},
                    }
                )
                if include_changes and self.kind == "offset":
                    result[-1]["changes"] = (
                        [
                            offset_positions.lens_change(profile, source, destination)
                            for source in LENSES
                            for destination in LENSES
                            if source != destination
                        ]
                        if result[-1]["complete"]
                        else []
                    )
            return sorted(result, key=lambda profile: profile["updated_at"], reverse=True)
