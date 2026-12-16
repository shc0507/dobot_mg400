"""Human window drafts and sensor-only corner recording; no device commands."""

import copy
import json

from orchestrator.transfer_motion import coordinates
from orchestrator.transfer_profiles import _text

from .acquisition import stage_binding, stationary, unchanged
from .calibration import INSERT_TOLERANCE
from .profiles import _now
from .window_profiles import complete, default_name, new_profile, set_corner
from .wizard import microscope_identity, objective, validate_targets


class WindowCalibration:
    def __init__(self, owner):
        self.owner, self.store = owner, owner.window_profiles
        self.pages = {}

    def _session(self, page):
        page = _text(page, "Console page identity", 256)
        if page not in self.pages:
            if len(self.pages) >= 32:
                raise ValueError("Too many window calibration pages are open. Reload the Console.")
            self.pages[page] = {"draft": new_profile(), "loaded_revision": None}
        return self.pages[page]

    def _read(self, page, before=None):
        self.owner._available(self.owner.adapter.owns(page))
        before = self.owner.adapter.stage() if before is None else before
        position = stationary(before)
        validate_targets(before, [{axis: position[axis] for axis in ("x", "y")}])
        microscope = self.owner.adapter.microscope()
        identity = microscope_identity(microscope)
        if objective(microscope) != "5x":
            raise ValueError("Select the 5x objective before recording a window corner.")
        if microscope.get("busy") or microscope.get("locked") or microscope.get("fault"):
            raise ValueError("Wait for a ready microscope before recording a window corner.")
        after = self.owner.adapter.stage()
        unchanged(before, after)
        latest = self.owner.adapter.microscope()
        if microscope_identity(latest) != identity or objective(latest) != "5x":
            raise ValueError("The microscope changed while reading the corner. Record again.")
        if latest.get("busy") or latest.get("locked") or latest.get("fault"):
            raise ValueError("Wait for a ready microscope before recording a window corner.")
        position = stationary(after)
        instance, reference, stop = stage_binding(after)
        return {
            "position_rotations": position,
            "captured_at": _now(),
            "bindings": {
                "stage_instance": instance,
                "stage_reference_revision": reference,
                "stage_stop_epoch": stop,
                "microscope_instance": microscope["instance"],
                "objective": "5x",
            },
        }

    def state(self, page):
        current = None
        try:
            stage = self.owner.adapter.stage()
            current = coordinates(stage)
            corner = self._read(page, stage)
            current = corner["position_rotations"]
            ready, message = True, "Move to an opposite corner, stop, then record its position."
        except Exception as error:
            ready, message = False, str(error)
        with self.owner.lock:
            session = copy.deepcopy(self._session(page))
        return {
            **session,
            "profiles": self.store.list(),
            "selected_id": self.store.selection(),
            "current_position": current,
            "record_ready": ready,
            "record_message": message,
            "default_name": default_name(),
            "complete": complete(session["draft"]),
        }

    @staticmethod
    def _check_other(draft, slot, corner):
        other = draft["corners"].get("b" if slot == "a" else "a")
        if not other:
            return
        if any(
            other["bindings"][key] != corner["bindings"][key]
            for key in ("stage_instance", "stage_reference_revision")
        ):
            raise ValueError(
                "Stage reference changed. Delete the other corner and record both again."
            )
        if (
            abs(other["position_rotations"]["insert"] - corner["position_rotations"]["insert"])
            > INSERT_TOLERANCE
        ):
            raise ValueError("Insert changed. Keep Insert fixed while recording both corners.")

    def mutate(self, page, action, data):
        token = self.owner._token(page)
        corner = self._read(page) if action == "corner" else None
        with self.owner.lock:
            self.owner._available(self.owner.adapter.owns(page) if corner else True)
            session = copy.deepcopy(self._session(page))
            self.owner._assert_token(page, token)
            if action == "new":
                session = {"draft": new_profile(data.get("name")), "loaded_revision": None}
            elif action == "load":
                profile = self.store.load(data.get("id"))
                session = {"draft": profile, "loaded_revision": profile["revision"]}
            elif action == "save":
                draft = session["draft"]
                draft["name"] = data.get("name", draft["name"])
                expected = session["loaded_revision"]
                if (
                    "expected_revision" in data
                    and data["expected_revision"] != expected
                    and not data.get("as_new", False)
                ):
                    raise ValueError("Search-window draft changed. Reload before saving.")
                profile = self.store.save(draft, expected, data.get("as_new", False))
                session = {"draft": profile, "loaded_revision": profile["revision"]}
            elif action == "upload":
                payload = data.get("profile")
                if isinstance(payload, dict):
                    payload = json.dumps(payload, allow_nan=False)
                if not isinstance(payload, str):
                    raise ValueError("Upload a search-window JSON file.")
                profile = self.store.upload(payload.encode("utf-8"))
                session = {"draft": profile, "loaded_revision": profile["revision"]}
            elif action == "select":
                self.store.select(data.get("id"))
            elif action == "delete":
                self.store.delete(data.get("id"))
                if session["draft"]["id"] == data.get("id"):
                    session = {"draft": new_profile(), "loaded_revision": None}
            elif action in ("corner", "corner-delete"):
                slot = data.get("slot")
                if corner:
                    self._check_other(session["draft"], slot, corner)
                session["draft"] = set_corner(session["draft"], slot, corner)
            else:
                raise ValueError("Choose a supported search-window action.")
            with self.owner.fence:
                self.owner._assert_token(page, token)
                self.pages[page] = session
        return self.state(page)
