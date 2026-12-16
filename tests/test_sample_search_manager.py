"""Human registration orchestration with measured simulated coordinates only."""

import threading

import pytest

from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.profiles import RegistrationProfileStore


class Adapter:
    def __init__(self):
        self.control = True
        self.position = {"x": 1.0, "y": 2.0, "insert": 3.0}
        self.revision, self.epoch, self.lens, self.serial = 1, 0, 0, 0
        self.moves, self.commands, self.stops = [], [], []
        self.capture_hook = None
        self.instance = "microscope-a"
        self.microscope_epoch = 0

    def owns(self, page):
        return self.control

    def stage(self):
        return {
            "instance": "stage-a",
            "reference_revision": self.revision,
            "stop_epoch": self.epoch,
            "connected": True,
            "motors": [
                {
                    "id": motor,
                    "position_rotations": self.position[axis],
                    "telemetry_fresh": True,
                    "encoder": "ok",
                    "fault": None,
                    "mode": "idle",
                    "calibration": None,
                    "positioning_ready": True,
                    "lower_limit_rotations": 0,
                    "upper_limit_rotations": 10,
                    "tolerance": 0.001,
                }
                for motor, axis in (("top", "x"), ("bottom", "y"), ("insert", "insert"))
            ],
        }

    def microscope(self):
        return {
            "instance": self.instance,
            "stop_epoch": self.microscope_epoch,
            "camera_session": "camera-a",
            "busy": False,
            "objective_id": self.lens,
            "autofocus_run": {"verified": True},
            "turret_profile": {"id": "turret-a", "digest": "digest-a", "ready": True},
        }

    def move(self, page, target, check):
        check()
        self.moves.append(target)
        self.position.update(target)
        check()

    def command(self, page, action, params, check):
        check()
        self.commands.append((action, params))
        if action == "select_objective":
            self.lens = params["id"]
        check()
        return {}, self.microscope()

    def capture(self, page, check):
        check()
        if self.capture_hook:
            self.capture_hook(check)
        check()
        self.serial += 1
        return {
            "id": f"{self.serial:032x}",
            "captured_at": 1700000000.0 + self.serial,
            "image_url": f"/frame-{self.serial}.png",
            "width": 640,
            "height": 480,
            "position_rotations": dict(self.position),
            "objective": {0: "5x", 2: "20x", 3: "50x"}.get(self.lens),
            "focus": {"status": "unverified"},
            "bindings": {
                "stage_instance": "stage-a",
                "stage_reference_revision": self.revision,
                "camera_session": "camera-a",
                "microscope_instance": self.instance,
                "width": 640,
                "height": 480,
                "image_space": "raw",
                "turret_profile_id": "turret-a",
                "turret_profile_revision": "digest-a",
            },
        }

    def stop(self):
        self.stops.extend(["stage", "microscope"])
        self.epoch += 1
        self.microscope_epoch += 1
        return [{"device": "stage", "ok": True}, {"device": "microscope", "ok": True}]

    def stop_owned(self, page):
        if self.control:
            return self.stop()
        return []


@pytest.fixture
def harness(tmp_path):
    adapter = Adapter()
    return SampleSearchManager(RegistrationProfileStore(tmp_path), adapter, demo=True), adapter


def run(manager, action, data=None):
    manager.start("page", action, data or {})
    job = manager.active
    if job:
        job["thread"].join(3)
        assert not job["thread"].is_alive()
    return manager.state("page")


def test_cancellation_discards_capture_and_never_returns(harness):
    manager, adapter = harness
    entered, release = threading.Event(), threading.Event()

    def wait(check):
        entered.set()
        release.wait(3)
        check()

    adapter.capture_hook = wait
    manager.start("page", "capture", {})
    job = manager.active
    assert entered.wait(2)
    manager.cancel("page")
    release.set()
    job["thread"].join(3)
    state = manager.state("page")
    assert state["operation"]["status"] == "cancelled"
    assert state["observation"] is None
    assert not adapter.moves
    assert adapter.stops == ["stage", "microscope"]


def test_control_loss_never_stops_a_new_holder(harness):
    manager, adapter = harness

    def lost(check):
        adapter.control = False
        check()

    adapter.capture_hook = lost
    state = run(manager, "capture")
    assert state["operation"]["status"] == "failed"
    assert not adapter.stops
    assert state["observation"] is None


def test_stop_requires_no_lease_and_reports_separate_results(harness):
    manager, adapter = harness
    adapter.control = False
    result = manager.stop()
    assert [item["device"] for item in result["stop_results"]] == ["stage", "microscope"]
    assert not adapter.moves


def test_current_height_autofocus_and_objective_require_verified_state(harness):
    manager, adapter = harness
    assert run(manager, "autofocus")["operation"]["status"] == "completed"
    assert adapter.commands[0] == ("autofocus", {"mode": "local", "current_height": True})
    assert run(manager, "objective", {"objective": "50x"})["objective"] == "50x"
    assert not adapter.moves


