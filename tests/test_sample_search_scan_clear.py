"""Clear removes one inactive run's files without moving devices or deleting profiles."""

import copy
import json
import shutil
import threading

import pytest
from test_sample_search_scan import no_match, start, wait
from test_sample_search_scan import scan as scan

from orchestrator.sample_search.scan import ScanManager
from orchestrator.sample_search.scan_records import ScanRecords


def files(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def test_clear_deletes_only_selected_run_and_owned_scratch_without_devices(scan, monkeypatch):
    manager, owner, adapter, _ = scan
    run = wait(manager, start(scan, confidence_threshold=65.5))
    directory = manager.records.directory(run["id"])
    assert (directory / "report.json").exists() and list(directory.glob("*.png"))
    image = run["latest_observation"]["artifact"]
    assert manager.records.thumbnail(run["id"], image)
    for relative in ("captures/failed.png", "captures/failed.json", "matches/pending/result.json"):
        path = directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"run-owned temporary evidence")
    incident = {"id": "fault", "motor": "top", "code": "direction", "outcome": "detected"}
    manager.fault_statistics.record(incident)
    manager.fault_statistics.finish(incident, "recovered")
    statistics = manager.fault_statistics.snapshot()
    # Keep calibration profiles, reference images, manual raw frames,
    # and fault counters. Only this run and the panel selection must change.
    root = owner.store.root.parent
    retained = {
        name: value
        for name, value in files(root).items()
        if run["id"] not in name and not name.endswith("scans/panel.json")
    }
    adapter.moves.clear()
    adapter.control = False

    def unavailable(*args, **kwargs):
        pytest.fail("Clearing saved search files must not read or operate equipment.")

    for name in ("stage", "microscope", "move", "command", "capture", "stop", "stop_owned"):
        monkeypatch.setattr(adapter, name, unavailable)
    result = manager.clear("another-page", run["id"])
    assert result["run"] is None and not result["busy"] and not result["has_control"]
    assert not directory.exists() and manager.state("page")["run"] is None
    with pytest.raises(ValueError):
        manager.records.load(run["id"])
    for name in ("report.json", "reference.png", image):
        with pytest.raises(ValueError):
            manager.artifact(run["id"], name)
    with pytest.raises(ValueError):
        manager.records.thumbnail(run["id"], image)
    assert result["history"] == manager.history() == []
    assert manager.fault_statistics.snapshot() == statistics
    assert {
        name: value for name, value in files(root).items() if not name.endswith("scans/panel.json")
    } == retained
    assert adapter.commands == [] and adapter.stops == []


@pytest.mark.parametrize("status", ["paused", "interrupted", "cancelled", "failed"])
@pytest.mark.parametrize("pending", [None, {"action": "move", "outcome": "unknown"}])
def test_clear_inactive_search_removes_evidence_and_resume_state(scan, status, pending):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan))
    manager.current.update(status=status, phase=status, pending=pending)
    manager.records.save(manager.current)
    manager.clear("page", run["id"])
    assert manager.current is None and manager.history() == []
    assert not manager.records.directory(run["id"]).exists()
    assert manager.clear("page", run["id"])["run"] is None
    assert adapter.commands == [] and adapter.stops == []


def test_restart_does_not_restore_cleared_latest_or_an_older_search(scan):
    manager, owner, _, reference = scan
    older = wait(manager, start(scan))
    # Simulate an archive created by an earlier release, outside the panel selection.
    archive = manager.records.load(older["id"])
    archive["id"] = "a" * 32
    archived = manager.records.directory(archive["id"])
    shutil.copytree(manager.records.directory(older["id"]), archived)
    manager.records.save(archive)
    retained = files(archived)
    newer = wait(manager, start(scan))
    manager.clear("page", newer["id"])
    restarted = ScanManager(owner, manager.records.root, manager.references, matcher=no_match)
    try:
        state = restarted.state("page")
        assert state["run"] is None and state["runs_by_objective"]["5x"] is None
        assert state["history"] == restarted.history() == []
        assert state["seconds_per_capture_by_objective"] == {}
        assert files(archived) == retained
        for run in (older, newer):
            assert not restarted.records.directory(run["id"]).exists()
            with pytest.raises(ValueError):
                restarted.artifact(run["id"], run["latest_observation"]["artifact"])
        assert restarted.references.load(reference["id"])["revision"] == reference["revision"]
        assert json.loads(restarted.records.panel_path.read_text()) == {
            "current": None,
            "objectives": {"5x": None},
        }
    finally:
        restarted.close()


