"""Automatic searches preserve hardware authority and verify physical-command results."""

import copy
import json
import threading
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image
from test_sample_search_manager import Adapter
from test_sample_search_manual_flow import MATRIX, six_points

from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.profiles import RegistrationProfileStore
from orchestrator.sample_search.records import finish_record
from orchestrator.sample_search.reference_sets import ReferenceSetStore
from orchestrator.sample_search.scan import ScanManager, settings


class ScanAdapter(Adapter):
    def __init__(self, root):
        super().__init__()
        self.root = root
        self.last = {"id": "initial", "action": "snapshot", "result": "ok"}
        self.stage_last = {"id": "initial-stage", "action": "position", "result": "ok"}
        self.capture_error = None
        self.camera_session = "camera-a"

    def stage(self):
        value = super().stage()
        value["last_command"] = copy.deepcopy(self.stage_last)
        for axis in value["motors"]:
            axis["upper_limit_rotations"] = 100
        return value

    def microscope(self):
        value = super().microscope()
        value.update(
            camera_session=self.camera_session,
            focus_position_pulses=10,
            last_command=copy.deepcopy(self.last),
            autofocus_run={"verified": True, "objective_id": 0, "id": "focus"},
        )
        return value

    def command(self, page, action, params, check):
        result, _ = super().command(page, action, params, check)
        self.last = {"id": f"command-{len(self.commands)}", "action": action, "result": "ok"}
        return result, self.microscope()

    def move(self, page, target, check):
        super().move(page, target, check)
        self.stage_last = {"id": f"move-{len(self.moves)}", "action": "position", "result": "ok"}

    def capture(self, page, check, *, progress=None, context=None):
        before = self.microscope()
        value = super().capture(page, check)
        if self.capture_error:
            raise self.capture_error
        self.root.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (640, 480), (80, 100, 120)).save(self.root / (value["id"] + ".png"))
        value.update(
            image_space="raw",
            frame_id=self.serial,
            stage_before=self.stage(),
            stage_after=self.stage(),
        )
        value["bindings"]["camera_settings"] = {"crop": None, "binning": None}
        value["bindings"]["camera_session"] = self.camera_session
        self.last = {"id": f"snapshot-{self.serial}", "action": "snapshot", "result": "ok"}
        finish_record(value, context, before, self.microscope())
        return value