def test_autofocus_reads_the_stage_while_stop_can_take_the_fence(harness):
    # A device Stop calls cancel(), which takes the fence. A device read under the
    # fence would make that Stop wait for the read.
    manager, adapter = harness
    stage, fence_held = adapter.stage, []

    def fence_free():
        result = []

        def probe():
            result.append(manager.fence.acquire(timeout=1))
            if result[0]:
                manager.fence.release()

        thread = threading.Thread(target=probe)
        thread.start()
        thread.join()
        return result[0]

    def read():
        fence_held.append(not fence_free())
        return stage()

    adapter.stage = read
    assert run(manager, "autofocus")["operation"]["status"] == "completed"
    assert fence_held and not any(fence_held)


def test_external_stage_movement_during_capture_is_not_published(harness):
    manager, adapter = harness

    def moved(check):
        adapter.position["x"] += 0.1
        check()

    adapter.capture_hook = moved
    state = run(manager, "capture")
    assert state["operation"]["status"] == "failed"
    assert "stage moved" in state["operation"]["message"]
    assert state["observation"] is None


@pytest.mark.parametrize("action", ["state", "capture", "calibration/point"])
def test_stop_dispatch_does_not_wait_for_blocked_state_or_admission(harness, action):
    manager, adapter = harness
    manager.state("page")
    entered, release, stopped = threading.Event(), threading.Event(), threading.Event()
    errors = []
    original_stage = adapter.stage

    def blocked_stage():
        snapshot = original_stage()
        entered.set()
        assert release.wait(3)
        # Deliberately return a pre-Stop snapshot; the local generation must fence it.
        return snapshot

    adapter.stage = blocked_stage

    def request():
        try:
            if action == "state":
                manager.state("page")
            elif action == "capture":
                manager.start("page", action, {})
            else:
                manager.mutate(
                    "page", "calibration/point", {"observation_id": "unused", "pixel": [1, 1]}
                )
        except ValueError as error:
            errors.append(str(error))

    def stop():
        manager.stop()
        stopped.set()

    reader = threading.Thread(target=request)
    reader.start()
    assert entered.wait(1)
    stopper = threading.Thread(target=stop)
    stopper.start()
    try:
        assert stopped.wait(0.5), "Stop was blocked by a normal adapter read"
        assert adapter.stops == ["stage", "microscope"]
    finally:
        release.set()
        reader.join(3)
        stopper.join(3)
    assert not reader.is_alive() and not stopper.is_alive()
    assert manager.active is None
    assert not adapter.moves and adapter.serial == 0
    state = manager.state("page")
    assert state["observation"] is None
    assert state["operation"]["status"] == "cancelled"
    if action != "state":
        assert errors and "cancelled" in errors[0]


def test_stop_dispatch_does_not_need_manager_lock(harness):
    manager, adapter = harness
    stopped = threading.Event()

    def stop():
        manager.stop()
        stopped.set()

    with manager.lock:
        worker = threading.Thread(target=stop)
        worker.start()
        assert stopped.wait(0.5)
    worker.join(2)
    assert adapter.stops == ["stage", "microscope"]


@pytest.mark.parametrize("epoch", [None, True, -1, 1.0])
def test_missing_or_invalid_microscope_stop_revision_rejects_admission(harness, epoch):
    manager, adapter = harness
    adapter.microscope_epoch = epoch
    with pytest.raises(ValueError, match="Stop revision"):
        run(manager, "capture")
    assert adapter.serial == 0


def test_microscope_only_stop_invalidates_running_capture(harness):
    manager, adapter = harness

    def stopped(check):
        adapter.microscope_epoch += 1
        check()

    adapter.capture_hook = stopped
    state = run(manager, "capture")
    assert state["operation"]["status"] == "failed"
    assert state["observation"] is None


def test_preview_reports_simulated_focus_and_stop_revision(tmp_path):
    from orchestrator.sample_search.preview import PreviewAcquisition

    adapter = PreviewAcquisition(tmp_path)
    manager = SampleSearchManager(
        RegistrationProfileStore(tmp_path / "profiles"), adapter, demo=True
    )
    state = run(manager, "autofocus")
    assert state["operation"]["status"] == "completed"
    assert adapter.microscope()["autofocus_run"]["verified"]
    manager.stop()
    assert adapter.microscope()["stop_epoch"] == 1
    assert not adapter.microscope()["autofocus_run"]["verified"]


@pytest.mark.parametrize("change", ["uncalibrated", "out_of_bounds", "microscope_busy"])
def test_offset_center_requires_calibrated_bounds_and_idle_microscope(harness, change):
    manager, adapter = harness
    state = run(manager, "capture", {"kind": "offset"})
    original_stage, original_scope = adapter.stage, adapter.microscope

    def stage():
        result = original_stage()
        if change == "uncalibrated":
            result["motors"][0]["positioning_ready"] = False
        elif change == "out_of_bounds":
            result["motors"][0]["upper_limit_rotations"] = 0.5
        return result

    def microscope():
        result = original_scope()
        result["busy"] = change == "microscope_busy"
        return result

    adapter.stage, adapter.microscope = stage, microscope
    expected_error = {
        "uncalibrated": "not ready for positioning",
        "out_of_bounds": "outside calibrated bounds",
        "microscope_busy": "microscope operation",
    }[change]
    with pytest.raises(ValueError, match=expected_error):
        manager.mutate(
            "page",
            "offset/center",
            {"observation_id": state["observation"]["id"], "pixel": [320, 240]},
        )
    assert manager.pages["page"]["calibration"]["offset"]["center"] is None
