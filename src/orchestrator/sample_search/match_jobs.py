"""Image-only matching jobs, immutable inputs and bounded background execution."""

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .match_confidence import DEFAULT_CONFIDENCE_THRESHOLD, confidence_threshold
from .reference_sets import LENSES, decode_image

MAX_PAGES = 32
MAX_JOBS = 64
TIMEOUT = 60


def now():
    return datetime.now(timezone.utc).isoformat()


def safe_directory(root):
    root = Path(os.path.abspath(root))
    for path in (*root.parents, root):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Matching storage must not use symbolic links or junctions.")
        if path.exists() and not path.is_dir():
            raise ValueError("Matching storage must use directories.")
    return root


def safe_path(root, identifier, suffix=""):
    if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier):
        raise ValueError("Unknown matching image or result.")
    root = safe_directory(root)
    path = root / (identifier + suffix)
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Invalid matching image or result path.")
    return path


def save(path, value):
    safe_directory(path.parent)
    if path.is_symlink():
        raise ValueError("Matching reports must not use symbolic links.")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class MatchJobs:
    def __init__(self, root, references):
        self.root, self.references = safe_directory(root), references
        self.inputs, self.jobs = self.root / "inputs", self.root / "jobs"
        for path in (self.root, self.inputs, self.jobs):
            safe_directory(path)
            path.mkdir(parents=True, exist_ok=True)
        # Input IDs belong only to in-memory pages. Jobs retain their own copies.
        for path in self.inputs.iterdir():
            if (
                re.fullmatch(r"[0-9a-f]{32}\.png", path.name)
                and path.is_file()
                and not path.is_symlink()
            ):
                path.unlink()
        self.lock = threading.RLock()
        self.pages, self.active = {}, None
        self.closed = False

    def _page(self, page):
        if self.closed:
            raise ValueError("Image matching is closed.")
        if page not in self.pages:
            if len(self.pages) >= MAX_PAGES:
                raise ValueError("Too many image matching pages. Reload an existing page.")
            self.pages[page] = {"operation": {"status": "idle", "message": "Choose images."}}
        return self.pages[page]

    def state(self, page):
        with self.lock:
            return copy.deepcopy(self._page(page))

    def upload(self, page, data):
        # Decode only one upload at a time. No ndarray is retained in page state.
        with self.lock:
            session = self._page(page)
            identifier = uuid4().hex
            path = safe_path(self.inputs, identifier, ".png")
            with decode_image(data) as image:
                if self.closed:
                    raise ValueError("Image matching is closed.")
                image.save(path, format="PNG")
                width, height = image.size
            previous = session.get("test_image")
            session["test_image"] = {
                "image_id": identifier,
                "width": width,
                "height": height,
                "source": "upload",
                "created_at": now(),
            }
            if previous:
                safe_path(self.inputs, previous["image_id"], ".png").unlink(missing_ok=True)
            return copy.deepcopy(session["test_image"])

    def input_path(self, identifier):
        path = safe_path(self.inputs, identifier, ".png")
        if not path.is_file():
            raise ValueError("Upload this test image again.")
        return path

    def artifact(self, identifier, name):
        if name not in {"reference.png", "test.png", "report.json"}:
            raise ValueError("Unknown matching artifact.")
        path = safe_path(self.jobs, identifier) / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("This matching artifact is unavailable.")
        return path

    def start(self, page, data, observation=None, capture_path=None):
        threshold = confidence_threshold(
            data.get("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)
        )
        with self.lock, self.references.lock:
            session = self._page(page)
            if self.active is not None:
                raise ValueError("Wait for the current image match, or cancel it.")
            try:
                reference = self.references.load(data.get("reference_id"))
            except FileNotFoundError as error:
                raise ValueError(
                    "The reference set no longer exists. Choose another set."
                ) from error
            if reference["revision"] != data.get("reference_revision"):
                raise ValueError("The reference changed. Reload it before matching.")
            objective = data.get("objective")
            if objective not in LENSES:
                raise ValueError("Choose 5x, 20x, or 50x for image matching.")
            lens = reference["lenses"].get(objective)
            if lens is None:
                raise ValueError("Save a reference image for this objective first.")
            if observation is not None:
                if observation["objective"] != objective:
                    raise ValueError("The captured objective differs from the reference objective.")
                test = {
                    "image_id": observation["id"],
                    "width": observation["width"],
                    "height": observation["height"],
                    "source": "capture",
                    "observation": copy.deepcopy(observation),
                }
                source = capture_path
            else:
                test = copy.deepcopy(session.get("test_image"))
                if not test or test["image_id"] != data.get("image_id"):
                    raise ValueError("Upload a test image in this page before matching.")
                source = self.input_path(test["image_id"])
            self._prune()
            identifier = uuid4().hex
            directory = safe_path(self.jobs, identifier)
            directory.mkdir()
            operation = {
                "id": identifier,
                "status": "running",
                "message": "Matching saved images. Equipment does not move.",
                "started_at": now(),
                "confidence_threshold": threshold,
                "reference": {
                    "id": reference["id"],
                    "revision": reference["revision"],
                    "name": reference["name"],
                    "objective": objective,
                    "lens": copy.deepcopy(lens),
                },
                "test_image": test,
            }
            try:
                shutil.copyfile(
                    self.references.image_path(lens["image_id"]), directory / "reference.png"
                )
                shutil.copyfile(source, directory / "test.png")
                operation["input_sha256"] = {
                    "reference": sha256(directory / "reference.png"),
                    "test": sha256(directory / "test.png"),
                }
                save(directory / "request.json", operation)
            except Exception:
                shutil.rmtree(directory)
                raise
            session["operation"] = operation
            job = {"operation": operation, "page": page, "cancel": threading.Event()}
            self.active = job
            worker = threading.Thread(target=self._run, args=(job, directory), daemon=True)
            job["thread"] = worker
            worker.start()
            return copy.deepcopy(session)

    def _prune(self):
        safe_directory(self.jobs)
        directories = sorted(
            (
                p
                for p in self.jobs.iterdir()
                if re.fullmatch(r"[0-9a-f]{32}", p.name) and p.is_dir() and not p.is_symlink()
            ),
            key=lambda p: p.stat().st_mtime,
        )
        for path in directories[: max(0, len(directories) - MAX_JOBS + 1)]:
            shutil.rmtree(path)

    def _run(self, job, directory):
        operation, process = job["operation"], None
        outcome = {}
        try:
            if job["cancel"].is_set():
                raise ValueError("Image matching cancelled. Equipment is unchanged.")
            environment = dict(os.environ)
            source_root = str(Path(__file__).resolve().parents[2])
            environment["PYTHONPATH"] = source_root + os.pathsep + environment.get("PYTHONPATH", "")
            with (directory / "worker.log").open("wb") as output:
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "orchestrator.sample_search.match_worker",
                        str(directory),
                    ],
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    env=environment,
                )
                deadline = time.monotonic() + TIMEOUT
                while process.poll() is None:
                    if job["cancel"].wait(0.05):
                        raise ValueError("Image matching cancelled. Equipment is unchanged.")
                    if time.monotonic() >= deadline:
                        raise ValueError(
                            "Matching timed out. Use a smaller, clearer target region."
                        )
                if process.returncode:
                    raise ValueError(
                        "Image matching failed. Check the images and selected target region."
                    )
            result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
            if job["cancel"].is_set():
                raise ValueError("Image matching cancelled. Equipment is unchanged.")
            outcome.update(status="complete", message=result["message"], result=result)
        except Exception as error:
            outcome.update(
                status="cancelled" if job["cancel"].is_set() else "failed", message=str(error)
            )
        finally:
            try:
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                outcome.update(
                    status="failed", message="The image matching worker could not be stopped."
                )
            with self.lock:
                if job["cancel"].is_set() and outcome.get("status") == "complete":
                    outcome = {
                        "status": "cancelled",
                        "message": "Image matching cancelled. Equipment is unchanged.",
                    }
                operation.update(outcome, finished_at=now())
                try:
                    save(directory / "report.json", operation)
                except (OSError, ValueError):
                    operation.update(
                        status="failed", message="The image matching report could not be saved."
                    )
                finally:
                    if self.active is job:
                        self.active = None

    def cancel(self, page=None):
        # Native Stop must not wait for image decoding or file copies under self.lock.
        active = self.active
        if active and (page is None or active["page"] == page):
            active["cancel"].set()

    def close(self):
        self.closed = True
        active = self.active
        self.cancel()
        worker = active.get("thread") if active else None
        if worker is not None and worker is not threading.current_thread() and worker.is_alive():
            worker.join(timeout=6)