def visible(path, observation, *, seed=False):
    return {
        "classification": "opening",
        "evidence": "inferred",
        "usable": True,
        "focus_roi": {"x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8},
        "boundaries": [],
        "quality": {},
    }


def no_match(*args, **kwargs):
    return {"status": "no_match", "candidates": [], "message": "No target in this view."}


@pytest.fixture
def scan(tmp_path):
    root = tmp_path / "evidence"
    adapter = ScanAdapter(root)
    owner = SampleSearchManager(RegistrationProfileStore(tmp_path / "profiles"), adapter, demo=True)
    owner.evidence_root = root
    state = six_points(owner, adapter)
    profile = owner.stores["xy"].save(state["calibration"]["xy"]["draft"], as_new=True)
    owner.stores["xy"].select(profile["id"], "5x")
    references = ReferenceSetStore(tmp_path / "references")
    reference = references.create("scan reference")
    reference = references.update(
        reference["id"],
        reference["revision"],
        objective="5x",
        image=(root / f"{adapter.serial:032x}.png").read_bytes(),
    )
    manager = ScanManager(
        owner, tmp_path / "scans", references, matcher=no_match, visibility=visible
    )
    owner.scan = manager
    adapter.moves.clear()
    adapter.commands.clear()
    yield manager, owner, adapter, reference
    manager.close()
    owner.close()


def start(scan, **extra):
    manager, _, _, reference = scan
    manager.start(
        "page",
        {
            "reference_id": reference["id"],
            "reference_revision": reference["revision"],
            "max_tiles": 1,
            **extra,
        },
    )
    return manager.active


def start_legacy(scan, **extra):
    """Construct an explicit pre-survey checkpoint for legacy continuation tests."""
    manager = scan[0]
    launch = manager._launch

    def legacy_launch(page, run, *, resume):
        run.pop("workflow", None)
        return launch(page, run, resume=resume)

    with patch.object(manager, "_launch", legacy_launch):
        return start(scan, **extra)


def wait(manager, job):
    if job:
        job["thread"].join(5)
        assert not job["thread"].is_alive(), manager.current
    return manager.state("page")["run"]


def candidate(anchor):
    return {
        "status": "matched",
        "candidates": [
            {
                "anchor": [float(x) for x in anchor],
                "scale": 1,
                "rotation_deg": 0,
                "residual_px": 0,
                "polygon": [[0, 0], [10, 0], [10, 10], [0, 10]],
                "correspondences": [],
            }
        ],
    }


def test_scan_visits_budget_and_never_calls_negative_complete(scan):
    manager, _, adapter, _ = scan
    run = wait(manager, start(scan, max_tiles=3))
    assert run["status"] == "incomplete", run
    assert len(run["tiles"]) == 2
    assert run["coverage"]["usable"] == 2
    assert not run["coverage"]["coverage_complete"]
    assert len(adapter.moves) == 2
    assert run["views_used"] == 3
    assert all(set(target) == {"x", "y"} for target in adapter.moves)
    assert all(
        command == "autofocus" and params["current_height"] for command, params in adapter.commands
    )
    assert adapter.position["insert"] == 3
    assert not adapter.stops


def test_legacy_scan_centers_then_verifies_fresh_target(scan):
    manager, _, adapter, _ = scan
    desired = {"x": adapter.position["x"] + 0.15, "y": adapter.position["y"] + 0.05}

    def match(*args, **kwargs):
        anchor = np.array([320, 240]) + MATRIX @ [
            adapter.position[key] - desired[key] for key in ("x", "y")
        ]
        return candidate(anchor)

    manager.matcher = match
    run = wait(manager, start_legacy(scan, max_tiles=10))
    assert run["status"] == "completed", run["message"]
    assert run["result"]["error_px"] < 0.1
    assert run["result"]["position_rotations"]["x"] == pytest.approx(desired["x"], abs=1 / 4096)
    assert len(adapter.moves) == 1
    assert len(adapter.commands) == 1
    assert run["result"]["observation_id"] != run["tiles"][0]["observation_id"]


def select_profile_from_previous_processes(owner):
    profile = owner.stores["xy"].selected("5x")
    profile["bindings"].update(
        microscope_instance="microscope-before-restart", camera_session="camera-before-restart"
    )
    saved = owner.stores["xy"].save(profile, as_new=True)
    owner.stores["xy"].select(saved["id"], "5x")
    return saved


def test_legacy_saved_profile_from_previous_camera_and_service_can_scan_and_center(scan):
    manager, owner, adapter, _ = scan
    profile = select_profile_from_previous_processes(owner)
    desired = {"x": adapter.position["x"] + 0.15, "y": adapter.position["y"] + 0.05}

    def match(*args, **kwargs):
        anchor = np.array([320, 240]) + MATRIX @ [
            adapter.position[key] - desired[key] for key in ("x", "y")
        ]
        return candidate(anchor)

    manager.matcher = match
    run = wait(manager, start_legacy(scan, max_tiles=10))
    assert run["status"] == "completed", run["message"]
    assert len(adapter.moves) == 1
    assert run["result"]["position_rotations"]["x"] == pytest.approx(desired["x"], abs=1 / 4096)
    saved_run = manager.records.load(run["id"])
    assert saved_run["pinned"]["xy"]["bindings"] == profile["bindings"]
    assert saved_run["context"]["microscope"][:2] == [adapter.instance, adapter.camera_session]
    assert run["latest_observation"]["bindings"]["microscope_instance"] == adapter.instance
    assert run["latest_observation"]["bindings"]["camera_session"] == adapter.camera_session


@pytest.mark.parametrize("change_during_run", [False, True])
def test_saved_insert_metadata_does_not_replace_active_search_insert_guard(scan, change_during_run):
    manager, owner, adapter, _ = scan
    profile = owner.stores["xy"].selected("5x")
    assert profile["bindings"]["insert_rotations"] == 3
    adapter.position["insert"] = 28
    matched = []

    def match(*args, **kwargs):
        matched.append(True)
        if change_during_run:
            adapter.position["insert"] += 0.1
        return no_match()

    manager.matcher = match
    run = wait(manager, start(scan, initial_autofocus=False))
    assert matched, run["message"]
    saved = manager.records.load(run["id"])
    assert saved["context"]["insert"] == 28
    assert saved["pinned"]["xy"]["bindings"]["insert_rotations"] == 3
    if change_during_run:
        assert run["status"] == "failed" and "Insert changed" in run["message"]
        assert adapter.stops == ["stage", "microscope"]
    else:
        assert run["status"] == "incomplete" and not adapter.stops
        assert run["latest_observation"]["position_rotations"]["insert"] == 28
    assert not adapter.moves and not adapter.commands


@pytest.mark.parametrize("identity", ["instance", "camera_session"])
def test_old_profile_reuse_does_not_allow_identity_changes_during_scan(scan, identity):
    manager, owner, adapter, _ = scan
    select_profile_from_previous_processes(owner)
    matched = []

    def restart(*args, **kwargs):
        matched.append(True)
        setattr(adapter, identity, "restarted-during-search")
        return no_match()

    manager.matcher = restart
    run = wait(manager, start(scan, max_tiles=2))
    assert matched, "The saved profile must be accepted before the live restart occurs."
    assert run["status"] == "failed"
    assert "changed" in run["message"]
    assert not adapter.moves
    assert adapter.stops == ["stage", "microscope"]


@pytest.mark.parametrize("identity", ["instance", "camera_session"])
def test_saved_profile_reuse_still_requires_live_identities(scan, identity):
    manager, owner, adapter, _ = scan
    select_profile_from_previous_processes(owner)
    setattr(adapter, identity, None)
    with pytest.raises(ValueError, match="identities"):
        start(scan)
    assert not manager.busy and not adapter.moves and not adapter.commands


@pytest.mark.parametrize("identity", ["instance", "camera_session"])
def test_old_profile_reuse_does_not_resume_a_run_across_live_restart(scan, identity):
    manager, owner, adapter, _ = scan
    select_profile_from_previous_processes(owner)
    capture = adapter.capture

    def pause_capture(*args, **kwargs):
        value = capture(*args, **kwargs)
        manager.pause("page", manager.current["id"])
        return value

    adapter.capture = pause_capture
    run = wait(manager, start(scan, initial_autofocus=False, max_tiles=3))
    assert run["status"] == "paused", run["message"]
    setattr(adapter, identity, "restarted-while-paused")
    with pytest.raises(ValueError, match="changed"):
        manager.resume("page", run["id"])
    assert not manager.busy and not adapter.moves and not adapter.commands


def test_pause_waits_for_current_primitive_then_resume_checks_image(scan):
    manager, _, adapter, _ = scan
    entered, release = threading.Event(), threading.Event()
    original = adapter.capture

    def capture(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        release.wait(3)
        return result

    adapter.capture = capture
    job = start(scan, initial_autofocus=False, max_tiles=3)
    assert entered.wait(2)
    manager.pause("page", job["run"]["id"])
    release.set()
    run = wait(manager, job)
    assert run["status"] == "paused", run
    assert not adapter.moves and not adapter.commands
    assert run["can_resume"]
    adapter.capture = original
    calls = []

    def match(*args, **kwargs):
        calls.append(args)
        return candidate([320, 240]) if len(calls) == 1 else no_match()

    manager.matcher = match
    manager.resume("page", run["id"])
    run = wait(manager, manager.active)
    assert run["status"] == "incomplete", run
    assert calls[0][0].name != "reference.png", "Resume must compare the saved physical view."


def test_cancel_during_motion_does_not_issue_next_command(scan):
    manager, _, adapter, _ = scan
    original = adapter.move

    def move(page, target, check):
        manager.cancel(page)
        original(page, target, check)

    adapter.move = move
    run = wait(manager, start(scan, max_tiles=3))
    assert run["status"] == "cancelled", run["message"]
    assert not adapter.moves
    assert len(run["tiles"]) == 1
    assert adapter.stops == ["stage", "microscope"]


@pytest.mark.parametrize("change", ["reference", "control", "insert", "profile", "stage", "camera"])
def test_changes_block_next_motion(scan, change):
    manager, owner, adapter, reference = scan

    def match(*args, **kwargs):
        if change == "reference":
            manager.references.update(reference["id"], reference["revision"], name="edited")
        elif change == "control":
            adapter.control = False
        elif change == "insert":
            adapter.position["insert"] += 0.1
        elif change == "profile":
            owner.stores["xy"].select(None, "5x")
        elif change == "stage":
            adapter.revision += 1
        else:
            adapter.instance = "changed"
        return no_match()

    manager.matcher = match
    run = wait(manager, start(scan, max_tiles=3))
    assert run["status"] == "failed"
    assert not adapter.moves


def test_unknown_move_result_is_not_resumable(scan):
    manager, _, adapter, _ = scan

    def move(*args):
        raise ValueError("Unknown command outcome")

    adapter.move = move
    run = wait(manager, start(scan, max_tiles=2))
    assert run["status"] == "failed" and not run["can_resume"]
    saved = manager.records.load(run["id"])
    assert saved["pending"]["kind"] == "moving"
    with pytest.raises(ValueError, match="cannot resume"):
        manager.resume("page", run["id"])


def test_checkpoint_failure_prevents_motion(scan, monkeypatch):
    manager, _, adapter, _ = scan
    save = manager.records.save

    def fail(run):
        if (run.get("pending") or {}).get("kind") == "moving":
            raise OSError("disk full")
        return save(run)

    monkeypatch.setattr(manager.records, "save", fail)
    run = wait(manager, start(scan, max_tiles=2))
    assert run["status"] == "failed"
    assert not adapter.moves


def test_restart_marks_running_checkpoint_interrupted_without_commands(scan):
    manager, owner, adapter, _ = scan
    run = wait(manager, start(scan))
    saved = manager.records.load(run["id"])
    saved.update(status="running", pending={"kind": "moving", "target_rotations": {"x": 2, "y": 3}})
    manager.records.save(saved)
    commands = len(adapter.commands)
    restored = ScanManager(
        owner, manager.records.root, manager.references, matcher=no_match, visibility=visible
    )
    value = restored.state("page")["run"]
    assert value["status"] == "interrupted" and not value["can_resume"]
    assert not restored.busy and len(adapter.commands) == commands
    restored.close()


def test_legacy_ambiguous_candidates_pause_before_centering(scan):
    manager, _, adapter, _ = scan
    result = candidate([320, 240])
    result["status"] = "ambiguous"
    result["candidates"].append(copy.deepcopy(result["candidates"][0]))
    manager.matcher = lambda *args, **kwargs: copy.deepcopy(result)
    run = wait(manager, start_legacy(scan))
    assert run["status"] == "paused" and run["reason"] == "ambiguous_match"
    assert not adapter.moves


@pytest.mark.parametrize(
    "values",
    [
        {"step_px": float("nan")},
        {"max_tiles": True},
        {"max_tiles": 501},
        {"max_seconds": 0},
        {"centering_tolerance_px": 101},
    ],
)
def test_settings_reject_undefined_or_unbounded_inputs(values):
    with pytest.raises(ValueError):
        settings(values)


def test_scan_artifacts_are_local_and_immutable_inputs(scan):
    manager, _, _, _ = scan
    run = wait(manager, start(scan))
    original = manager.records.load(run["id"])
    assert original["pinned"]["reference"]["revision"] == run["reference"]["revision"]
    assert json.loads(manager.artifact(run["id"], "report.json").read_text())["id"] == run["id"]
    for name in ("../report.json", "matches/request.json", "arbitrary.png"):
        with pytest.raises(ValueError):
            manager.artifact(run["id"], name)
    assert Path(manager.artifact(run["id"], run["latest_observation"]["artifact"])).is_file()
