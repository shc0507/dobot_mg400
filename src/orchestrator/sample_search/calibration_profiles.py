"""Separate editable XY and objective-offset calibration profiles."""

import copy
import json
from datetime import date
from uuid import uuid4

import numpy as np

from orchestrator.transfer_profiles import _fields, _identifier, _text, _timestamp

from .calibration import INSERT_TOLERANCE, fit_points, validate_points
from .profiles import (
    MAX_PROFILE_BYTES,
    REQUIRED_BINDINGS,
    RegistrationProfileStore,
    _json_value,
    _lens,
    _now,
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


def new_calibration(kind, name=None, bindings=None):
    kind = _kind(kind)
    today = date.today().isoformat()
    label = "XY Calibration" if kind == "xy" else "Lens Offsets"
    return validate_calibration(
        {
            "format": FORMAT,
            "schema_version": 1,
            "kind": kind,
            "id": str(uuid4()),
            "revision": str(uuid4()),
            "name": name if name is not None else f"{label} {today}",
            "created_at": _now(),
            "updated_at": _now(),
            "bindings": bindings,
            "lenses": {},
        }
    )


def _legacy_fit(record, lens):
    record = _lens(record, lens)
    fit, verified = record["fit"], record["verification"]
    matrix = fit["matrix_px_per_rotation"]
    ready = fit["condition"] <= 100 and max(fit["max_px"], verified["max_px"]) <= 2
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
        "message": "Imported legacy mapping; absolute landmark observations are unavailable.",
    }


def _offset_fit(pairs, lens):
    if not isinstance(pairs, list) or len(pairs) > 128:
        raise ValueError("Record at most 128 offset pairs.")
    clean = []
    for pair in pairs:
        _fields(pair, ("base_5x_rotations", "lens_rotations"), "Offset pair")
        item = {key: vector(value) for key, value in pair.items()}
        if any(abs(v) > 1_000_000 for values in item.values() for v in values):
            raise ValueError("Encoder coordinates exceed the supported range.")
        clean.append(item)
    if lens == "5x" and clean:
        raise ValueError("The 5x reference offset is zero and does not use pairs.")
    fit = {
        "offset_rotations": [0.0, 0.0] if lens == "5x" else None,
        "repeatability_rms_rotations": None,
        "repeatability_max_rotations": None,
        "sample_count": len(clean),
        "ready": lens == "5x",
        "message": "5x reference offset." if lens == "5x" else "Record at least 2 offset trials.",
    }
    if len(clean) == 1:
        fit["offset_rotations"] = [
            clean[0]["lens_rotations"][i] - clean[0]["base_5x_rotations"][i] for i in (0, 1)
        ]
    if len(clean) >= 2:
        result = fit_offsets(clean)
        fit.update({key: value for key, value in result.items() if key != "pairs"})
        fit.update(
            ready=True,
            message="Repeated offset trials recorded; review the measured repeatability.",
        )
    return clean, fit


def validate_calibration(value):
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
        ),
        "Calibration profile",
    )
    if (
        value["format"] != FORMAT
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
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
        result["bindings"] = validate_bindings(result["bindings"])
        if "insert_rotations" in result["bindings"]:
            result["bindings"]["insert_rotations"] = number(result["bindings"]["insert_rotations"])
    if not isinstance(result["lenses"], dict) or set(result["lenses"]) - set(LENSES):
        raise ValueError("Calibration supports 5x, 20x, and 50x objectives.")
    has_data = False
    for lens, record in result["lenses"].items():
        if kind == "xy":
            legacy = isinstance(record, dict) and "legacy_registration" in record
            _fields(
                record, ("points", "fit") + (("legacy_registration",) if legacy else ()), "XY lens"
            )
            points = validate_points(record["points"])
            fit = fit_points(points)
            if legacy:
                old_fit = _legacy_fit(record["legacy_registration"], lens)
                if not points:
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
        _fields(record["fit"], tuple(fit), "Calibration diagnostics")
        _json_value(record["fit"])
        record["fit"] = fit
    if has_data and result["bindings"] is None:
        raise ValueError("Measured calibration data needs camera and stage bindings.")
    return result


def set_points(profile, lens, points):
    result = validate_calibration(profile)
    if result["kind"] != "xy" or lens not in LENSES:
        raise ValueError("Choose a supported objective in an XY calibration.")
    record = {"points": validate_points(points), "fit": fit_points(points)}
    result["lenses"][lens] = record
    result["updated_at"] = _now()
    return validate_calibration(result)


def set_offset_pairs(profile, lens, pairs):
    result = validate_calibration(profile)
    if result["kind"] != "offset" or lens not in LENSES:
        raise ValueError("Choose a supported objective in a lens-offset calibration.")
    clean, fit = _offset_fit(pairs, lens)
    result["lenses"][lens] = {"pairs": clean, "fit": fit}
    result["updated_at"] = _now()
    return validate_calibration(result)


def calibration_complete(profile):
    profile = validate_calibration(profile)
    required = LENSES if profile["kind"] == "xy" else ("20x", "50x")
    return (
        bool(profile["bindings"])
        and all(profile["bindings"].get(key) is not None for key in REQUIRED_BINDINGS)
        and all(
            profile["lenses"].get(lens, {}).get("fit", {}).get("ready", False) for lens in required
        )
    )


def calibration_compatibility(profile, bindings):
    saved = validate_calibration(profile)["bindings"]
    if saved is None or bindings is None:
        return {"compatible": False, "mismatches": ["bindings"]}
    current = validate_bindings(bindings)
    mismatches = sorted(
        key
        for key in saved.keys() | current.keys()
        if key not in saved
        or key not in current
        or (
            saved[key] != current[key]
            and not (
                key == "insert_rotations"
                and type(saved[key]) in (int, float)
                and type(current[key]) in (int, float)
                and abs(saved[key] - current[key]) <= INSERT_TOLERANCE
            )
        )
        or (key in REQUIRED_BINDINGS and saved[key] is None)
    )
    return {"compatible": not mismatches, "mismatches": mismatches}


def import_legacy(profile, kind):
    old = validate_profile(profile)
    result = new_calibration(kind, old["name"], old["bindings"])
    for lens, record in old["lenses"].items():
        if kind == "xy":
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

    def upload(self, payload):
        return self.save(self._parse(payload), as_new=True)

    def select(self, identifier):
        with self.lock:
            if identifier is None:
                self._write(self.root / "selection.json", {"profile_id": None})
                return None
            return super().select(identifier)

    def list(self):
        with self.lock:
            result = []
            for path in (self.root / "profiles").glob("*.json"):
                try:
                    profile = self.load(path.stem)
                except (ValueError, OSError):
                    continue
                result.append(
                    {key: profile[key] for key in ("id", "revision", "kind", "name", "updated_at")}
                    | {"complete": calibration_complete(profile), "lenses": list(profile["lenses"])}
                )
            return sorted(result, key=lambda profile: profile["updated_at"], reverse=True)
