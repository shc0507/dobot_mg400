"""Simulated Chip Transfer decisions through the Console, with no hardware or network."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Blueprint, Flask

from labkit.errors import ServiceError
from orchestrator.web import chip_transfer as chip
from orchestrator.web.chip_preview import ChipPreview
from orchestrator.web.workspaces.sample_transfer import register

PAGE = "mark-preview"
SOLUTION = "The empty cup and trench reading agree. Retry alignment once."


def answer(choice="resume", solution=SOLUTION):
    return dict(
        text=json.dumps({"choice": choice, "solution": solution}),
        input_tokens=22,
        output_tokens=6,
        cost_usd=0.003,
    )


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    session = dict(id="session-private", user_name="Mark")
    api = SimpleNamespace(
        status=lambda: dict(session=session, simulated=False),
        active_session_id=lambda: session["id"],
        complete=Mock(return_value=answer()),
    )
    console = SimpleNamespace(
        control=lambda _: [dict(device=d, mine=True, state="held") for d in chip.DEVICES],
        stop=lambda _: {"outcome": "confirmed"},
    )
    bench = Mock()
    bench.available.return_value = True
    service = SimpleNamespace(console=console, agent_api=api)
    monkeypatch.setattr(chip, "background", lambda *a: None)
    manager = service.chip_transfer = chip.ChipTransfer(service, bench, tmp_path)
    monkeypatch.setattr(chip, "background", lambda target, *a: target(*a))
    manager.holder = PAGE
    manager.beat = chip.time.monotonic()
    app = Flask(__name__)
    bp = Blueprint("transfer", __name__)
    register(bp, service)
    app.register_blueprint(bp)
    app.register_error_handler(ServiceError, lambda exc: (exc.message, exc.status))
    client = app.test_client()
    client.environ_base["HTTP_X_MG400_CLIENT"] = PAGE

    def start():
        res = client.post("/chip/start", json=dict(direction="out", revision=manager.revision))
        assert res.status_code == 200
        return res.get_json()["run"]

    return SimpleNamespace(
        manager=manager,
        client=client,
        session=session,
        send=api.complete,
        bench=bench.run,
        start=start,
    )


def alignment(emit, **changes):
    emit(dict(phase="recover", held=False, chip_at="trench"))
    original = dict(
        status="stopped",
        code="SERVO",
        message="Cup alignment needs correction.",
        held=False,
        chip_at="trench",
        resume_allowed=True,
        auto_resume_allowed=True,
        token="one-use-only",
        snapshot=dict(pressure_hpa=-10, stage_y_rot=0.11, private="secret"),
    )
    return {**original, **changes}


def test_signed_recovery_concise_result_and_persistent_log(fixture, tmp_path):
    f = fixture

    def bench(action, payload, emit, cancelled):
        if action == "out":
            return alignment(emit)
        assert action == "resume" and payload == dict(
            token="one-use-only", direction="out", automatic=True
        )
        f.manager.admit("robot")
        return dict(
            status="done",
            message="Released at tray.",
            held=False,
            chip_at="tray",
            result=dict(tray_place=[1, 2]),
        )

    f.bench.side_effect = bench
    run = f.start()
    assert run["status"] == "done" and run["recovery"]["tokens"] == 28
    assert f.send.call_count == 1 and f.bench.call_count == 2
    request = f.send.call_args.kwargs
    assert request["session_id"] == "session-private"
    facts = json.loads(request["messages"][1]["content"])
    assert facts["choices"] == ["review", "resume"] and facts["measurements"] == {
        "pressure_hpa": -10,
        "stage_y_rot": 0.11,
    }
    assert f.client.post("/chip/reset", json={}).status_code == 200
    report = f.client.get("/chip/history?handler=ai").get_json()
    [incident] = report["incidents"]
    assert incident["run_id"] == run["id"] and incident["signer"] == "Mark"
    assert incident["outcome"] == "resolved"
    assert incident["steps"][-1]["detail"] == "Released at tray."
    assert report["groups"][0]["solution"] == SOLUTION
    assert report["summary"]["completed"] == 1 and report["summary"]["tokens"] == 28
    assert report["summary"]["cost"] == 0.003
    assert (
        f.client.post(
            "/chip/history/SERVO", json={"status": "patch_candidate", "notes": "Check the cup."}
        ).status_code
        == 200
    )
    for fmt in ("csv", "json"):
        data = f.client.get("/chip/history." + fmt).data.decode()
        assert SOLUTION in data and "Check the cup." in data
        assert all(key not in data for key in ("one-use-only", "session-private", "secret"))
    assert f.client.get("/chip/history?limit=abc").status_code == 400
    assert f.client.get("/chip/history?all_rows=1").status_code == 400
    assert (
        f.client.post("/chip/history/SERVO", json={"status": "bad", "notes": ""}).status_code == 400
    )
    assert f.client.post("/chip/recovery", json={"enabled": False}).status_code == 200
    other = chip.ChipTransfer(f.manager.service, f.manager.bench, tmp_path)
    assert not other.recovery.enabled and other.recovery.history.report()["total"] == 1


@pytest.mark.parametrize(
    "cause",
    [
        "stop",
        "expiry",
        "operator",
        "lease",
        "unknown",
        "conflict",
        "disabled",
        "worker",
        "malformed",
        "duplicate",
        "one_word",
        "injected",
        "gateway",
    ],
)
def test_rejected_and_stale_agent_decisions_never_move(fixture, cause):
    f = fixture

    def stopped(action, payload, emit, cancelled):
        result = alignment(emit)
        if cause == "unknown":
            result.update(status="unknown", code="COMMAND_UNKNOWN")
        if cause == "conflict":
            result.update(held=True)
        if cause == "worker":
            result.update(auto_resume_allowed=False)
        return result

    f.bench.side_effect = stopped
    if cause == "disabled":
        assert f.client.post("/chip/recovery", json={"enabled": False}).status_code == 200

    def decide(**kwargs):
        if cause == "stop":
            f.manager.cancel()
        if cause == "expiry":
            f.session["id"] = "different"
        if cause == "lease":
            f.manager.service.console.control = lambda _: []
        if cause == "gateway":
            raise OSError("gw-private-error")
        if cause == "malformed":
            return answer(solution="gw-private-error")
        if cause == "duplicate":
            return {"text": '{"choice":"review","choice":"resume","solution":"Unexpected."}'}
        if cause == "one_word":
            return {"text": "resume"}
        if cause == "injected":
            return {"text": '{"choice":"resume","solution":"Retry.","coordinates":[0,0]}'}
        if cause == "operator":
            return answer("review", "Check cup.")
        return answer()

    f.send.side_effect = decide
    run = f.start()
    assert f.bench.call_count == 1 and f.send.call_count == int(cause != "disabled")
    assert run["status"] in ("unknown", "stopped")
    assert run["recovery"]["outcome"] in ("review", "unknown")
    assert "gw-private" not in json.dumps(run)
    if cause == "stop":
        assert not run["resume_allowed"]


def test_recheck_never_restarts_pickup(fixture):
    f = fixture
    f.send.return_value = answer("recheck", "Reinspect the empty groove.")

    def inspect(action, payload, emit, cancelled):
        if action == "out":
            emit(dict(phase="trench_reference"))
            return dict(
                status="stopped",
                code="NO_TRENCH_CHIP",
                held=False,
                chip_at="trench",
                message="No chip.",
            )
        assert action == "inspect" and payload == {"automatic": True}
        return dict(status="done", message="View updated.", held=False, chip_at="tray")

    f.bench.side_effect = inspect
    run = f.start()
    assert (
        run["status"] == "stopped"
        and run["code"] == "NO_TRENCH_CHIP"
        and run["chip_at"] == "trench"
    )
    assert run["recovery"]["outcome"] == "review" and f.bench.call_count == 2
    assert f.send.call_count == 1


def test_repeat_failure_only_gets_review(fixture):
    f = fixture
    f.bench.side_effect = lambda a, p, emit, c: alignment(emit)
    f.start()
    assert f.send.call_count == 2 and f.bench.call_count == 2
    assert json.loads(f.send.call_args.kwargs["messages"][1]["content"])["choices"] == ["review"]
    report = f.client.get("/chip/history").get_json()
    assert report["summary"]["transfers"] == 1
    assert report["incidents"][-1]["outcome"] == "failed"


def test_program_and_signed_preview_history_images(fixture):
    f = fixture
    m = f.manager
    m.bench = ChipPreview(delay=0, insert_rotations=28.189)
    m.service.demo = m.demo = m.recovery.demo = True
    c = f.client
    frame = c.post("/chip/tray", json={}).get_json()["frame"]
    run = c.post(
        "/chip/start",
        json=dict(direction="in", frame=frame["id"], selection=2, revision=m.revision),
    ).get_json()["run"]
    assert run["status"] == "done" and run["action"] == "resume"
    report = c.get("/chip/history").get_json()
    assert report["summary"]["program"] == 1 and report["summary"]["ai"] == 1
    assert report["summary"]["resolved"] == 2 and report["summary"]["transfers"] == 1
    [servo, insert] = report["incidents"]
    assert insert["snapshot"]["insert_rot"] == 28.189
    url = "/chip/history/" + str(servo["id"]) + "/image"
    assert c.get(url).mimetype == "image/jpeg"
    assert c.post("/chip/history/clear-images", json={}).get_json()["removed"] == 1
    assert c.get(url).status_code == 404
    assert c.get("/chip/history").get_json()["total"] == 2
    f.send.assert_not_called()
