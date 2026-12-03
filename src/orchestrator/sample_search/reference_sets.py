"""Durable external microscope references, independent of device calibration."""

import io
import json
import math
import os
import re
import tempfile
import threading
import warnings
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

LENSES = ("5x", "20x", "50x")
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MAX_SETS = 100
MAX_EXCLUSIONS = 32
MAX_SET_BYTES = 256 * 1024
_LOCKS = {}
_LOCKS_LOCK = threading.Lock()


class ReferenceRevisionConflict(ValueError):
    """The saved reference changed after the caller loaded it."""


def decode_image(data: bytes) -> Image.Image:
    """Decode 1 PNG/JPEG into loaded RGB pixels with orientation applied and no metadata."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_IMAGE_BYTES:
        raise ValueError("Upload a PNG or JPEG image of at most 20 MiB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                if source.format not in ("PNG", "JPEG") or getattr(source, "n_frames", 1) != 1:
                    raise ValueError("Upload a single-frame PNG or JPEG image.")
                if source.width * source.height > MAX_IMAGE_PIXELS:
                    raise ValueError("Reference images must not exceed 40 million pixels.")
                source.verify()
            with Image.open(io.BytesIO(data)) as source:
                source.load()
                oriented = ImageOps.exif_transpose(source)
                result = Image.new("RGB", oriented.size)
                result.paste(oriented.convert("RGB"))
                return result
    except (UnidentifiedImageError, OSError, SyntaxError) as error:
        raise ValueError("Upload a valid single-frame PNG or JPEG image.") from error
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ValueError("The image exceeds the safe decoded image size.") from error


def _identifier(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{32}", value) is None:
        raise ValueError("Use a valid saved reference or image ID.")
    return value


def _text(value, label, *, empty=False):
    if (
        not isinstance(value, str)
        or len(value) > 200
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
        or (not empty and not value.strip())
    ):
        raise ValueError(f"{label} must contain at most 200 printable characters.")
    return value.strip()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _numbers(value, count, label):
    try:
        valid = (
            isinstance(value, (list, tuple))
            and len(value) == count
            and all(type(item) in (int, float) and math.isfinite(item) for item in value)
        )
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError(f"{label} must contain {count} finite numeric pixel coordinates.")
    return list(value)


def _rectangle(value, width, height, label):
    x, y, w, h = _numbers(value, 4, label)
    if not (x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= width and y + h <= height):
        raise ValueError(f"{label} must have positive dimensions and stay inside the image.")
    return [x, y, w, h]


def _lens(value):
    fields = {"image_id", "width", "height", "anchor", "roi", "exclusions"}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("The reference image has missing or unsupported fields.")
    _identifier(value["image_id"])
    width, height = value["width"], value["height"]
    if (
        type(width) is not int
        or type(height) is not int
        or min(width, height) <= 0
        or width * height > MAX_IMAGE_PIXELS
    ):
        raise ValueError("The reference image dimensions are invalid.")
    x, y = _numbers(value["anchor"], 2, "Anchor")
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError("The anchor must be inside the image.")
    exclusions = value["exclusions"]
    if not isinstance(exclusions, list) or len(exclusions) > MAX_EXCLUSIONS:
        raise ValueError(f"Use at most {MAX_EXCLUSIONS} rectangular exclusions.")
    roi = _rectangle(value["roi"], width, height, "ROI")
    exclusions = [_rectangle(mask, width, height, "Exclusion") for mask in exclusions]

    def contains(rectangle):
        left, top, w, h = rectangle
        return left <= x < left + w and top <= y < top + h

    if not contains(roi) or any(contains(mask) for mask in exclusions):
        raise ValueError("Anchor must be inside the ROI and outside every exclusion.")
    return value | {
        "anchor": [x, y],
        "roi": roi,
        "exclusions": exclusions,
    }


def _validate(value):
    fields = {
        "id",
        "name",
        "chip_id",
        "schema_version",
        "revision",
        "created_at",
        "updated_at",
        "lenses",
    }
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("The reference set has missing or unsupported fields.")
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ValueError("Unsupported reference set version.")
    for key in ("id", "revision"):
        _identifier(value[key])
    for key in ("created_at", "updated_at"):
        timestamp = _text(value[key], "Reference timestamp")
        if datetime.fromisoformat(timestamp.replace("Z", "+00:00")).tzinfo is None:
            raise ValueError("Reference timestamps need a time zone.")
    lenses = value["lenses"]
    if not isinstance(lenses, dict) or set(lenses) - set(LENSES):
        raise ValueError("Reference objectives must be 5x, 20x, or 50x.")
    return value | {
        "name": _text(value["name"], "Reference name"),
        "chip_id": _text(value["chip_id"], "Chip ID", empty=True),
        "lenses": {objective: _lens(lens) for objective, lens in lenses.items()},
    }


def _unique_fields(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate reference JSON fields are not supported.")
        value[key] = item
    return value


def _sync_directory(path):
    if hasattr(os, "O_DIRECTORY"):
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


class ReferenceSetStore:
    """Store partial reference sets with immutable images and optimistic revisions."""

    def __init__(self, root):
        self.root = Path(os.path.abspath(root))
        with _LOCKS_LOCK:
            self.lock = _LOCKS.setdefault(os.path.normcase(str(self.root)), threading.RLock())
        with self.lock:
            self._directories()

    def _directories(self):
        for path in (
            *reversed(self.root.parents),
            self.root,
            self.root / "sets",
            self.root / "images",
        ):
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                raise ValueError("Reference storage cannot use symbolic links or junctions.")
            if path.exists() and not path.is_dir():
                raise ValueError("Reference storage must use directories.")
        for path in (self.root, self.root / "sets", self.root / "images"):
            path.mkdir(parents=True, exist_ok=True, mode=0o750)

    def _path(self, identifier, *, image=False):
        _identifier(identifier)
        self._directories()
        path = (
            self.root
            / ("images" if image else "sets")
            / (identifier + (".png" if image else ".json"))
        )
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("Reference files must be regular files, not symbolic links.")
        return path

    def _write(self, path, data):
        self._directories()
        if path.is_symlink():
            raise ValueError("Reference files cannot be symbolic links.")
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
            _sync_directory(path.parent)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _save(self, value):
        value = _validate(value)
        data = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
        if len(data) > MAX_SET_BYTES:
            raise ValueError("The reference set exceeds 256 KiB.")
        self._write(self._path(value["id"]), data)
        return value

    def list(self):
        with self.lock:
            self._directories()
            result = []
            for path in (self.root / "sets").glob("*.json"):
                try:
                    result.append(self.load(path.stem))
                except (OSError, ValueError):
                    continue
            return sorted(result, key=lambda value: value["updated_at"], reverse=True)

    def create(self, name, chip_id=""):
        with self.lock:
            self._directories()
            if len(list((self.root / "sets").glob("*.json"))) >= MAX_SETS:
                raise ValueError(f"Keep at most {MAX_SETS} reference sets.")
            now = _now()
            name = _text(name, "Reference name", empty=True) or f"Reference {now[:10]}"
            return self._save(
                {
                    "id": uuid4().hex,
                    "name": name,
                    "chip_id": chip_id,
                    "schema_version": 1,
                    "revision": uuid4().hex,
                    "created_at": now,
                    "updated_at": now,
                    "lenses": {},
                }
            )

    def load(self, identifier):
        with self.lock:
            with self._path(identifier).open("rb") as stream:
                data = stream.read(MAX_SET_BYTES + 1)
            if len(data) > MAX_SET_BYTES:
                raise ValueError("The reference set exceeds 256 KiB.")
            try:
                value = _validate(json.loads(data, object_pairs_hook=_unique_fields))
            except (UnicodeError, RecursionError) as error:
                raise ValueError("The reference set contains invalid JSON.") from error
            if value["id"] != identifier:
                raise ValueError("The reference set file identity does not match its ID.")
            return value

    def _current(self, identifier, expected_revision):
        _identifier(expected_revision)
        value = self.load(identifier)
        if value["revision"] != expected_revision:
            raise ReferenceRevisionConflict("The reference set changed. Reload before saving.")
        return value

    def update(
        self,
        identifier,
        expected_revision,
        *,
        name=None,
        chip_id=None,
        objective=None,
        image=None,
        anchor=None,
        roi=None,
        exclusions=None,
    ):
        with self.lock:
            value = self._current(identifier, expected_revision)
            if name is not None:
                value["name"] = _text(name, "Reference name")
            if chip_id is not None:
                value["chip_id"] = _text(chip_id, "Chip ID", empty=True)
            if objective is not None and objective not in LENSES:
                raise ValueError("Choose 5x, 20x, or 50x for the reference image.")
            changes_image = any(item is not None for item in (image, anchor, roi, exclusions))
            if changes_image and objective is None:
                raise ValueError("Choose an objective before editing a reference image.")
            old_image = value["lenses"].get(objective, {}).get("image_id")
            new_image = None
            if image is not None:
                with decode_image(image) as decoded:
                    width, height = decoded.size
                    encoded = io.BytesIO()
                    decoded.save(encoded, format="PNG")
                new_image = uuid4().hex
                value["lenses"][objective] = {
                    "image_id": new_image,
                    "width": width,
                    "height": height,
                    "anchor": [width / 2, height / 2],
                    "roi": [0, 0, width, height],
                    "exclusions": [],
                }
            if changes_image:
                if objective not in value["lenses"]:
                    raise ValueError("Upload an image before editing its annotations.")
                for key, item in (("anchor", anchor), ("roi", roi), ("exclusions", exclusions)):
                    if item is not None:
                        value["lenses"][objective][key] = item
            value.update(revision=uuid4().hex, updated_at=_now())
            value = _validate(value)
            image_written = False
            try:
                if new_image:
                    path = self._path(new_image, image=True)
                    if path.exists():
                        raise FileExistsError("The generated reference image ID already exists.")
                    self._write(path, encoded.getvalue())
                    image_written = True
                result = self._save(value)
            except Exception:
                if image_written:
                    self._remove_unreferenced({new_image})
                raise
            if new_image and old_image:
                self._remove_unreferenced({old_image})
            return result

    def delete(self, identifier, expected_revision):
        with self.lock:
            value = self._current(identifier, expected_revision)
            self._path(identifier).unlink()
            _sync_directory(self.root / "sets")
            self._remove_unreferenced({lens["image_id"] for lens in value["lenses"].values()})

    def _remove_unreferenced(self, candidates):
        # Inspect every record; unreadable records may still own a candidate image.
        try:
            self._directories()
            for path in (self.root / "sets").glob("*.json"):
                value = self.load(path.stem)
                candidates -= {lens["image_id"] for lens in value["lenses"].values()}
            for identifier in candidates:
                self._path(identifier, image=True).unlink(missing_ok=True)
            _sync_directory(self.root / "images")
        except (OSError, ValueError):
            return

    def image_path(self, image_id):
        with self.lock:
            path = self._path(image_id, image=True)
            if not path.is_file():
                raise FileNotFoundError("The reference image no longer exists.")
            return path
