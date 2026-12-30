"""Chip Transfer coordination, leases and private worker protocol. No device I/O."""

import importlib.util
import json
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Blueprint, Flask

from labkit.errors import ServiceError
from orchestrator.web import chip_transfer as chip
from orchestrator.web.chip_bridge import ChipBridge
from orchestrator.web.chip_preview import ChipPreview
from orchestrator.web.workspaces.sample_transfer import register

PAGE = "chip-panel-test"


def wait_for(condition):
    deadline = time.monotonic() + 3
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.fixture
def panel():
    service = SimpleNamespace(demo=True)
    manager = service.chip_transfer = chip.ChipTransfer(service, ChipPreview(delay=0))
    app = Flask(__name__)
    bp = Blueprint("transfer", __name__)
    register(bp, service)
    app.register_blueprint(bp)
    app.register_error_handler(ServiceError, lambda exc: (exc.message, exc.status))
    client = app.test_client()
    client.environ_base["HTTP_X_MG400_CLIENT"] = PAGE

    def post(action, status=200, **data):
        reply = client.post("/chip/" + action, json=data)
        assert reply.status_code == status, reply.data
        wait_for(lambda: not manager.active())
        return client.get("/chip/state").get_json()

    post("take")
    yield manager, client, post
    manager.holder = None


def test_late_heartbeat_cannot_restore_control_before_watchdog_runs(panel):
    manager, client, _ = panel
    with manager.lock:
        manager.beat -= chip.BEAT_TIMEOUT_S + 1
        expired = manager.beat
        response = client.post("/chip/heartbeat", json={})
        assert response.status_code == 409
        assert manager.beat == expired


def test_chip_number_belongs_to_one_frame_and_one_holder(panel):
    manager, client, post = panel
    state = post("tray")
    frame = state["frame"]
    assert len(frame["chips"]) == 3 and "xy" not in frame["chips"][0]
    url = "/chip/frame/" + frame["id"]
    assert client.get(url).data.startswith(b"\xff\xd8")
    client.environ_base["HTTP_X_MG400_CLIENT"] = "observer"
    post("take", 409)
    assert not post("tray", 409)["mine"]
    client.environ_base["HTTP_X_MG400_CLIENT"] = PAGE
    second = post("tray")
    assert client.get(url).status_code == 404
    args = dict(direction="in", revision=second["revision"], selection=1, frame=frame["id"])
    post("start", 409, **args)
    args["frame"] = second["frame"]["id"]
    post("start", 400, xy=[1, 2], **args)
    post("start", 409, **{**args, "selection": True})
    post("start", 409, **{**args, "selection": 99})
    post("start", 400, **{**args, "direction": "out"})
    assert post("start", **args)["run"]["chip_at"] == "trench"
    post("start", 409, **args)
    assert manager.bench.trench == 1


def test_changed_chip_keeps_both_images_until_reset(panel):
    _, client, post = panel
    view = post("tray")
    original = view["frame"]["id"]
    state = post("start", direction="in", frame=original, selection=3, revision=view["revision"])
    assert state["run"]["code"] == "CHIP_CHANGED"
    assert state["previous_frame"]["id"] == original and state["frame"]["id"] != original
    assert client.get("/chip/frame/" + original).status_code == 200
    assert post("reset")["previous_frame"] is None
    assert client.get("/chip/frame/" + original).status_code == 404


def test_incomplete_results_require_visual_review(panel):
    manager, _, post = panel
    manager.bench.run = lambda *args: {"status": "done", "result": {}}
    state = post("start", direction="out", revision=manager.revision)
    assert state["run"]["review_required"] and "tray" in state["run"]["message"]


def test_stopped_transfer_keeps_evidence_and_one_private_resume(panel):
    manager, _, post = panel
    manager.service.agent_api = SimpleNamespace(
        status=lambda: dict(session={"id": "private-id", "user_name": "Mark"}, simulated=True),
        active_session_id=lambda: "private-id",
    )
    post("recovery", enabled=False)  # Exercise manual recovery with an active Account.
    view = post("tray")
    stop = post(
        "start", direction="in", frame=view["frame"]["id"], selection=2, revision=view["revision"]
    )
    assert stop["run"]["resume_allowed"] and stop["blocked"]
    assert stop["account"]["signer"] == "Mark"
    assert "private-id" not in json.dumps(stop) and "token" not in stop["run"]
    post("release", 409)
    post("reset", 409)
    checked = post("inspect")
    assert checked["run"]["id"] == stop["run"]["id"] and checked["run"]["resume_allowed"]
    assert post("resume", revision=checked["revision"])["run"]["chip_at"] == "trench"
    post("resume", 409, revision=manager.revision)
    state = post("start", direction="out", revision=manager.revision)
    assert state["run"]["chip_at"] == "tray"
    empty = post("start", direction="out", revision=manager.revision)
    assert empty["run"]["code"] == "NO_TRENCH_CHIP"
    assert not empty["run"]["resume_allowed"]


