"""Independent, human-recorded 5x search rectangles in encoder rotations."""

import copy
import json
from datetime import date
from uuid import uuid4

from orchestrator.transfer_profiles import _coordinate, _fields, _identifier, _text, _timestamp

from .profiles import MAX_PROFILE_BYTES, RegistrationProfileStore, _now

FORMAT = "sample-search.window-profile"
SLOTS = ("a", "b")
BINDINGS = (
    "stage_instance",
    "stage_reference_revision",
    "stage_stop_epoch",
    "microscope_instance",
    "objective",
)


def default_name():
    return f"5x Search Window {date.today().isoformat()}"


def rectangle(corners):
    """Derive bounds from both recorded corners; never trust imported bounds."""
    if set(corners) != set(SLOTS):
        return None
    bounds = {
        axis: sorted(corners[slot]["position_rotations"][axis] for slot in SLOTS)
        for axis in ("x", "y")
    }
    return bounds if all(low < high for low, high in bounds.values()) else None


def validate_corner(value):
    _fields(value, ("position_rotations", "captured_at", "bindings"), "Window corner")
    result = copy.deepcopy(value)
    _timestamp(result["captured_at"])
    _fields(result["position_rotations"], ("x", "y", "insert"), "Corner coordinates")
    result["position_rotations"] = {
        axis: _coordinate(position) for axis, position in result["position_rotations"].items()
    }
    bindings = result["bindings"]
    _fields(bindings, BINDINGS, "Corner evidence")
    for key in ("stage_instance", "microscope_instance"):
        bindings[key] = _text(bindings[key], key)
    for key in ("stage_reference_revision", "stage_stop_epoch"):
        if type(bindings[key]) is not int or bindings[key] < 0:
            raise ValueError("Corner revisions must be nonnegative integers.")
    if bindings["objective"] != "5x":
        raise ValueError("Record search-window corners with the 5x objective.")
    return result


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
            "objective",
            "unit",
            "corners",
            "bounds",
        ),
        "Search-window profile",
    )
    if (
        value["format"] != FORMAT
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or value["objective"] != "5x"
        or value["unit"] != "rotations"
    ):
        raise ValueError("Unsupported 5x search-window profile format or units.")
    result = copy.deepcopy(value)
    for key in ("id", "revision"):
        result[key] = _identifier(result[key])
    result["name"] = _text(result["name"], "Search-window name", 120)
    for key in ("created_at", "updated_at"):
        _timestamp(result[key])
    if not isinstance(result["corners"], dict) or set(result["corners"]) - set(SLOTS):
        raise ValueError("A search window has only corner A and corner B.")
    result["corners"] = {key: validate_corner(row) for key, row in result["corners"].items()}
    expected = rectangle(result["corners"])
    if result["bounds"] is not None:
        _fields(result["bounds"], ("x", "y"), "Window bounds")
        for values in result["bounds"].values():
            if not isinstance(values, list) or len(values) != 2:
                raise ValueError("Window bounds need 2 coordinates per axis.")
            for position in values:
                _coordinate(position)
    if result["bounds"] != expected:
        raise ValueError("Window bounds do not agree with the recorded corners.")
    result["bounds"] = expected
    return result


def new_profile(name=None):
    return validate_profile(
        dict(
            format=FORMAT,
            schema_version=1,
            id=str(uuid4()),
            revision=str(uuid4()),
            name=default_name() if name is None else name,
            created_at=_now(),
            updated_at=_now(),
            objective="5x",
            unit="rotations",
            corners={},
            bounds=None,
        )
    )


def complete(profile):
    return validate_profile(profile)["bounds"] is not None


def set_corner(profile, slot, value):
    if slot not in SLOTS:
        raise ValueError("Choose corner A or corner B.")
    result = validate_profile(profile)
    if value is None:
        result["corners"].pop(slot, None)
    else:
        result["corners"][slot] = validate_corner(value)
    result.update(bounds=rectangle(result["corners"]), updated_at=_now())
    return validate_profile(result)


class WindowProfileStore(RegistrationProfileStore):
    """Reuse atomic writes, selection, deletion and export without other profile types."""

    def load(self, identifier):
        try:
            return super().load(identifier)
        except FileNotFoundError as error:
            raise ValueError("The search-window profile no longer exists.") from error

    @staticmethod
    def _parse(payload):
        if not isinstance(payload, bytes) or not 0 < len(payload) <= MAX_PROFILE_BYTES:
            raise ValueError("Upload a search-window JSON file of at most 256 KiB.")

        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Duplicate JSON fields are not supported.")
                result[key] = value
            return result

        try:
            return validate_profile(
                json.loads(payload.decode("utf-8-sig"), object_pairs_hook=unique)
            )
        except (UnicodeError, RecursionError) as error:
            raise ValueError("Upload valid UTF-8 search-window JSON.") from error

    def save(self, profile, expected_revision=None, as_new=False):
        with self.lock:
            candidate = validate_profile(profile)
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
                        "Search window changed since it was loaded. Reload before saving."
                    )
                candidate["created_at"] = current["created_at"]
            elif expected_revision is not None:
                raise ValueError("The search window was deleted. Save as a new profile.")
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
            if not complete(self.load(identifier)):
                raise ValueError("Record 2 opposite corners with different X and Y, then save.")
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
                    {
                        key: profile[key]
                        for key in ("id", "name", "revision", "updated_at", "bounds")
                    }
                    | {"complete": complete(profile)}
                )
            return sorted(result, key=lambda item: item["updated_at"], reverse=True)
