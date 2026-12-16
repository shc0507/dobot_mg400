"""Image-job isolation, bounded resources, immutable evidence, and cancellation."""

import json
import os
import threading
import time
from pathlib import Path

import pytest
from test_sample_search_references import image_bytes, populated

from orchestrator.sample_search import match_jobs
from orchestrator.sample_search.match_jobs import MatchJobs
from orchestrator.sample_search.reference_sets import ReferenceSetStore


class SlowProcess:
    def __init__(self):
        self.returncode = None
        self.started = threading.Event()
        self.killed = threading.Event()
        self.waited = False

    def __call__(self, command, **kwargs):
        self.command, self.options = command, kwargs
        self.started.set()
        return self

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9
        self.killed.set()

    def wait(self, timeout=None):
        assert timeout is not None
        self.waited = True
        return self.returncode


def finished(jobs, page="page", timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        operation = jobs.state(page)["operation"]
        if operation["status"] not in {"idle", "running"}:
            return operation
        threading.Event().wait(0.01)
    pytest.fail("Image matching did not finish.")


@pytest.fixture
def jobs(tmp_path):
    value = MatchJobs(tmp_path / "matching", ReferenceSetStore(tmp_path / "references"))
    yield value
    value.close()


def inputs(jobs, page="page"):
    reference = populated(jobs.references)
    test = jobs.upload(page, image_bytes())
    return reference, {
        "reference_id": reference["id"],
        "reference_revision": reference["revision"],
        "objective": "5x",
        "image_id": test["image_id"],
    }


@pytest.mark.parametrize("threshold", [None, 72.5])
def test_real_worker_isolated_import_and_retained_report(jobs, monkeypatch, tmp_path, threshold):
    _, request = inputs(jobs)
    if threshold is not None:
        request["confidence_threshold"] = threshold
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    jobs.start("page", request)
    operation = finished(jobs)
    assert operation["status"] == "complete", operation
    assert operation["result"]["status"] == "no_match"
    expected = 60 if threshold is None else threshold
    assert (
        operation["confidence_threshold"] == operation["result"]["confidence_threshold"] == expected
    )
    assert operation["result"]["confidence_version"] == "geometric-quality-v1"
    assert operation["result"]["environment"]["opencv"]
    assert operation["result"]["environment"]["python"]
    assert operation["input_sha256"]["reference"] == operation["input_sha256"]["test"]
    report = json.loads(jobs.artifact(operation["id"], "report.json").read_text())
    assert report == operation and report["finished_at"]


@pytest.mark.parametrize("threshold", [True, "60", None, -1, 101, float("nan"), float("inf")])
def test_invalid_confidence_does_not_create_matching_job(jobs, threshold):
    _, request = inputs(jobs)
    with pytest.raises(ValueError, match="Confidence threshold"):
        jobs.start("page", {**request, "confidence_threshold": threshold})
    assert jobs.active is None
    assert not list(jobs.jobs.iterdir())


def test_running_job_keeps_snapshots_after_reference_and_upload_replacement(jobs, monkeypatch):
    process = SlowProcess()
    monkeypatch.setattr(match_jobs.subprocess, "Popen", process)
    reference, request = inputs(jobs)
    started = jobs.start("page", request)["operation"]
    assert process.started.wait(2)
    reference_bytes = jobs.artifact(started["id"], "reference.png").read_bytes()
    test_bytes = jobs.artifact(started["id"], "test.png").read_bytes()
    changed = jobs.references.update(
        reference["id"], reference["revision"], objective="5x", image=image_bytes(color="blue")
    )
    jobs.references.delete(changed["id"], changed["revision"])
    jobs.upload("page", image_bytes(color="green"))
    assert jobs.artifact(started["id"], "reference.png").read_bytes() == reference_bytes
    assert jobs.artifact(started["id"], "test.png").read_bytes() == test_bytes
    assert jobs.state("page")["operation"]["reference"]["revision"] == reference["revision"]
    jobs.cancel("page")
    assert finished(jobs)["status"] == "cancelled"
    assert process.killed.is_set() and process.waited


def test_upload_pool_latest_per_page_and_restart_cleanup(jobs):
    first = jobs.upload("page", image_bytes())
    latest = jobs.upload("page", image_bytes(color="blue"))
    other = jobs.upload("other", image_bytes())
    assert len(list(jobs.inputs.glob("*.png"))) == 2
    with pytest.raises(ValueError):
        jobs.input_path(first["image_id"])
    assert jobs.input_path(latest["image_id"]).is_file()
    assert jobs.input_path(other["image_id"]).is_file()
    unrelated = jobs.inputs / "user-image.png"
    unrelated.write_bytes(b"preserve")
    jobs.close()
    restarted = MatchJobs(jobs.root, jobs.references)
    try:
        assert list(restarted.inputs.iterdir()) == [unrelated]
        assert unrelated.read_bytes() == b"preserve"
    finally:
        restarted.close()


def test_cancel_is_immediate_while_upload_lock_is_held(jobs, monkeypatch):
    process = SlowProcess()
    monkeypatch.setattr(match_jobs.subprocess, "Popen", process)
    _, request = inputs(jobs)
    jobs.start("page", request)
    assert process.started.wait(2)
    acquired, release, cancelled = threading.Event(), threading.Event(), threading.Event()

    def hold():
        with jobs.lock:
            acquired.set()
            release.wait(3)

    holder = threading.Thread(target=hold)
    holder.start()
    assert acquired.wait(1)
    cancel = threading.Thread(target=lambda: (jobs.cancel(), cancelled.set()))
    cancel.start()
    try:
        assert cancelled.wait(0.5), "Stop waited for image work holding the matching lock."
        assert process.killed.wait(1)
    finally:
        release.set()
        holder.join(2)
        cancel.join(2)
    assert finished(jobs)["status"] == "cancelled"


def test_timeout_kills_and_reaps_worker_and_preserves_pythonpath(jobs, monkeypatch):
    process = SlowProcess()
    monkeypatch.setattr(match_jobs.subprocess, "Popen", process)
    monkeypatch.setattr(match_jobs, "TIMEOUT", 0)
    monkeypatch.setenv("PYTHONPATH", "additional-module-path")
    _, request = inputs(jobs)
    jobs.start("page", request)
    operation = finished(jobs)
    assert operation["status"] == "failed" and "timed out" in operation["message"]
    assert process.killed.is_set() and process.waited
    expected = str(Path(match_jobs.__file__).resolve().parents[2])
    assert process.options["env"]["PYTHONPATH"] == expected + os.pathsep + "additional-module-path"
    assert jobs.active is None
    assert jobs.artifact(operation["id"], "report.json").is_file()


def test_close_cancels_worker_and_rejects_more_work(jobs, monkeypatch):
    process = SlowProcess()
    monkeypatch.setattr(match_jobs.subprocess, "Popen", process)
    _, request = inputs(jobs)
    jobs.start("page", request)
    assert process.started.wait(2)
    jobs.close()
    assert process.killed.is_set() and process.waited and jobs.active is None
    with pytest.raises(ValueError, match="closed"):
        jobs.upload("page", image_bytes())


def test_cancellation_is_page_scoped_and_only_one_match_runs(jobs, monkeypatch):
    process = SlowProcess()
    monkeypatch.setattr(match_jobs.subprocess, "Popen", process)
    _, request = inputs(jobs)
    jobs.start("page", request)
    assert process.started.wait(2)
    jobs.cancel("other")
    assert not jobs.active["cancel"].is_set()
    with pytest.raises(ValueError, match="current image match"):
        jobs.start("page", request)
    jobs.cancel()
    assert finished(jobs)["status"] == "cancelled"


def test_input_page_count_and_result_count_are_bounded(jobs, monkeypatch):
    monkeypatch.setattr(match_jobs, "MAX_PAGES", 2)
    jobs.state("one")
    jobs.state("two")
    with pytest.raises(ValueError, match="Too many"):
        jobs.state("three")
    monkeypatch.setattr(match_jobs, "MAX_JOBS", 2)
    for index in range(3):
        (jobs.jobs / f"{index:032x}").mkdir()
    unrelated = jobs.jobs / "keep-this"
    unrelated.mkdir()
    jobs._prune()
    assert len(list(jobs.jobs.iterdir())) == 2
    assert unrelated.is_dir()


@pytest.mark.parametrize("identifier", ["../outside", "a" * 32 + "/x", "C:\\outside", None])
def test_path_traversal_rejected(jobs, identifier):
    with pytest.raises(ValueError):
        jobs.input_path(identifier)
    with pytest.raises(ValueError):
        jobs.artifact(identifier, "report.json")
    with pytest.raises(ValueError):
        jobs.artifact("a" * 32, "../request.json")


def test_symlinked_storage_parent_is_rejected_without_following_it(tmp_path, monkeypatch):
    unsafe = tmp_path / "unsafe"
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == unsafe or original(path))
    with pytest.raises(ValueError, match="symbolic"):
        MatchJobs(unsafe / "matching", ReferenceSetStore(tmp_path / "references"))
    assert not unsafe.exists()