def test_stop_without_control_fences_old_request_and_unknown_reply(panel):
    manager, client, post = panel
    stale = manager.revision
    client.post("/chip/stop")
    post("start", 409, direction="out", revision=stale)
    entered = threading.Event()

    def run(action, payload, emit, cancelled):
        entered.set()
        wait_for(cancelled)
        raise OSError("socket closed")

    manager.bench.run = run
    client.post("/chip/start", json={"direction": "out", "revision": manager.revision})
    assert entered.wait(1)
    client.environ_base.pop("HTTP_X_MG400_CLIENT")
    assert client.post("/chip/stop").status_code == 200
    wait_for(lambda: not manager.active() and not manager.stopping)
    assert manager.blocked() and manager.run["status"] == "unknown"
    assert manager.stops == {"robot": "confirmed", "stage": "confirmed"}
    assert not manager.run["resume_allowed"]


def test_restart_blocks_replay_and_retains_saved_record(tmp_path):
    service = SimpleNamespace(demo=False)
    worker = ChipBridge(None)
    assert not chip.ChipTransfer(service, worker).available()
    record = tmp_path / "latest.json"
    record.write_text(json.dumps({"status": "running", "id": "older", "resume_allowed": True}))
    manager = chip.ChipTransfer(service, worker, tmp_path)
    state = manager.state(PAGE)
    assert state["blocked"] and state["run"]["id"] == "older"
    assert state["run"]["status"] == "unknown" and not state["run"]["resume_allowed"]
    with pytest.raises(ServiceError):
        manager.take(PAGE)


class Control:
    def __init__(self):
        self.mine = set()
        self.refuse = None

    def control(self, page):
        assert page == chip.BENCH
        return [dict(device=d, mine=True, state="held") for d in self.mine]

    def take(self, name, page):
        if self.refuse == name:
            raise ServiceError(409, "busy")
        self.mine.add(name)

    def release(self, name, page):
        self.mine.remove(name)

    def stop(self, name):
        return {"outcome": "pending" if name == "stage" else "confirmed"}


def test_partial_control_rollback_and_loss_cancels_without_retake(tmp_path):
    console = Control()
    worker = SimpleNamespace(available=lambda: True)
    manager = chip.ChipTransfer(SimpleNamespace(console=console), worker)
    manager.path = tmp_path / "latest.json"
    console.refuse = "robot"
    with pytest.raises(ServiceError):
        manager.take(PAGE)
    assert not console.mine
    console.refuse = None
    manager.take(PAGE)
    assert console.mine == set(chip.DEVICES)
    started = threading.Event()

    def run(action, payload, emit, cancelled):
        emit({"phase": "tray_pick"})
        started.set()
        wait_for(cancelled)
        return {"status": "unknown"}

    worker.run = run
    manager.action(PAGE, "start", dict(direction="out", revision=manager.revision), "8082")
    assert started.wait(1)
    manager.admit("stage")
    with pytest.raises(ServiceError):
        manager.admit("robot", setup=True)
    console.mine.remove("vision")
    wait_for(lambda: not manager.active() and not manager.stopping)
    assert "vision" not in console.mine and not manager.run["resume_allowed"]
    assert manager.stops == {"robot": "confirmed", "stage": "pending"}
    with pytest.raises(ServiceError):
        manager.admit("robot")
    assert json.loads(manager.path.read_text())["status"] == "unknown"
    manager.holder = None


def test_worker_sends_events_and_only_bench_jpegs(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "chip_transfer_bridge", Path(__file__).parents[1] / "scripts/chip_transfer_bridge.py"
    )
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    root = tmp_path / "bench"
    root.mkdir()
    jpeg = root / "frame.jpg"
    jpeg.write_bytes(b"\xff\xd8frame")
    with pytest.raises(ValueError):
        bridge.pack_frame({"path": str(jpeg)}, root / "other")

    def run(action, payload, emit, cancelled):
        assert action == "tray" and payload == {} and not cancelled()
        emit({"phase": "capture"})
        return dict(status="done", frame={"path": str(jpeg), "kind": "tray"})

    client, server = socket.socketpair()
    with client, server:
        client.settimeout(2)
        thread = threading.Thread(
            target=bridge.serve, args=(server, SimpleNamespace(run=run), root)
        )
        thread.start()
        client.sendall(b'{"action":"tray","payload":{}}\n')
        with client.makefile("rb") as stream:
            assert json.loads(stream.readline())["event"]["phase"] == "capture"
            frame = json.loads(stream.readline())["result"]["frame"]
            assert frame["image"] and "path" not in frame
        thread.join(2)
        assert not thread.is_alive()