@pytest.mark.parametrize("failure", ["stale_profile", "reference_copy", "checkpoint"])
def test_unsuccessful_start_preserves_result_and_discards_unstarted_files(
    scan, monkeypatch, failure
):
    manager, _, adapter, _ = scan
    old = wait(manager, start(scan))
    retained = files(manager.records.root)
    moves = len(adapter.moves)

    def fail(*args, **kwargs):
        raise OSError("Storage unavailable")

    if failure == "stale_profile":
        with pytest.raises(ValueError, match="reference set changed"):
            start(scan, reference_revision="stale")
    else:
        if failure == "reference_copy":
            monkeypatch.setattr(shutil, "copyfile", fail)
        else:
            monkeypatch.setattr(manager.records, "save", fail)
        with pytest.raises(OSError, match="Storage unavailable"):
            start(scan)
    assert manager.current["id"] == old["id"] and not manager.busy
    assert files(manager.records.root) == retained
    assert len(adapter.moves) == moves and not adapter.commands


@pytest.mark.parametrize("phase", ["running", "pausing", "stopping"])
def test_clear_rejects_worker_until_its_last_checkpoint_finishes(scan, phase):
    manager, _, adapter, _ = scan
    entered, release = threading.Event(), threading.Event()
    capture = adapter.capture

    def blocked_capture(*args, **kwargs):
        result = capture(*args, **kwargs)
        entered.set()
        assert release.wait(5)
        return result

    adapter.capture = blocked_capture
    job = start(scan)
    try:
        assert entered.wait(3)
        if phase == "pausing":
            manager.pause("page", manager.current["id"])
        elif phase == "stopping":
            manager.cancel("page")
        current = copy.deepcopy(manager.current)
        with pytest.raises(ValueError, match="Stop the current search"):
            manager.clear("page", current["id"])
        assert manager.current == current
        assert job["cancel"].is_set() == (phase == "stopping")
        assert adapter.commands == [] and adapter.stops == []
    finally:
        release.set()
        finished = wait(manager, job)
    manager.clear("page", finished["id"])
    assert not job["thread"].is_alive()
    assert manager.history() == [] and manager.current is None
    assert not manager.records.directory(finished["id"]).exists()


@pytest.mark.parametrize(
    "reading",
    [
        {"busy": True, "instance": "microscope-a"},
        {"instance": "microscope-a"},
        {"busy": False},
        {"busy": False, "instance": ""},
        {"busy": False, "instance": 7},
        OSError("Microscope status unavailable"),
    ],
)
def test_pending_capture_requires_idle_known_service_before_clear(scan, monkeypatch, reading):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan))
    manager.current.update(status="cancelled", pending={"kind": "capturing"})
    manager.records.save(manager.current)
    before = files(manager.records.root)

    def read():
        if isinstance(reading, Exception):
            raise reading
        return reading

    def forbidden(*args, **kwargs):
        pytest.fail("Pending-capture cleanup may only read microscope status.")

    for method in ("stage", "command", "move", "capture", "stop", "stop_owned"):
        monkeypatch.setattr(adapter, method, forbidden)
    monkeypatch.setattr(adapter, "microscope", read)
    with pytest.raises((ValueError, OSError)):
        manager.clear("page", run["id"])
    assert manager.current["id"] == run["id"]
    assert files(manager.records.root) == before
    monkeypatch.setattr(adapter, "microscope", lambda: {"busy": False, "instance": "microscope-a"})
    manager.clear("page", run["id"])
    assert manager.current is None and not manager.records.directory(run["id"]).exists()


@pytest.mark.parametrize("busy", [True, None])
def test_replace_waits_for_pending_native_capture_to_finish(scan, monkeypatch, busy):
    manager, _, adapter, _ = scan
    old = wait(manager, start(scan))
    manager.current.update(status="interrupted", pending={"kind": "capturing"})
    manager.records.save(manager.current)
    before = files(manager.records.root)
    moves = len(adapter.moves)
    read = adapter.microscope
    with monkeypatch.context() as patch:
        patch.setattr(adapter, "microscope", lambda: {**read(), "busy": busy})
        with pytest.raises(ValueError, match="microscope"):
            start(scan)
    assert files(manager.records.root) == before
    assert len(adapter.moves) == moves and manager.current["id"] == old["id"]
    new = wait(manager, start(scan))
    assert new["status"] == "completed" and new["id"] != old["id"]
    assert not manager.records.directory(old["id"]).exists()


