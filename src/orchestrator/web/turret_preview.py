"""Local encoder turret calibration preview with no device access."""

import copy
import json
import os
import tempfile
import threading
from pathlib import Path

from labkit.errors import ServiceError


class TurretPreview:
    """Exercise the production encoder profile format on this PC."""

    def __init__(self, root):
        from microscope.turret_calibration import TurretProfileStore

        self.store = TurretProfileStore(root)
        self.lock = threading.RLock()
        self.draft = None
        self.session = None
        self.objective = 0
        self.reference_revision = 0
        self.referenced = False
        self.rotations = 0.0
        self.travel_limit_path = Path(root).parent / "focus-travel-limit.json"
        self.autofocus_settings_path = Path(root).parent / "autofocus-settings.json"

    def camera_settings(self):
        """Read synthetic settings without opening a camera or claiming live control."""
        return {
            "instance": "preview-microscope",
            "camera_session": "preview-camera",
            "demo": True,
            "settings": {
                "values": {"auto_exposure": True, "exposure_us": 20000, "gain": 100},
                "ranges": {
                    "exposure_us": {"min": 100, "max": 1000000, "default": 20000},
                    "gain": {"min": 100, "max": 800, "default": 100},
                },
                "supported": {
                    "auto_exposure": True,
                    "exposure_us": True,
                    "gain": True,
                    "white_balance": True,
                },
                "errors": {},
            },
        }

    def autofocus_settings(self, patch=None):
        """Keep mock search settings separate from the manual movement budget."""
        from microscope.focus_travel import (
            AUTOFOCUS_RANGE_FIELDS,
            DEFAULT_AUTOFOCUS_RANGES,
            MAX_HALF_RANGE,
        )

        with self.lock:
            try:
                saved = json.loads(self.autofocus_settings_path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                saved = {}
            values = DEFAULT_AUTOFOCUS_RANGES | saved
            if patch is not None:
                self._idle()
                if (
                    not isinstance(patch, dict)
                    or not patch
                    or set(patch) - set(AUTOFOCUS_RANGE_FIELDS)
                ):
                    raise ValueError("Provide at least one known lens autofocus half-range.")
                if any(
                    type(value) is not int or not 4 <= value <= MAX_HALF_RANGE
                    for value in patch.values()
                ):
                    raise ValueError(
                        f"Search half-ranges must be from 4 to {MAX_HALF_RANGE} pulses."
                    )
                values |= patch
                self.autofocus_settings_path.parent.mkdir(parents=True, exist_ok=True)
                descriptor, temporary = tempfile.mkstemp(
                    prefix=".autofocus-", dir=self.autofocus_settings_path.parent
                )
                try:
                    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                        json.dump(values, output)
                    os.replace(temporary, self.autofocus_settings_path)
                finally:
                    Path(temporary).unlink(missing_ok=True)
            return {
                **values,
                "minimum_half_range_pulses": 4,
                "maximum_half_range_pulses": MAX_HALF_RANGE,
            }

    def travel_limit(self, pulses=None):
        """Keep the local preview setting without opening a device connection."""
        from microscope.focus_travel import DEFAULT_FOCUS_TRAVEL

        with self.lock:
            if pulses is not None:
                self._idle()
                if type(pulses) is not int or not 1 <= pulses <= 2147483647:
                    raise ValueError("Max focus travel must be a positive integer.")
                self.travel_limit_path.parent.mkdir(parents=True, exist_ok=True)
                self.travel_limit_path.write_text(json.dumps({"pulses": pulses}), encoding="utf-8")
            try:
                value = json.loads(self.travel_limit_path.read_text(encoding="utf-8"))["pulses"]
            except FileNotFoundError:
                value = DEFAULT_FOCUS_TRAVEL
            return {"focus_travel_limit_pulses": value}

    def state(self, client):
        from microscope.encoder_profile import ready

        with self.lock:
            selected = self.store.selection_status()["profile_id"]
            profiles = [
                {
                    **item,
                    "id": item["profile_id"],
                    "ready": item["ready"] and item.get("simulated") is True,
                }
                for item in self.store.list()
            ]
            return {
                "demo": True,
                "has_control": True,
                "session": copy.deepcopy(self.session),
                "draft": copy.deepcopy(self.draft),
                "profiles": profiles,
                "selected_profile": selected,
                "encoder": {
                    "available": True,
                    "healthy": True,
                    "health": "ok",
                    "boot_id": 1,
                    "reference_revision": self.reference_revision,
                    "referenced": self.referenced,
                    "position_rotations": self.rotations if self.referenced else None,
                    "target_rotations": self.rotations if self.referenced else None,
                    "raw_counts": round(self.rotations * 4096) % 4096,
                    "moving": False,
                    "sample_age_s": 0,
                    "session": "preview",
                    "error": None,
                    "ready": self.referenced,
                },
                "alignment": "encoder_rotations",
                "compatible_for_switch": ready(self.draft) and self.draft.get("simulated") is True,
            }

    def _owned(self, client):
        if not self.session or self.session["client"] != client:
            raise ServiceError(409, "Start your calibration session first.")

    def _idle(self):
        if self.session is not None:
            raise ServiceError(409, "Finish calibration before changing saved profiles.")

    def action(self, client, action, data):
        from datetime import datetime, timezone

        from microscope.encoder_profile import new_profile, ready, validate_profile

        def position(rotations):
            return {
                "rotations": rotations,
                "raw_counts": round(rotations * 4096) % 4096,
                "reference_revision": self.reference_revision,
                "boot_id": 1,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
            }

        with self.lock:
            if action == "begin":
                if self.session and self.session["client"] != client:
                    raise ServiceError(409, "Another page is calibrating the turret.")
                if data.get("new") or self.draft is None:
                    self.draft = new_profile(
                        data.get("name") or "Turret calibration", simulated=True
                    )
                if self.draft.get("schema_version") != 7:
                    raise ValueError("Create a new encoder profile.")
                self.session = {
                    "active": True,
                    "client": client,
                    "focus_position": 0,
                    "focus_zeroed": False,
                }
            elif action == "zero":
                if self.session:
                    self._owned(client)
                self.referenced = True
                self.reference_revision += 1
                self.rotations = 0.0
                if self.session:
                    self.draft["positions"]["0"] = position(0.0)
            elif action == "record":
                self._owned(client)
                objective = data.get("objective_id")
                if type(objective) is not int or objective not in (1, 2, 3):
                    raise ValueError("Use zero for 5x; record objective IDs 1, 2 or 3.")
                if not self.referenced or "0" not in self.draft["positions"]:
                    raise ValueError("Set the 5x zero first.")
                self.objective = objective
                self.rotations = objective * 0.925
                candidate = copy.deepcopy(self.draft)
                candidate["positions"][str(objective)] = position(self.rotations)
                self.draft = validate_profile(candidate)
            elif action in {"finish", "cancel"}:
                self._owned(client)
                self.session = None
            elif action == "save":
                self._idle()
                if self.draft is None:
                    raise ValueError("Create a turret calibration first.")
                candidate = copy.deepcopy(self.draft)
                candidate["name"] = data.get("name") or candidate["name"]
                self.draft = self.store.save(validate_profile(candidate))
            elif action == "select":
                self._idle()
                selected = self.store.load(data.get("id"))
                if not ready(selected) or selected.get("simulated") is not True:
                    raise ValueError("Select a complete encoder profile.")
                self.draft = self.store.select(data.get("id"))
            elif action == "load":
                self._idle()
                self.draft = self.store.load(data.get("id"))
            elif action == "delete":
                self._idle()
                self.store.delete(data.get("id"))
                if self.draft and self.draft["profile_id"] == data.get("id"):
                    self.draft = None
            elif action == "upload":
                self._idle()
                self.draft = self.store.upload(data["profile"].encode("utf-8"))
            else:
                raise ValueError("Unknown turret calibration action.")
            return self.state(client)

    def profile(self, identifier):
        return self.store.load(identifier)
