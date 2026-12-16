"""Operation image profiles, stored separately from calibration Test Images."""

import copy
from uuid import uuid4

from .reference_sets import LENSES, ReferenceSetStore, _now, _text


class SearchImageProfileStore(ReferenceSetStore):
    """Reuse reference validation and immutable images for 5x/20x/50x targets."""

    def create(self, name="", chip_id=""):
        name = _text(name, "Search image profile name", empty=True)
        return super().create(name or f"Search Images {_now()[:10]}", chip_id)

    def copy(self, identifier, expected_revision, *, name=None):
        with self.lock:
            source = self._current(identifier, expected_revision)
            for lens in source["lenses"].values():
                self.image_path(lens["image_id"])
            name = name if name is not None else source["name"][:195] + " copy"
            result = self.create(name, source["chip_id"])
            try:
                return self._save({**result, "lenses": copy.deepcopy(source["lenses"])})
            except Exception:
                self.delete(result["id"], result["revision"])
                raise

    def update(self, identifier, expected_revision, *, remove_image=False, **changes):
        if type(remove_image) is not bool:
            raise ValueError("remove_image must be true or false.")
        if not remove_image:
            return super().update(identifier, expected_revision, **changes)
        if set(changes) - {"objective", "name", "chip_id"}:
            raise ValueError("Remove an image separately from uploading or editing it.")
        objective = changes.get("objective")
        if objective not in LENSES:
            raise ValueError("Choose 5x, 20x, or 50x before removing an image.")
        with self.lock:
            value = self._current(identifier, expected_revision)
            old = value["lenses"].pop(objective, None)
            if old is None:
                raise ValueError("This profile has no image for the selected objective.")
            for key, label in (("name", "Search image profile name"), ("chip_id", "Chip ID")):
                if key in changes:
                    value[key] = _text(changes[key], label, empty=key == "chip_id")
            value.update(revision=uuid4().hex, updated_at=_now())
            result = self._save(value)
            self._remove_unreferenced({old["image_id"]})
            return result
