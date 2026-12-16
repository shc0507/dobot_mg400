"""Automatic searches preserve hardware authority and verify physical-command results."""

import copy
import json
from pathlib import Path

import pytest
from PIL import Image
from test_sample_search_manager import Adapter
from test_sample_search_manual_flow import six_points
from test_sample_search_settlement import Clock

from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.profiles import RegistrationProfileStore
from orchestrator.sample_search.records import finish_record
from orchestrator.sample_search.reference_sets import ReferenceSetStore
from orchestrator.sample_search.scan import ScanManager, settings
from orchestrator.sample_search.window_profiles import new_profile, set_corner


class ScanAdapter(Adapter):
    def __init__(self, root):
        super().__init__()
        self.root = root
        self.last = {"id": "initial", "action": "snapshot", "result": "ok"}
        self.stage_last = {"id": "initial-stage", "action": "position", "result": "ok"}
        self.capture_error = None
        self.camera_session = "camera-a"
        self.clock = Clock()
        self.stage_seq = 0

    def stage(self):
        value = super().stage()
        value["last_command"] = copy.deepcopy(self.stage_last)
        self.stage_seq += 1
        value.update(seq=self.stage_seq, sampled_at=getattr(self, "read_clock", self.clock)())
        for axis in value["motors"]:
            axis["upper_limit_rotations"] = 100
            axis.update(telemetry_age_ms=0, limit_telemetry_age_ms=0)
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
        scan_id = (context or {}).get("scan_id")
        folder = self.root / "scans" / scan_id / "captures" if scan_id else self.root
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (640, 480), (80, 100, 120)).save(folder / (value["id"] + ".png"))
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
        if scan_id:
            value.update(
                scan_id=scan_id,
                objective=context["assumed_objective"],
                objective_basis="operator_prepared",
                reported_objective_id=before.get("objective_id"),
            )
        return value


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
    window = new_profile()
    for slot, delta in (("a", 0), ("b", 0.25)):
        window = set_corner(
            window,
            slot,
            {
                "position_rotations": {
                    **adapter.position,
                    "x": adapter.position["x"] + delta,
                    "y": adapter.position["y"] + delta,
                },
                "captured_at": "2026-12-07T12:00:00+00:00",
                "bindings": {
                    "stage_instance": "stage-a",
                    "stage_reference_revision": 1,
                    "stage_stop_epoch": 0,
                    "microscope_instance": adapter.instance,
                    "objective": "5x",
                },
            },
        )
    window = owner.window_profiles.save(window)
    owner.window_profiles.select(window["id"])
    manager = ScanManager(owner, root / "scans", references, matcher=no_match, clock=adapter.clock)
    manager.readiness_sleep = adapter.clock.sleep
    adapter.read_clock = lambda: manager.clock()
    owner.scan = manager
    adapter.moves.clear()
    adapter.commands.clear()
    yield manager, owner, adapter, reference
    manager.close()
    owner.close()


def start(scan, **extra):
    manager, owner, _, reference = scan
    window = owner.window_profiles.selected()
    pause_after = extra.pop("pause_after", None)
    if pause_after:
        matcher = manager.matcher
        calls = []

        def paused_match(*args, **kwargs):
            value = matcher(*args, **kwargs)
            calls.append(True)
            if len(calls) == pause_after:
                manager.pause("page", manager.current["id"])
            return value

        manager.matcher = paused_match
    manager.start(
        "page",
        {
            "reference_id": reference["id"],
            "reference_revision": reference["revision"],
            "window_profile_id": window["id"],
            "window_profile_revision": window["revision"],
            **extra,
        },
    )
    return manager.active


def wait(manager, job):
    if job:
        job["thread"].join(15)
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


def select_profile_from_previous_processes(owner):
    profile = owner.stores["xy"].selected("5x")
    profile["bindings"].update(
        microscope_instance="microscope-before-restart", camera_session="camera-before-restart"
    )
    saved = owner.stores["xy"].save(profile, as_new=True)
    owner.stores["xy"].select(saved["id"], "5x")
    return saved


def select_previous_turret_xy(owner, lens):
    store = owner.stores["xy"]
    profile = store.selected(lens)
    profile["bindings"].update(turret_profile_id="old-turret", turret_profile_revision="old-digest")
    saved = store.save(profile, as_new=True)
    store.select(saved["id"], lens)
    return saved