def test_stopped_console_worker_cannot_clear_while_native_capture_still_writes(scan, monkeypatch):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan))
    directory = manager.records.directory(run["id"])
    manager.current.update(status="cancelled", pending={"kind": "capturing"})
    manager.records.save(manager.current)
    assert not manager.busy
    release, finished = threading.Event(), threading.Event()
    late_image = directory / "captures" / "late.png"
    late_image.parent.mkdir(exist_ok=True)
    status = {"busy": True, "instance": "microscope-a"}
    monkeypatch.setattr(adapter, "microscope", lambda: status.copy())

    def native_capture():
        if release.wait(5):
            late_image.write_bytes(b"native snapshot finished after Console Stop")
            status["busy"] = False
            finished.set()

    writer = threading.Thread(target=native_capture)
    writer.start()
    try:
        with pytest.raises(ValueError, match="capture to finish"):
            manager.clear("page", run["id"])
        assert directory.exists()
        release.set()
        assert finished.wait(3)
    finally:
        release.set()
        writer.join(timeout=5)
    assert not writer.is_alive() and late_image.exists()
    manager.clear("page", run["id"])
    assert manager.current is None and not directory.exists()


def test_stale_clear_cannot_delete_a_replacement_search(scan):
    manager, _, _, _ = scan
    old = wait(manager, start(scan))
    current = wait(manager, start(scan))
    before = copy.deepcopy(manager.current)
    evidence = files(manager.records.root)
    with pytest.raises(ValueError, match="displayed search changed"):
        manager.clear("page", old["id"])
    assert manager.current == before and manager.current["id"] == current["id"]
    assert files(manager.records.root) == evidence


def test_failed_clear_checkpoint_leaves_current_search_and_files_unchanged(scan, monkeypatch):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan))
    before = copy.deepcopy(manager.current)
    evidence = files(manager.records.root)

    def fail(*args, **kwargs):
        raise OSError("Disk unavailable")

    monkeypatch.setattr("orchestrator.sample_search.scan_records.save", fail)
    with pytest.raises(OSError, match="Disk unavailable"):
        manager.clear("page", run["id"])
    assert manager.current == before and files(manager.records.root) == evidence
    assert adapter.commands == [] and adapter.stops == []


def test_partial_cleanup_failure_stays_visible_after_restart_and_can_be_retried(scan, monkeypatch):
    manager, owner, _, _ = scan
    run = wait(manager, start(scan))
    directory = manager.records.directory(run["id"])
    scratch = directory / "captures" / "unfinished.png"
    scratch.parent.mkdir(exist_ok=True)
    scratch.write_bytes(b"run-owned temporary image")

    def fail_after_one_file(*args, **kwargs):
        scratch.unlink(missing_ok=True)
        raise OSError("Cleanup interrupted")

    with monkeypatch.context() as fault:
        fault.setattr("orchestrator.sample_search.scan_records.shutil.rmtree", fail_after_one_file)
        with pytest.raises(OSError, match="Cleanup interrupted"):
            manager.clear("page", run["id"])
    assert not scratch.exists()
    assert manager.current["id"] == run["id"]
    assert manager.current["reason"] == "cleanup_incomplete"
    restarted = ScanManager(owner, manager.records.root, manager.references, matcher=no_match)
    try:
        visible = restarted.state("page")["run"]
        assert visible["id"] == run["id"] and visible["reason"] == "cleanup_incomplete"
        assert not visible["can_resume"]
        restarted.clear("page", run["id"])
        assert restarted.history() == [] and not directory.exists()
    finally:
        restarted.close()


