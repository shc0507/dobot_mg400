"""Atomic scan checkpoints and bounded, retained image evidence."""

import copy
import io
import json
import re
import shutil
import threading
from functools import lru_cache

from PIL import Image

from .match_jobs import now, safe_directory, safe_path, save, sha256

MAX_RUNS = 32
MAX_RUN_BYTES = 2 * 1024 * 1024 * 1024
MAX_REPORT_BYTES = 16 * 1024 * 1024
TERMINAL = {"completed", "incomplete", "cancelled", "failed"}


class StorageLimitError(ValueError):
    """A known evidence limit, not an unknown physical command outcome."""


@lru_cache(maxsize=16)
def _thumbnail(path, size, modified):
    """Cache small display copies; leave raw matching evidence unchanged."""
    with Image.open(path) as image:
        image.thumbnail((640, 640))
        output = io.BytesIO()
        image.convert("RGB").save(output, format="JPEG", quality=80)
        return output.getvalue()


class ScanRecords:
    def __init__(self, root):
        self.root = safe_directory(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    def directory(self, identifier):
        return safe_path(self.root, identifier)

    def load(self, identifier):
        with self.lock:
            return self._load(identifier)

    def _load(self, identifier):
        path = self.directory(identifier) / "report.json"
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_REPORT_BYTES:
            raise ValueError("The saved search record is unavailable.")
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("id") != identifier or value.get("schema_version") != 1:
            raise ValueError("The saved search format is unsupported.")
        return value

    def all(self):
        values = []
        for directory in self.root.iterdir():
            if re.fullmatch(r"[0-9a-f]{32}", directory.name) and not directory.is_symlink():
                try:
                    values.append(self.load(directory.name))
                except (OSError, ValueError):
                    continue
        return sorted(values, key=lambda row: row["started_at"], reverse=True)

    def create(self, record, reference):
        existing = self.all()
        while len(existing) >= MAX_RUNS:
            old = next((row for row in reversed(existing) if row["status"] in TERMINAL), None)
            if old is None:
                raise ValueError(
                    "Too many interrupted searches are retained. Finish an existing search first."
                )
            directory = self.directory(old["id"])
            assert directory.resolve().is_relative_to(self.root.resolve())
            shutil.rmtree(directory)
            existing.remove(old)
        directory = self.directory(record["id"])
        directory.mkdir()
        target = directory / "reference.png"
        if reference.is_symlink() or not reference.is_file():
            raise ValueError("The saved reference image is unavailable.")
        shutil.copyfile(reference, target)
        record["reference_sha256"] = sha256(target)
        self.save(record)

    def save(self, record):
        # Windows readers otherwise prevent atomic replacement of an open report.
        with self.lock:
            record["updated_at"] = now()
            value = copy.deepcopy(record)
            limit = MAX_REPORT_BYTES if record["status"] in TERMINAL else MAX_REPORT_BYTES - 65536
            if len(json.dumps(value, allow_nan=False).encode()) > limit:
                raise StorageLimitError("The search report reached its storage limit.")
            save(self.directory(record["id"]) / "report.json", value)

    def retain(self, record, observation, source):
        directory = self.directory(record["id"])
        target = safe_path(directory, observation["id"], ".png")
        if source.is_symlink() or not source.is_file():
            raise ValueError("The captured raw image is unavailable.")
        if target.exists():
            raise ValueError("The camera repeated a captured image identity.")
        used = sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())
        if used + source.stat().st_size > MAX_RUN_BYTES:
            raise StorageLimitError(
                "Search image storage reached 2 GiB. Export the report and start a smaller search."
            )
        shutil.copyfile(source, target)
        saved = copy.deepcopy(observation)
        saved["sha256"] = sha256(target)
        saved["artifact"] = target.name
        saved.pop("image_url", None)
        return saved

    def artifact(self, identifier, name):
        if name not in {"report.json", "reference.png"} and not re.fullmatch(
            r"[0-9a-f]{32}\.png", name
        ):
            raise ValueError("Unknown search artifact.")
        directory = self.directory(identifier)
        target = directory / name
        if target.is_symlink() or not target.is_file():
            raise ValueError("The search artifact is unavailable.")
        return target

    def thumbnail(self, identifier, name):
        if not re.fullmatch(r"[0-9a-f]{32}\.png", name):
            raise ValueError("Use a saved search image for the thumbnail.")
        path = self.artifact(identifier, name)
        stat = path.stat()
        return _thumbnail(path, stat.st_size, stat.st_mtime_ns)