@pytest.mark.parametrize(
    "field", ["width", "height", "turret_profile_id", "turret_profile_revision"]
)
def test_saved_turret_reuse_still_checks_geometry_and_live_capture_identity(scan, field):
    manager, owner, adapter, _ = scan
    saved = select_previous_turret_xy(owner, "5x")
    capture = adapter.capture

    def changed_frame(*args, **kwargs):
        frame = capture(*args, **kwargs)
        if field in ("width", "height"):
            frame[field] = frame["bindings"][field] = frame[field] // 2
        else:
            # Even a frame that matches the old profile must match the current turret.
            frame["bindings"][field] = saved["bindings"][field]
        return frame

    adapter.capture = changed_frame
    run = wait(manager, start(scan))
    assert run["status"] == "failed" and field in run["message"]
    assert not run["tiles"] and len(adapter.moves) == 1


@pytest.mark.parametrize("field", ["id", "digest"])
def test_saved_turret_reuse_stops_if_live_turret_changes_after_matching(scan, field):
    manager, owner, adapter, _ = scan
    select_previous_turret_xy(owner, "5x")
    microscope = adapter.microscope

    def changed_microscope():
        state = microscope()
        state["turret_profile"][field] = "changed-during-search"
        return state

    def match(*args, **kwargs):
        adapter.microscope = changed_microscope
        return no_match()

    manager.matcher = match
    run = wait(manager, start(scan))
    assert run["status"] == "failed" and "turret profile" in run["message"]
    assert len(adapter.moves) == 1 and adapter.stops == ["stage", "microscope"]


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
        assert run["status"] == "completed" and not adapter.stops
        assert run["latest_observation"]["position_rotations"]["insert"] == 28
    assert not adapter.commands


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
    run = wait(manager, start(scan))
    assert matched, "The saved profile must be accepted before the live restart occurs."
    assert run["status"] == "failed"
    assert "changed" in run["message"]
    assert len(adapter.moves) == 1  # Initial native request; no move after the change.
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
    run = wait(manager, start(scan, initial_autofocus=False))
    assert run["status"] == "paused", run["message"]
    setattr(adapter, identity, "restarted-while-paused")
    with pytest.raises(ValueError, match="changed"):
        manager.resume("page", run["id"])
    assert not manager.busy and len(adapter.moves) == 1 and not adapter.commands


def test_cancel_during_motion_does_not_issue_next_command(scan):
    manager, _, adapter, _ = scan
    original = adapter.move

    def move(page, target, check):
        manager.cancel(page)
        original(page, target, check)

    adapter.move = move
    run = wait(manager, start(scan))
    assert run["status"] == "cancelled", run["message"]
    assert not adapter.moves
    assert not run["tiles"]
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
    run = wait(manager, start(scan))
    assert run["status"] == "failed"
    assert len(adapter.moves) == 1  # Initial native request; no move after the change.


def test_unknown_move_result_is_not_resumable(scan):
    manager, _, adapter, _ = scan

    def move(*args):
        raise ValueError("Unknown command outcome")

    adapter.move = move
    run = wait(manager, start(scan))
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
    run = wait(manager, start(scan))
    assert run["status"] == "failed"
    assert not adapter.moves


def test_restart_marks_running_checkpoint_interrupted_without_commands(scan):
    manager, owner, adapter, _ = scan
    run = wait(manager, start(scan))
    saved = manager.records.load(run["id"])
    saved.update(status="running", pending={"kind": "moving", "target_rotations": {"x": 2, "y": 3}})
    manager.records.save(saved)
    commands = len(adapter.commands)
    restored = ScanManager(owner, manager.records.root, manager.references, matcher=no_match)
    value = restored.state("page")["run"]
    assert value["status"] == "interrupted" and not value["can_resume"]
    assert not restored.busy and len(adapter.commands) == commands
    restored.close()


@pytest.mark.parametrize(
    "values",
    [
        {"step_px": float("nan")},
        {"max_seconds": 0},
        {"max_seconds": float("inf")},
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


def scored(anchor=(320, 240), score=75, *, ambiguous=False):
    result = candidate(anchor)
    result["candidates"][0].update(confidence_score=score, accepted=score >= 60)
    result.update(
        confidence_version="test-score",
        confidence_threshold=60,
        status="ambiguous" if ambiguous else "matched" if score >= 60 else "low_confidence",
    )
    return result