def test_clear_then_start_uses_new_settings_without_old_search_progress(scan):
    manager, _, adapter, _ = scan
    old = wait(manager, start(scan, confidence_threshold=80))
    window = copy.deepcopy(manager.records.load(old["id"])["window_profile"])
    manager.clear("page", old["id"])
    assert manager.current is None and not manager.busy
    adapter.position["x"] += 0.01
    adapter.position["y"] += 0.02
    pose = copy.deepcopy(adapter.position)
    new = wait(manager, start(scan, confidence_threshold=65.5, step_px=100))
    saved = manager.records.load(new["id"])
    assert new["id"] != old["id"] and saved["window_profile"] == window
    assert saved["context"]["insert"] == pose["insert"]
    assert new["settings"]["confidence_threshold"] == 65.5
    assert new["settings"]["step_px"] == 100
    assert len(new["tiles"]) == new["grid"]["total"] == new["views_used"]
    assert new["candidates"] == [] and new["result"]["status"] == "no_scored_view"
    assert not manager.records.directory(old["id"]).exists()
    assert manager.history() == []
    assert json.loads(manager.records.panel_path.read_text()) == {
        "current": new["id"],
        "objectives": {"5x": new["id"]},
    }
    assert adapter.commands == [] and adapter.stops == []


@pytest.mark.parametrize("identifier", ["../outside", "", "/outside", "a" * 31, "A" * 32])
def test_cleanup_rejects_invalid_run_paths(tmp_path, identifier):
    records = ScanRecords(tmp_path / "scans")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("unrelated")
    with pytest.raises(ValueError):
        records.delete(identifier)
    assert (outside / "keep.txt").read_text() == "unrelated"
    assert not records.panel_path.exists()


@pytest.mark.parametrize("kind", ["file", "directory", "dangling"])
def test_cleanup_refuses_nested_links_without_removing_any_evidence(scan, tmp_path, kind):
    manager, _, _, _ = scan
    run = wait(manager, start(scan))
    directory = manager.records.directory(run["id"])
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("unrelated")
    nested = directory / "matches"
    nested.mkdir()
    target = (
        outside
        if kind == "directory"
        else outside / ("missing" if kind == "dangling" else "keep.txt")
    )
    link = nested / "linked"
    try:
        link.symlink_to(target, target_is_directory=kind == "directory")
    except OSError as exc:
        pytest.skip(f"This environment cannot create symbolic links: {exc}")
    report = (directory / "report.json").read_bytes()
    pointer = manager.records.panel_path.read_bytes()
    with pytest.raises(ValueError, match="symbolic links"):
        manager.clear("page", run["id"])
    assert manager.current["id"] == run["id"] and link.is_symlink()
    assert (directory / "report.json").read_bytes() == report
    assert manager.records.panel_path.read_bytes() == pointer
    assert (outside / "keep.txt").read_text() == "unrelated"


def test_retain_refuses_linked_capture_directory_before_copying_or_deleting(tmp_path):
    records = ScanRecords(tmp_path / "scans")
    run_id, image_id = "a" * 32, "b" * 32
    directory = records.directory(run_id)
    directory.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    image = outside / (image_id + ".png")
    metadata = outside / (image_id + ".json")
    image.write_bytes(b"external image")
    metadata.write_bytes(b"external metadata")
    captures = directory / "captures"
    try:
        captures.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"This environment cannot create symbolic links: {exc}")
    with pytest.raises(ValueError, match="symbolic links"):
        records.retain({"id": run_id}, {"id": image_id}, captures / image.name)
    assert image.read_bytes() == b"external image"
    assert metadata.read_bytes() == b"external metadata"
    assert not (directory / image.name).exists()


@pytest.mark.parametrize(
    "document", [[], {}, {"current": "../escape"}, {"current": 1}, {"current": None, "extra": 1}]
)
def test_invalid_panel_pointer_cannot_select_or_restore_another_run(tmp_path, document):
    records = ScanRecords(tmp_path / "scans")
    records.panel_path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError):
        records.current_id()


def test_oversized_panel_pointer_is_rejected(tmp_path):
    records = ScanRecords(tmp_path / "scans")
    records.panel_path.write_text('{"current":null}' + " " * 1024, encoding="utf-8")
    with pytest.raises(ValueError):
        records.current_id()


@pytest.mark.parametrize("exists", [False, True])
def test_panel_pointer_links_are_rejected_even_when_target_is_missing(tmp_path, exists):
    records = ScanRecords(tmp_path / "scans")
    target = tmp_path / "outside.json"
    if exists:
        target.write_text('{"current":null}', encoding="utf-8")
    try:
        records.panel_path.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"This environment cannot create symbolic links: {exc}")
    with pytest.raises(ValueError, match="symbolic links"):
        records.current_id()
