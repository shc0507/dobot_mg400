"""Atomic checkpoints and temporary images for the current search at each objective."""

import copy
import io
import json
import re
import shutil
import threading
from functools import lru_cache

from PIL import Image

from .match_jobs import now, safe_directory, safe_path, save, sha256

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
        self.root.mkdir(mode=0o750, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.panel_path = self.root / "panel.json"

    def current_id(self):
        return self.panel_selection()["current"]

    def panel_selection(self):
        with self.lock:
            if self.panel_path.is_symlink() or (
                hasattr(self.panel_path, "is_junction") and self.panel_path.is_junction()
            ):
                raise ValueError("Search selection storage must not use symbolic links.")
            if not self.panel_path.exists():
                return {"current": None, "objectives": {}}
            if not self.panel_path.is_file() or self.panel_path.stat().st_size > 1024:
                raise ValueError("The saved search selection is invalid.")
            document = json.loads(self.panel_path.read_text(encoding="utf-8"))
            if not isinstance(document, dict) or set(document) not in (
                {"current"},
                {"current", "objectives"},
            ):
                raise ValueError("The saved search selection is invalid.")
            value = document["current"]
            if value is not None:
                self.directory(value)
            objectives = document.get("objectives", {})
            if not isinstance(objectives, dict) or set(objectives) - {"5x", "20x", "50x"}:
                raise ValueError("The saved objective search selections are invalid.")
            for identifier in objectives.values():
                if identifier is not None:
                    self.directory(identifier)
            if "objectives" not in document and value is not None:
                try:
                    run = self._load(value)
                    objectives = {run.get("objective", "5x"): value}
                except ValueError:
                    pass
            return {"current": value, "objectives": dict(objectives)}

    def select(self, identifier):
        with self.lock:
            run = self._load(identifier)
            panel = self.panel_selection()
            panel["objectives"][run.get("objective", "5x")] = identifier
            save(self.panel_path, {**panel, "current": identifier})

    def delete(self, identifier):
        """Remove one inactive run tree; never follow a link outside its directory."""
        with self.lock:
            directory = self.directory(identifier)
            if not directory.is_dir():
                raise ValueError("The saved search is unavailable.")
            for path in (directory, *directory.rglob("*")):
                if (
                    path.is_symlink()
                    or (hasattr(path, "is_junction") and path.is_junction())
                    or not path.resolve().is_relative_to(directory.resolve())
                ):
                    raise ValueError("Search cleanup cannot follow symbolic links or junctions.")
            record = self._load(identifier)
            panel = self.panel_selection()
            record.update(
                status="failed",
                phase="cleanup_pending",
                reason="cleanup_incomplete",
                pending=None,
                message="Search cleanup did not finish. Clear this search again.",
            )
            # Fence restart/resume before deleting any evidence. Keep the
            # report until last so interrupted cleanup stays visible/retryable.
            save(self.panel_path, {**panel, "current": identifier})
            self.save(record)
            try:
                for path in directory.iterdir():
                    if path.name == "report.json":
                        continue
                    if path.is_dir():
                        shutil.rmtree(path)
                    else:
                        path.unlink()
                (directory / "report.json").unlink()
                directory.rmdir()
            except OSError:
                directory.mkdir(mode=0o750, exist_ok=True)
                self.save(record)
                raise
            # An absent selected directory also means no current run if a
            # crash occurs before this write; an older search cannot reappear.
            panel["objectives"] = {
                objective: None if selected == identifier else selected
                for objective, selected in panel["objectives"].items()
            }
            if panel["current"] == identifier:
                panel["current"] = None
            save(self.panel_path, panel)
            _thumbnail.cache_clear()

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

    def create(self, record, reference, *, before_replace=None):
        """Prepare the replacement before discarding this objective's previous result."""
        with self.lock:
            objective = record.get("objective", "5x")
            previous = self.panel_selection()["objectives"].get(objective)
            if previous and self.directory(previous).exists():
                if self._load(previous).get("objective", "5x") != objective:
                    raise ValueError("The saved search selection does not match the objective.")
            else:
                previous = None
            if reference.is_symlink() or not reference.is_file():
                raise ValueError("The saved reference image is unavailable.")
            directory = self.directory(record["id"])
            directory.mkdir(mode=0o750)
            try:
                target = directory / "reference.png"
                shutil.copyfile(reference, target)
                record["reference_sha256"] = sha256(target)
                self.save(record)
                if before_replace:
                    before_replace(objective)
                if previous:
                    self.delete(previous)
                self.select(record["id"])
            except (OSError, ValueError):
                # The worker has not started. Only our own new checkpoint and
                # reference copy can exist here. Never recursively remove other data.
                target.unlink(missing_ok=True)
                (directory / "report.json").unlink(missing_ok=True)
                directory.rmdir()
                raise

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
        captures = directory / "captures"
        if source.parent == captures:
            safe_directory(captures)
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
        # Search acquisitions use their own run-local scratch directory. Keep
        # the retained image only; failed or interrupted scratch stays scoped
        # to this run so Clear search can remove it later.
        if source.parent == captures:
            if source.resolve().parent != captures.resolve() or captures.is_symlink():
                raise ValueError("The search capture path changed.")
            metadata = source.with_suffix(".json")
            if metadata.is_symlink():
                raise ValueError("The search capture metadata must not use a symbolic link.")
            source.unlink()
            metadata.unlink(missing_ok=True)
        saved = copy.deepcopy(observation)
        saved["sha256"] = sha256(target)
        saved["artifact"] = target.name
        if "path" in saved:
            saved["path"] = str(target)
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
