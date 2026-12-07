"""Strict, atomic registration profiles separate from turret calibration."""

import copy
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from orchestrator.transfer_profiles import (
    TransferProfileStore,
    _fields,
    _identifier,
    _text,
    _timestamp,
)

from .registration import LENSES, fit_mapping, fit_offsets, number, verify_mapping

FORMAT = "sample-search.registration-profile"
MAX_PROFILE_BYTES = 256 * 1024
# Capture provenance, not a condition for reusing a human-selected calibration.
CALIBRATION_SESSION_FIELDS = {"camera_session", "microscope_instance"}
CALIBRATION_STAGE_FIELDS = {"stage_instance", "stage_reference_revision"}
REQUIRED_BINDINGS = {
    "stage_instance",
    "stage_reference_revision",
    "camera_session",
    "width",
    "height",
    "image_space",
    "turret_profile_id",
    "turret_profile_revision",
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _json_value(value, depth=0):
    if depth > 8:
        raise ValueError("Configuration bindings are too deeply nested.")
    if value is None or isinstance(value, (str, bool)):
        if isinstance(value, str) and len(value) > 2048:
            raise ValueError("Configuration text is too long.")
        return value
    if type(value) in (int, float):
        number(value)
        return value
    if isinstance(value, list) and len(value) <= 128:
        return [_json_value(item, depth + 1) for item in value]
    if isinstance(value, dict) and len(value) <= 64:
        return {
            _text(key, "Configuration key", 128): _json_value(item, depth + 1)
            for key, item in value.items()
        }
    raise ValueError("Configuration bindings must contain bounded finite JSON values.")


def validate_bindings(value):
    if not isinstance(value, dict) or not REQUIRED_BINDINGS <= value.keys():
        raise ValueError(
            "Registration bindings are missing required identities or image dimensions."
        )
    result = _json_value(value)
    for key in REQUIRED_BINDINGS - {"width", "height", "stage_reference_revision", "image_space"}:
        if result[key] is not None:
            _text(result[key], key)
    for key in ("width", "height"):
        if type(result[key]) is not int or not 1 <= result[key] <= 32768:
            raise ValueError("Raw image dimensions must be positive integers.")
    revision = result["stage_reference_revision"]
    if revision is not None and (type(revision) is not int or revision < 0):
        raise ValueError("Stage reference revision must be a nonnegative integer or unknown.")
    if result["image_space"] != "raw":
        raise ValueError("Registration requires raw image coordinates.")
    return result


def new_profile(name, bindings):
    return validate_profile(
        {
            "format": FORMAT,
            "schema_version": 1,
            "id": str(uuid4()),
            "revision": str(uuid4()),
            "name": name,
            "created_at": _now(),
            "updated_at": _now(),
            "bindings": bindings,
            "lenses": {},
        }
    )


def _lens(value, lens):
    _fields(value, ("fit", "verification", "offsets"), "Lens registration")
    fit = value["fit"]
    _fields(
        fit,
        (
            "matrix_px_per_rotation",
            "observations",
            "max_residual_px",
            "max_condition",
            "condition",
            "rms_px",
            "max_px",
        ),
        "Mapping fit",
    )
    recomputed = fit_mapping(
        fit["observations"],
        max_residual_px=fit["max_residual_px"],
        max_condition=fit["max_condition"],
    )
    verification = value["verification"]
    _fields(verification, ("observations", "max_residual_px", "rms_px", "max_px"), "Verification")
    checked = verify_mapping(
        recomputed, verification["observations"], max_residual_px=verification["max_residual_px"]
    )
    offsets = value["offsets"]
    _fields(
        offsets,
        ("pairs", "offset_rotations", "repeatability_rms_rotations", "repeatability_max_rotations"),
        "Lens offsets",
    )
    expected = _zero_offsets() if lens == "5x" else fit_offsets(offsets["pairs"])
    # Imports must not substitute coefficients or fabricated diagnostics for measurements.
    _json_value(value)
    if fit != recomputed or verification != checked or offsets != expected:
        raise ValueError("Saved mapping results do not agree with their measured observations.")
    return {"fit": recomputed, "verification": checked, "offsets": expected}


def _zero_offsets():
    return {
        "pairs": [],
        "offset_rotations": [0.0, 0.0],
        "repeatability_rms_rotations": 0.0,
        "repeatability_max_rotations": 0.0,
    }


def validate_profile(value):
    _fields(
        value,
        (
            "format",
            "schema_version",
            "id",
            "revision",
            "name",
            "created_at",
            "updated_at",
            "bindings",
            "lenses",
        ),
        "Registration profile",
    )
    if (
        value["format"] != FORMAT
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
    ):
        raise ValueError("Unsupported registration profile format or version.")
    result = copy.deepcopy(value)
    for key in ("id", "revision"):
        result[key] = _identifier(result[key])
    result["name"] = _text(result["name"], "Registration name", 120)
    for key in ("created_at", "updated_at"):
        _timestamp(result[key])
    result["bindings"] = validate_bindings(result["bindings"])
    if not isinstance(result["lenses"], dict) or set(result["lenses"]) - set(LENSES):
        raise ValueError("Registration supports 5x, 20x, and 50x objectives.")
    result["lenses"] = {lens: _lens(record, lens) for lens, record in result["lenses"].items()}
    return result


def set_lens(
    profile,
    lens,
    observations,
    held_out,
    offset_pairs=None,
    *,
    max_residual_px=2.0,
    max_condition=100.0,
):
    result = validate_profile(profile)
    if lens not in LENSES:
        raise ValueError("Choose 5x, 20x, or 50x.")
    fit = fit_mapping(observations, max_residual_px=max_residual_px, max_condition=max_condition)
    if lens == "5x" and offset_pairs:
        raise ValueError("The 5x reference offset is zero.")
    result["lenses"][lens] = {
        "fit": fit,
        "verification": verify_mapping(fit, held_out, max_residual_px=max_residual_px),
        "offsets": _zero_offsets() if lens == "5x" else fit_offsets(offset_pairs),
    }
    result.update(revision=str(uuid4()), updated_at=_now())
    return result


def is_complete(profile):
    return set(profile["lenses"]) == set(LENSES) and all(
        profile["bindings"].get(key) is not None
        for key in REQUIRED_BINDINGS - CALIBRATION_SESSION_FIELDS
    )


def compatibility(profile, bindings):
    saved, current = validate_profile(profile)["bindings"], validate_bindings(bindings)
    return binding_compatibility(saved, current)


def binding_compatibility(saved, current, *, allow_stage_reuse=True):
    """Compare saved conversion bindings without requiring its old encoder origin."""
    mismatches = sorted(
        key
        for key in (saved.keys() | current.keys())
        - CALIBRATION_SESSION_FIELDS
        - {"insert_rotations"}
        if (
            key not in saved
            or key not in current
            or saved[key] != current[key]
            or (key in REQUIRED_BINDINGS and saved[key] is None)
        )
        and not (
            allow_stage_reuse
            and key in CALIBRATION_STAGE_FIELDS
            and saved.get(key) is not None
            and current.get(key) is not None
        )
    )
    return {"compatible": not mismatches, "mismatches": mismatches}


class RegistrationProfileStore(TransferProfileStore):
    """Reuse named-profile selection and deletion with independently validated payloads."""

    def _write(self, path, value):
        data = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
        if len(data) > MAX_PROFILE_BYTES:
            raise ValueError("The registration profile exceeds 256 KiB.")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, suffix=".tmp", delete=False
            ) as stream:
                temporary = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            if hasattr(os, "O_DIRECTORY"):
                directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _parse(payload):
        if not isinstance(payload, bytes) or not 0 < len(payload) <= MAX_PROFILE_BYTES:
            raise ValueError("Upload a registration JSON file of at most 256 KiB.")

        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Duplicate JSON fields are not supported.")
                result[key] = value
            return result

        try:
            value = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=unique)
            return validate_profile(value)
        except (UnicodeError, RecursionError) as error:
            raise ValueError("Upload valid UTF-8 registration JSON.") from error

    def load(self, identifier):
        with self.lock:
            identifier = _identifier(identifier)
            path = self.root / "profiles" / (identifier + ".json")
            if path.is_symlink():
                raise ValueError("Profile files cannot be symbolic links.")
            with path.open("rb") as stream:
                result = self._parse(stream.read(MAX_PROFILE_BYTES + 1))
            if result["id"] != identifier:
                raise ValueError("Profile file identity does not match its ID.")
            return result

    def save(self, profile):
        with self.lock:
            candidate = validate_profile(profile)
            candidate.update(id=str(uuid4()), updated_at=_now())
            self._write(self.root / "profiles" / (candidate["id"] + ".json"), candidate)
            return candidate

    def list(self):
        with self.lock:
            result = []
            for path in (self.root / "profiles").glob("*.json"):
                try:
                    profile = self.load(path.stem)
                except (OSError, ValueError):
                    continue
                result.append(
                    {key: profile[key] for key in ("id", "name", "revision", "updated_at")}
                    | {"complete": is_complete(profile), "lenses": list(profile["lenses"])}
                )
            return sorted(result, key=lambda item: item["updated_at"], reverse=True)
