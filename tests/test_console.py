"""Lab Console relay, lease rules, stop, events and readiness with in-process fakes."""

import copy
import re
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from labkit.errors import ServiceError
from labkit.events import EventLog
from orchestrator.app import OrchestratorService, create_app
from orchestrator.clients import SERVICES
from orchestrator.web import console as console_module

PRIVATE = "private-stage-service-token-0123456789"


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Timed out")


class Device:
    """A fake contract service with one lease, commands and an event log."""

    def __init__(self, name):
        self.name = name
        self.lock = threading.Lock()
        self.holder = None
        self.calls = []
        self.fail = {}
        self.replies = {}
        self.events = []
        self.seq = 0
        self.state = {
            "connected": True,
            "busy": False,
            "locked": False,
            "fault": None,
            "demo": True,
            "syncing": True,
            "feedback_fresh": True,
            "robot_error": False,
            "stop_unconfirmed": False,
        }
        self.commands = {
            "move": {"params": {"type": "object"}, "any_client": False},
            "clear": {"params": {"type": "object"}, "any_client": True},
            "start_sync": {"params": {"type": "object"}, "any_client": False},
        }

    def event(self, level, message, ts, **fields):
        self.seq += 1
        self.events.append(
            {"seq": self.seq, "ts_unix": ts, "level": level, "message": message, "fields": fields}
        )

    def _maybe_fail(self, call):
        error = self.fail.get(call)
        if error is not None:
            raise error

    def adapter(self, identity):
        device = self

        class Adapter:
            def __init__(self):
                self.identity = identity
                self.timeout = 2

            def describe(self):
                device.calls.append(("describe", identity))
                return {
                    "contract": 1,
                    "demo": True,
                    "lease_seconds": 3,
                    "commands": device.commands,
                }

            def state(self):
                with device.lock:
                    return {
                        **copy.deepcopy(device.state),
                        "lease": {"holder": device.holder, "remaining_s": 3},
                        "controller_id": device.holder,
                    }

            def owned(self, state):
                return state["lease"]["holder"] == identity

            def acquire(self):
                device.calls.append(("acquire", identity))
                device._maybe_fail("acquire")
                with device.lock:
                    if device.holder not in (None, identity):
                        raise ServiceError(409, "Another client holds the control lease.")
                    device.holder = identity

            def heartbeat(self):
                device.calls.append(("renew", identity))
                device._maybe_fail("renew")
                with device.lock:
                    if device.holder != identity:
                        raise RuntimeError("Service lease was lost.")

            def run(self, action, *, timeout, **params):
                device.calls.append(("run", identity, action))
                device._maybe_fail("run")
                return {}

            def release(self):
                device.calls.append(("release", identity))
                with device.lock:
                    if device.holder not in (None, identity):
                        raise ServiceError(409, "Another client holds the control lease.")
                    device.holder = None

            def command(self, action, **params):
                device.calls.append(("command", identity, action, params))
                device._maybe_fail("command")
                spec = device.commands[action]
                with device.lock:
                    if not spec["any_client"] and device.holder != identity:
                        raise ServiceError(409, "Another client holds the control lease.")
                return {"command_id": "c-1", "state": self.state()}

            def stop(self):
                device.calls.append(("stop", identity))
                device._maybe_fail("stop")
                return {"stop": "confirmed"}

            def events(self, since=0):
                return {
                    "events": [e for e in device.events if e["seq"] > since],
                    "next": device.seq,
                }

            def request(self, path, data=None):
                # Operator routes: a POST needs this identity's lease.
                device.calls.append(("request", identity, path, data))
                device._maybe_fail("request")
                with device.lock:
                    if data is not None and device.holder != identity:
                        raise ServiceError(
                            409, "Acquire the control lease before sending a command."
                        )
                return copy.deepcopy(device.replies.get(path, {"command_id": "op-1"}))

            def gas_stop(self, channel):
                return {"ok": False}

            def close(self):
                device.calls.append(("close", identity))

        return Adapter()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Console test attempted real I/O")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "bind", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)


class Clock:
    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value


@pytest.fixture
def rig(tmp_path):
    recipes = tmp_path / "recipes"
    recipes.mkdir()
    devices = {name: Device(name) for name in SERVICES}
    clock = Clock()

    def factory(required, identity):
        return {name: devices[name].adapter(identity) for name in required}

    service = OrchestratorService(
        settings={
            "MG400_ORCH_STAGE_TOKEN": PRIVATE,
            "MG400_ORCH_STAGE_URL": "http://private.invalid:9876",
            "MG400_CONSOLE_COMMIT": "abc1234",
        },
        recipes_dir=recipes,
        demo=True,
        client_factory=factory,
        clock=clock,
    ).start(background=False)
    app = create_app(service, base_path="/lab")
    yield SimpleNamespace(
        service=service, devices=devices, app=app, client=app.test_client(), clock=clock
    )
    service.close()


def headers(page="console-page-a"):
    result = {}
    if page:
        result["X-MG400-Client"] = page
    return result


def post(rig, path, data=None, page="console-page-a"):
    return rig.client.post(
        "/lab/api/console/" + path, json={} if data is None else data, headers=headers(page)
    )


def test_console_fonts_are_local_with_system_fallbacks():
    """New translated text can use system fonts without rebuilding the bundled subset."""
    web = Path(console_module.__file__).parent
    css = (web / "static/console/shell.css").read_text(encoding="utf-8")
    body = re.search(r"body\s*\{[^}]*font-family:\s*([^;]+)", css)
    assert body is not None
    family = body.group(1)
    for fallback in ("system-ui", '"PingFang SC"', '"Microsoft YaHei"', "sans-serif"):
        assert family.index('"WuLab Sans SC"') < family.index(fallback)
    for weight in (400, 600, 700):
        assert (web / f"static/console/wulab-sans-sc-{weight}.woff2").stat().st_size < 120_000
        assert f'url("wulab-sans-sc-{weight}.woff2")' in css


def test_shell_and_apis_need_no_token(rig):
    page = rig.client.get("/lab/")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "STOP ALL MOTION" in text and "abc1234" in text
    for name in ("overview", "motion", "cameras", "twin", "process"):
        assert f'data-workspace="{name}"' in text
        assert rig.client.get(f"/lab/console-static/{name}.js").status_code == 200
    assert 'id="ws-twin"' in text
    assert 'id="ws-sample-transfer"' in text
    assert 'src="/lab/console-static/sample-transfer.js"' in text
    assert 'src="/lab/console-static/twin.js"' in text
    assert 'href="/lab/console-static/twin.css"' in text
    assert rig.client.get("/lab/console-static/twin.css").status_code == 200
    assert 'href="/lab/chip"' in text and rig.client.get("/lab/chip").status_code == 200
    assert PRIVATE not in text and "lc-token" not in text
    assert "Access-Control-Allow-Origin" not in page.headers
    # Only the proxy names a camera port; without it the streams use this origin.
    assert "data-camera-port" not in text
    proxied = rig.client.get("/lab/", headers={"X-MG400-Camera-Port": "8081"})
    assert 'data-camera-port="8081"' in proxied.get_data(as_text=True)
    for value in ("80", "8081 x", "99999", '8081"'):
        page = rig.client.get("/lab/", headers={"X-MG400-Camera-Port": value})
        assert "data-camera-port" not in page.get_data(as_text=True)
    assert rig.client.get("/lab/console-static/shell.js").status_code == 200
    font = rig.client.get("/lab/console-static/wulab-sans-sc-600.woff2")
    assert font.status_code == 200 and font.mimetype == "font/woff2"
    assert rig.client.get("/lab/console-static/..%2Fconsole.py").status_code == 404
    assert rig.client.get("/lab/console-static/Shell.py").status_code == 404
    assert rig.client.get("/lab/dashboard/", headers=headers()).status_code == 404
    assert rig.client.get("/lab/api/console/state").status_code == 200
    foreign = rig.client.get(
        "/lab/api/console/state", headers={**headers(), "Origin": "http://foreign.invalid"}
    )
    assert foreign.status_code == 200


def test_motion_and_sample_search_load_their_own_helpers_before_each_workspace(rig):
    html = rig.client.get("/lab/").get_data(as_text=True)
    for workspace, helpers in {
        "motion": ("ruler", "stage-map", "arm-view"),
        "sample-search": (
            "sample-search-jog",
            "sample-search-matching",
            "sample-search-scan",
            "sample-search-profiles",
            "sample-search-window",
        ),
    }.items():
        start = html.index(f'src="/lab/console-static/{workspace}.js"')
        for helper in helpers:
            path = f"/lab/console-static/{helper}.js"
            assert html.count(f'src="{path}"') == 1
            assert html.index(f'src="{path}"') < start
            assert rig.client.get(path).status_code == 200


def test_state_reports_frame_data_without_secrets(rig):
    response = rig.client.get("/lab/api/console/state", headers=headers())
    assert response.status_code == 200
    body = response.get_json()
    assert body["console"]["commit"] == "abc1234"
    assert [item["id"] for item in body["workspaces"]] == [
        "overview",
        "motion",
        "cameras",
        "process",
        "sample-search",
        "sample-transfer",
        "twin",
        "agent-connect",
        "account",
        "position-finder",
    ]
    assert "readiness" not in body
    assert PRIVATE not in response.get_data(as_text=True)
    assert "Access-Control-Allow-Origin" not in response.headers


def test_take_relay_and_release_use_one_fresh_console_identity(rig):
    stage = rig.devices["stage"]
    stage.state["instance"] = "stage-process"
    response = post(rig, "control/stage/take")
    assert response.status_code == 200
    holder = response.get_json()["control"]["holder"]
    assert holder.startswith("console-control-") and stage.holder == holder
    sent = post(rig, "command/stage", {"action": "move", "params": {"motor": 1}})
    assert sent.status_code == 202 and sent.get_json()["outcome"] == "accepted"
    assert sent.get_json()["instance"] == "stage-process"
    assert sent.get_json()["client"] == holder
    assert ("command", holder, "move", {"motor": 1}) in stage.calls
    released = post(rig, "control/stage/release")
    assert released.get_json()["result"] == "released"
    assert stage.holder is None and ("close", holder) in stage.calls


def test_take_never_takes_over_another_holder(rig):
    stage = rig.devices["stage"]
    stage.holder = "stage-panel"
    response = post(rig, "control/stage/take")
    assert response.status_code == 409
    assert stage.holder == "stage-panel"
    assert not any(call[0] == "release" for call in stage.calls)
    assert rig.service.console.control() == []


def test_a_second_page_cannot_take_or_release_this_pages_control(rig):
    assert post(rig, "control/robot/take").status_code == 200
    assert post(rig, "control/robot/take", page="console-page-b").status_code == 409
    assert post(rig, "control/robot/release", page="console-page-b").status_code == 409
    other = post(rig, "command/robot", {"action": "move"}, page="console-page-b")
    assert other.status_code == 409 and "Take control" in other.get_json()["error"]
    state = rig.client.get("/lab/api/console/state", headers=headers("console-page-b"))
    assert [item["mine"] for item in state.get_json()["control"]] == [False]


def test_relay_allows_only_described_commands_and_no_lease_actions(rig):
    assert post(rig, "control/stage/take").status_code == 200
    for action in ("unknown", "start_sync", "release"):
        response = post(rig, "command/stage", {"action": action})
        assert response.status_code == 400
    assert post(rig, "command/stage", {"action": "move", "extra": 1}).status_code == 400
    assert post(rig, "command/stage", {"action": "move", "params": []}).status_code == 400
    assert post(rig, "command/nope", {"action": "move"}).status_code == 404
    assert not any(call[0] == "command" for call in rig.devices["stage"].calls)


def test_any_client_command_needs_no_control(rig):
    response = post(rig, "command/furnace", {"action": "clear"})
    assert response.status_code == 202
    assert rig.devices["furnace"].holder is None
    refused = post(rig, "command/furnace", {"action": "move"})
    assert refused.status_code == 409
    assert not any(
        call[0] == "command" and call[2] == "move" for call in rig.devices["furnace"].calls
    )


def test_unknown_command_outcome_is_reported_and_never_retried(rig):
    stage = rig.devices["stage"]
    assert post(rig, "control/stage/take").status_code == 200
    stage.fail["command"] = ServiceError(0, "Service request failed: timed out")
    response = post(rig, "command/stage", {"action": "move"})
    assert response.status_code == 502 and response.get_json()["outcome"] == "unknown"
    assert sum(call[0] == "command" for call in stage.calls) == 1
    stage.fail["command"] = ServiceError(409, "The service is locked.")
    refused = post(rig, "command/stage", {"action": "move"})
    assert refused.status_code == 409 and refused.get_json()["outcome"] == "refused"
    stage.fail["command"] = ServiceError(400, "Distance must be a number.")
    invalid = post(rig, "command/stage", {"action": "move"})
    assert invalid.status_code == 400
    assert invalid.get_json() == {"outcome": "refused", "error": "Distance must be a number."}


def test_stop_needs_no_control_and_is_sent_once(rig):
    stage = rig.devices["stage"]
    stage.holder = "stage-panel"
    response = post(rig, "stop/stage", page="console-page-z")
    assert response.get_json() == {"device": "stage", "outcome": "confirmed"}
    assert stage.holder == "stage-panel"
    assert not any(call[0] in {"acquire", "describe"} for call in stage.calls)
    stage.fail["stop"] = TimeoutError()
    unknown = post(rig, "stop/stage")
    assert unknown.get_json()["outcome"] == "unknown"
    assert sum(call[0] == "stop" for call in stage.calls) == 2


def test_heartbeat_renews_and_missing_heartbeat_releases_after_3_s(rig, monkeypatch):
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    stage = rig.devices["stage"]
    holder = post(rig, "control/stage/take").get_json()["control"]["holder"]
    assert post(rig, "heartbeat").status_code == 200
    wait_for(lambda: ("renew", holder) in stage.calls)
    # A heartbeat from another page renews nothing.
    count = sum(call[0] == "renew" for call in stage.calls)
    post(rig, "heartbeat", page="console-page-b")
    time.sleep(0.05)
    assert sum(call[0] == "renew" for call in stage.calls) == count
    rig.clock.value += 2.9
    time.sleep(0.05)
    assert stage.holder == holder
    rig.clock.value += 0.2
    wait_for(lambda: stage.holder is None)
    assert ("release", holder) in stage.calls
    assert rig.service.console.control() == []


def lease_calls(device, holder):
    return [
        call[:3] if call[0] == "run" else call[0]
        for call in device.calls
        if call[1] == holder and call[0] in {"run", "release"}
    ]


def test_robot_release_disables_the_arm_before_it_ends_control(rig):
    robot = rig.devices["robot"]
    holder = post(rig, "control/robot/take").get_json()["control"]["holder"]
    released = post(rig, "control/robot/release")
    assert released.get_json()["result"] == "released"
    assert lease_calls(robot, holder) == [("run", holder, "disable"), "release"]
    # Other devices release without a disable.
    stage = rig.devices["stage"]
    other = post(rig, "control/stage/take").get_json()["control"]["holder"]
    post(rig, "control/stage/release")
    assert lease_calls(stage, other) == ["release"]


def test_missing_heartbeat_disables_the_robot_before_it_ends_control(rig, monkeypatch):
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    robot = rig.devices["robot"]
    holder = post(rig, "control/robot/take").get_json()["control"]["holder"]
    rig.clock.value += 3.1
    wait_for(lambda: robot.holder is None)
    assert lease_calls(robot, holder) == [("run", holder, "disable"), "release"]
    assert rig.service.console.control() == []


def test_robot_release_ends_control_when_the_disable_fails(rig):
    robot = rig.devices["robot"]
    holder = post(rig, "control/robot/take").get_json()["control"]["holder"]
    robot.fail["run"] = RuntimeError("Reply timed out; command delivery may be unknown.")
    released = post(rig, "control/robot/release")
    assert released.get_json()["result"] == "unconfirmed"
    assert lease_calls(robot, holder) == [("run", holder, "disable"), "release"]
    assert robot.holder is None and rig.service.console.control() == []


def test_lost_lease_is_never_reacquired_or_released_for_the_new_holder(rig):
    stage = rig.devices["stage"]
    holder = post(rig, "control/stage/take").get_json()["control"]["holder"]
    stage.holder = "stage-panel"
    post(rig, "heartbeat")
    wait_for(lambda: rig.service.console.control() == [])
    assert stage.holder == "stage-panel"
    assert ("release", holder) not in stage.calls
    assert sum(call[0] == "acquire" for call in stage.calls) == 1


def test_page_close_and_release_all_release_only_console_leases(rig):
    post(rig, "control/stage/take")
    post(rig, "control/furnace/take", page="console-page-b")
    rig.devices["robot"].holder = "robot-panel"
    closed = post(rig, "release-page")
    assert closed.get_json()["results"] == {"stage": "released"}
    assert rig.devices["furnace"].holder is not None
    everything = post(rig, "release-all")
    assert everything.get_json()["results"] == {"furnace": "released"}
    assert rig.devices["robot"].holder == "robot-panel"


def test_release_all_keeps_leases_lent_to_a_run(rig):
    holder = post(rig, "control/stage/take").get_json()["control"]["holder"]
    lent = rig.service.console.lend("console-page-a", ["stage"])
    assert post(rig, "release-all").get_json()["results"] == {}
    assert post(rig, "release-page").get_json()["results"] == {}
    assert rig.devices["stage"].holder == holder
    lent["stage"].close()
    assert post(rig, "release-all").get_json()["results"] == {"stage": "released"}


def test_close_releases_lent_leases_after_the_run_drains(rig):
    post(rig, "control/stage/take")
    lent = rig.service.console.lend("console-page-a", ["stage"])

    class Runner:
        closed = False

        def shutdown(self, reason):
            lent["stage"].close()
            self.closed = True

        def wait_closed(self, timeout=30):
            return self.closed

        def hold(self, reason):
            pass

    rig.service.current = Runner()
    rig.service.close()
    assert rig.devices["stage"].holder is None


def test_ambiguous_take_cleans_up_its_own_identity_once(rig):
    stage = rig.devices["stage"]
    stage.fail["acquire"] = ServiceError(0, "Service request failed: reset")
    response = post(rig, "control/stage/take")
    assert response.status_code == 502
    assert [call[0] for call in stage.calls if call[0] in {"acquire", "release"}] == [
        "acquire",
        "release",
    ]
    assert rig.service.console.control() == []


def test_events_are_stored_newest_first_and_kept_after_service_restart(rig):
    rig.devices["stage"].event("info", "Stage moved", 10.0, action="move", result="ok")
    rig.devices["robot"].event("warning", "Robot alarm " + PRIVATE, 12.0)
    rig.devices["stage"].event("error", "Stage fault", 11.0)
    console = rig.service.console

    def collect():
        for name in ("robot", "stage"):
            console.pull_events(name, rig.service.console_client(name, "console-test"))

    collect()
    rows = console.event_report()["events"]
    service_rows = [row for row in rows if row["service"] != "runs"]
    assert [row["message"] for row in service_rows] == [
        "Robot alarm [redacted]",
        "Stage fault",
        "Stage moved",
    ]
    assert service_rows[-1]["fields"] == {"action": "move", "result": "ok"}
    collect()
    assert len([row for row in console.event_report()["events"] if row["service"] != "runs"]) == 3
    stage = rig.devices["stage"]
    stage.events, stage.seq = [], 0
    stage.event("info", "Restarted", 20.0)
    collect()
    stage_rows = console.event_report(device="stage")["events"]
    assert [row["message"] for row in stage_rows] == ["Restarted", "Stage fault", "Stage moved"]
    last = max(row["id"] for row in console.event_report()["events"])
    stage.event("info", "Later", 21.0)
    collect()
    assert [row["message"] for row in console.event_report(since=last)["events"]] == ["Later"]


def test_event_instance_finds_fast_restart_with_a_higher_sequence(rig):
    console = rig.service.console
    source = EventLog(instance="stage-before", clock=lambda: 10.0)
    calls = []

    def read(since=0, *, instance=None):
        calls.append((since, instance))
        return source.since(since, instance=instance)

    adapter = SimpleNamespace(events=read)
    for number in range(2):
        source.add("info", f"Before {number}")
    console.pull_events("stage", adapter)
    source = EventLog(instance="stage-after", clock=lambda: 10.0)
    for number in range(4):
        source.add("info", f"After {number}")
    console.pull_events("stage", adapter)
    console.pull_events("stage", adapter)
    assert calls == [(0, None), (2, "stage-before"), (4, "stage-after")]
    rows = console.event_report(device="stage")["events"]
    assert len(rows) == 6
    assert {(row["instance"], row["seq"]) for row in rows} == {
        (instance, seq)
        for instance, count in (("stage-before", 2), ("stage-after", 4))
        for seq in range(1, count + 1)
    }
    assert len([row for row in rows if row["seq"] == 1 and row["ts_unix"] == 10]) == 2
    notices = [
        event
        for event in rig.service.events.since()["events"]
        if event["message"] == "Device service restarted."
    ]
    assert len(notices) == 1
    assert notices[0]["fields"]["instance"] == "stage-after"


def test_event_replay_deduplicates_by_instance_and_sequence_without_timestamp(rig):
    console = rig.service.console
    source = EventLog(instance="stage-process", clock=lambda: 10.0)
    source.add("info", "Original")
    report = source.since()
    console._merge("stage", report)
    report["events"][0].update(ts_unix=20.0, message="Repeated")
    console._merge("stage", report)
    rows = console.event_report(device="stage")["events"]
    assert [(row["message"], row["ts_unix"]) for row in rows] == [("Original", 10.0)]


def test_event_replay_gap_is_retained_once_in_existing_history(rig):
    console = rig.service.console
    source = EventLog(maxlen=2, instance="stage-process")
    for number in range(3):
        source.add("info", f"Event {number}")
    adapter = SimpleNamespace(events=source.since)
    console.pull_events("stage", adapter)
    console.pull_events("stage", adapter)
    console._merge("runs", rig.service.events.since())
    notices = [
        row
        for row in console.event_report()["events"]
        if row["message"] == "Device event history has a gap."
    ]
    assert len(notices) == 1
    assert notices[0]["level"] == "warning"
    assert notices[0]["fields"] == {
        "device": "stage",
        "instance": "stage-process",
        "since": 0,
        "oldest": 2,
        "gap_reason": "history_evicted",
    }


def test_rehearsal_console_profile_adds_events_only():
    from orchestrator.rehearsal import _DemoClient

    class Owner:
        _condition = threading.Condition()
        _active = True
        _operations = 0

    class Adapter:
        identity, timeout = "console-x", 2

        def events(self, since=0):
            return {"events": [], "next": 0}

        def close(self):
            pass

    runner = _DemoClient(Owner(), Adapter())
    with pytest.raises(AttributeError):
        runner.events
    console = _DemoClient(Owner(), Adapter(), profile="console")
    assert console.events() == {"events": [], "next": 0}
    with pytest.raises(AttributeError):
        console.renew
    with pytest.raises(ValueError):
        _DemoClient(Owner(), Adapter(), profile="other")


def test_workspace_registry_needs_unique_ids_and_both_titles():
    from orchestrator.web.workspaces import Workspace, discover

    workspaces = discover()
    assert [(item.id, item.order) for item in workspaces] == [
        ("overview", 0),
        ("motion", 20),
        ("cameras", 30),
        ("process", 40),
        ("sample-search", 45),
        ("sample-transfer", 50),
        ("twin", 60),
        ("agent-connect", 90),
        ("account", 95),
        ("position-finder", 100),
    ]
    legacy = next(item for item in workspaces if item.id == "position-finder")
    assert legacy.title == {"en": "Optional", "zh": "可选"}
    assert callable(legacy.register) and legacy.script and legacy.style
    with pytest.raises(ValueError):
        Workspace(id="Bad Id", order=1, title={"en": "x", "zh": "x"})
    with pytest.raises(ValueError):
        Workspace(id="good", order=1, title={"en": "x"})


def test_commit_reads_a_setting_or_the_checkout_head(tmp_path):
    assert console_module.deployed_commit({"MG400_CONSOLE_COMMIT": " 1234567 "}) == "1234567"
    git = tmp_path / ".git"
    (git / "refs/heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs/heads/main").write_text("0123456789abcdef0123456789abcdef01234567\n")
    assert console_module.deployed_commit({}, tmp_path) == "0123456"
    assert console_module.deployed_commit({}, tmp_path / "missing") == "unknown"


def test_proxy_root_redirects_to_the_console():
    from pathlib import Path

    caddy = (Path(__file__).parents[1] / "config/proxy/Caddyfile").read_text()
    assert "\tredir / /lab/ 302\n" in caddy
    assert caddy.index("redir / /lab/") < caddy.index("handle /lab/*")


def test_an_unconfigured_service_stays_not_configured_across_refreshes():
    from orchestrator.devices import Devices
    from orchestrator.web.backend import Dashboard

    reads = threading.Event()

    def client(name, identity):
        if name == "robot":
            assert reads.wait(3)
        return None

    def summary():
        raise RuntimeError("No summary in this test.")

    service = SimpleNamespace(
        settings={},
        demo=False,
        dashboard_configured=lambda name: name == "robot",
        console_client=client,
        dashboard_summary=summary,
    )
    service.devices = Devices(service)
    dashboard = Dashboard(service)
    try:
        dashboard.refresh()
        wait_for(lambda: service.devices.get("microscope")["phase"] == "unconfigured")
        for _ in range(5):
            dashboard.refresh()
            phases = {card["id"]: card["phase"] for card in dashboard.snapshot()["services"]}
            assert phases["microscope"] == "unconfigured"
            # A configured service shows loading until its first read settles.
            assert phases["robot"] == "loading"
            wait_for(lambda: not dashboard.reading)
    finally:
        reads.set()
        service.devices.close()
        wait_for(lambda: not dashboard.threads)


AGENT = "agent-bench"


def test_agent_holder_names_the_user_and_host_when_the_take_sends_them(rig):
    response = rig.client.post(
        "/lab/api/console/control/stage/take",
        json={},
        headers={**headers(AGENT), "X-MG400-Agent-User": "bruce@olares"},
    )
    holder = response.get_json()["control"]["holder"]
    assert re.fullmatch(r"agent-bench-bruce@olares-[0-9a-f]{12}", holder)
    assert rig.devices["stage"].holder == holder
    post(rig, "control/stage/release", page=AGENT)
    # An invalid label is left out: the old identity form still works.
    response = rig.client.post(
        "/lab/api/console/control/stage/take",
        json={},
        headers={**headers(AGENT), "X-MG400-Agent-User": "a b@c"},
    )
    assert re.fullmatch(r"agent-bench-[0-9a-f]{12}", response.get_json()["control"]["holder"])
    post(rig, "control/stage/release", page=AGENT)


def test_agent_page_idles_after_10_min_and_the_console_renews_its_leases(rig, monkeypatch):
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    stage = rig.devices["stage"]
    taken = post(rig, "control/stage/take", page=AGENT).get_json()["control"]
    holder = taken["holder"]
    assert re.fullmatch(r"agent-bench-[0-9a-f]{12}", holder) and stage.holder == holder
    assert taken["idle_left_s"] == 600
    # No page beat: the console renews the agent lease itself.
    rig.clock.value += 1.0
    wait_for(lambda: ("renew", holder) in stage.calls)
    rig.clock.value += 590
    time.sleep(0.05)
    assert stage.holder == holder
    # Any agent request stamps the beat.
    assert post(rig, "command/stage", {"action": "move"}, page=AGENT).status_code == 202
    rig.clock.value += 590
    time.sleep(0.05)
    assert stage.holder == holder
    rig.clock.value += 11
    wait_for(lambda: stage.holder is None)
    assert ("release", holder) in stage.calls and rig.service.console.control() == []


def test_agent_state_reads_count_as_activity(rig, monkeypatch):
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    stage = rig.devices["stage"]
    holder = post(rig, "control/stage/take", page=AGENT).get_json()["control"]["holder"]
    for _ in range(2):
        rig.clock.value += 590
        assert (
            rig.client.get("/lab/api/console/state/stage", headers=headers(AGENT)).status_code
            == 200
        )
        time.sleep(0.05)
        assert stage.holder == holder
    rig.clock.value += 590
    assert rig.client.get("/lab/api/console/events", headers=headers(AGENT)).status_code == 200
    rig.clock.value += 590
    time.sleep(0.05)
    assert stage.holder == holder


def test_a_slow_robot_end_does_not_stop_agent_renewals(rig, monkeypatch):
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    robot, stage = rig.devices["robot"], rig.devices["stage"]
    gate = threading.Event()
    monkeypatch.setattr(robot, "_maybe_fail", lambda call: gate.wait(3) if call == "run" else None)
    post(rig, "control/robot/take")
    holder = post(rig, "control/stage/take", page=AGENT).get_json()["control"]["holder"]
    # The browser page goes away: its robot end waits in the disable.
    rig.clock.value += 3.1
    wait_for(lambda: any(call[0] == "run" for call in robot.calls))
    count = sum(call == ("renew", holder) for call in stage.calls)
    rig.clock.value += 1.0
    wait_for(lambda: sum(call == ("renew", holder) for call in stage.calls) > count)
    gate.set()
    wait_for(lambda: robot.holder is None)


def test_watcher_survives_a_failed_pass(rig, monkeypatch):
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    console = rig.service.console
    original, failures = console._watch_once, []

    def flaky():
        if not failures:
            failures.append(1)
            raise RuntimeError("boom")
        original()

    monkeypatch.setattr(console, "_watch_once", flaky)
    stage = rig.devices["stage"]
    post(rig, "control/stage/take")
    rig.clock.value += 3.1
    wait_for(lambda: stage.holder is None)
    assert failures == [1]


def test_stage_release_stops_the_stage_before_it_ends_control(rig, monkeypatch):
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    stage = rig.devices["stage"]
    for close in (
        lambda: post(rig, "control/stage/release"),
        lambda: rig.clock.__setattr__("value", rig.clock.value + 3.1),
    ):
        holder = post(rig, "control/stage/take").get_json()["control"]["holder"]
        stage.calls.clear()
        close()
        wait_for(lambda: stage.holder is None)
        names = [call[0] for call in stage.calls if call[0] in {"stop", "release"}]
        assert names == ["stop", "release"], names
        assert ("release", holder) in stage.calls


def test_a_lent_stage_refuses_page_holds(rig):
    post(rig, "control/stage/take", page=AGENT)
    rig.service.console.lend(AGENT, ["stage"])
    with pytest.raises(ServiceError, match="run is using"):
        rig.service.console.stage_hold(AGENT, "h-1", "x", 1, 1)


def test_agent_lease_lost_during_renewal_is_never_reacquired(rig, monkeypatch):
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    stage = rig.devices["stage"]
    holder = post(rig, "control/stage/take", page=AGENT).get_json()["control"]["holder"]
    stage.holder = "stage-panel"
    rig.clock.value += 1.0
    wait_for(lambda: rig.service.console.control() == [])
    assert stage.holder == "stage-panel" and ("release", holder) not in stage.calls
    assert sum(call[0] == "acquire" for call in stage.calls) == 1


def test_agent_page_names_are_checked(rig):
    response = post(rig, "control/stage/take", page="agent-" + "x" * 65)
    assert response.status_code == 400
    assert post(rig, "control/stage/take", page="agent-a b").status_code == 400
    assert rig.devices["stage"].holder is None


def test_state_route_reads_one_device_without_a_lease(rig):
    stage = rig.devices["stage"]
    response = rig.client.get("/lab/api/console/state/stage", headers=headers(AGENT))
    body = response.get_json()
    assert response.status_code == 200 and body["device"] == "stage"
    assert body["state"]["connected"] is True and body["control"] is None
    assert not any(call[0] in {"acquire", "renew"} for call in stage.calls)
    holder = post(rig, "control/stage/take", page=AGENT).get_json()["control"]["holder"]
    body = rig.client.get("/lab/api/console/state/stage", headers=headers(AGENT)).get_json()
    assert body["control"]["holder"] == holder and body["control"]["mine"] is True
    other = rig.client.get("/lab/api/console/state/stage").get_json()
    assert other["control"]["mine"] is False
    assert rig.client.get("/lab/api/console/state/nope").status_code == 404


def test_lent_devices_refuse_page_commands_but_accept_stops(rig, monkeypatch):
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    stage = rig.devices["stage"]
    holder = post(rig, "control/stage/take", page=AGENT).get_json()["control"]["holder"]
    with pytest.raises(ServiceError, match="Take control of these devices first: robot"):
        rig.service.console.lend(AGENT, ["stage", "robot"])
    assert rig.service.console.control()[0]["lent"] is False
    lent = rig.service.console.lend(AGENT, ["stage"])
    refused = post(rig, "command/stage", {"action": "move"}, page=AGENT)
    assert refused.status_code == 409 and "run is using" in refused.get_json()["error"]
    assert post(rig, "control/stage/release", page=AGENT).status_code == 409
    assert post(rig, "stop/stage", page=AGENT).get_json()["outcome"] == "confirmed"
    # A lent session never idles out, and the borrowed adapter never releases the lease.
    rig.clock.value += 700
    time.sleep(0.05)
    lent["stage"].acquire()
    lent["stage"].release()
    assert stage.holder == holder
    lent["stage"].close()
    assert rig.service.console.control()[0]["lent"] is False
    assert post(rig, "command/stage", {"action": "move"}, page=AGENT).status_code == 202


def test_history_skips_read_noise_and_writes_a_heartbeat(monkeypatch):
    from types import SimpleNamespace

    from orchestrator import devices as devices_module

    class Store:
        def __init__(self):
            self.rows = []

        def add_device_state(self, device, ts, phase, row, state):
            self.rows.append((ts, state))

        def prune_devices(self, before):
            pass

    store, clock = Store(), SimpleNamespace(value=1000.0)
    monkeypatch.setattr(devices_module, "time", SimpleNamespace(time=lambda: clock.value))
    devices = devices_module.Devices(SimpleNamespace(store=store))
    motor = {"id": "top", "position": 1.0, "measured_speed": 0.0, "switch_raw": 1014}
    lease = {"holder": None, "remaining_s": 3.0}
    state = {"connected": True, "busy": False, "fault": None, "lease": lease, "motors": [motor]}

    def read(seconds, **motor_values):
        clock.value += seconds
        entry = devices._entry(
            "ready",
            state={**state, "seq": clock.value, "motors": [{**motor, **motor_values}]},
            describe={},
        )
        devices._record("stage", entry)
        return len(store.rows)

    assert read(0) == 1
    # Ages, raw counts, lease countdowns and encoder jitter write no row.
    noise = {"position": 1.000244, "measured_speed": -0.0005, "switch_raw": 1016}
    assert read(20, **noise, telemetry_age_ms=59) == 1
    state["lease"] = {**lease, "remaining_s": 1.0}
    assert read(20, **noise) == 1
    # A real move writes a row, at most one each 10 s.
    assert read(1, position=1.5) == 2
    assert read(1, position=2.0) == 2
    assert read(10, position=2.0) == 3
    assert store.rows[-1][1]["motors"][0]["position"] == 2.0
    # Without a change, one heartbeat row each 5 min shows the reader still runs.
    assert read(devices_module.HEARTBEAT_S - 1, position=2.0) == 3
    assert read(1, position=2.0) == 4
    assert store.rows[-1][0] - store.rows[-2][0] == devices_module.HEARTBEAT_S


def test_history_rows_leave_out_the_last_command_output():
    from types import SimpleNamespace

    from orchestrator import devices as devices_module

    rows = []
    store = SimpleNamespace(
        add_device_state=lambda device, ts, phase, row, state: rows.append(state),
        prune_devices=lambda before: None,
    )
    devices = devices_module.Devices(SimpleNamespace(store=store))
    last = {"id": "7", "action": "detect", "client": "c", "result": "ok", "output": {"big": 1}}
    state = {"connected": True, "busy": False, "fault": None, "last_command": last}
    devices._record("vision", devices._entry("ready", state=state, describe={}))
    assert rows == [{**state, "last_command": {k: v for k, v in last.items() if k != "output"}}]
    assert state["last_command"]["output"] == {"big": 1}


def test_history_route_keeps_state_changes_and_samples_values(rig, monkeypatch):
    from orchestrator import devices as devices_module

    stage = rig.devices["stage"]
    devices = rig.service.devices

    def rows():
        response = rig.client.get("/lab/api/console/history?device=stage", headers=headers())
        assert response.status_code == 200
        return response.get_json()["states"]

    devices.fresh("stage")
    assert [row["row"]["busy"] for row in rows()] == [False]
    stage.state = {**stage.state, "position": 1.0, "ts_unix": 5.0}
    devices.fresh("stage")
    assert len(rows()) == 1  # A value change waits for the 10 s sample time.
    stage.state = {**stage.state, "busy": True}
    devices.fresh("stage")
    assert [row["row"]["busy"] for row in rows()] == [True, False]
    assert rows()[0]["state"]["position"] == 1.0
    monkeypatch.setattr(devices_module, "SAMPLE_S", 0.0)
    stage.state = {**stage.state, "sampled_at": 6.0, "seq": 9}
    devices.fresh("stage")
    assert len(rows()) == 2  # Read-time fields alone write no row.
    stage.state = {**stage.state, "position": 2.0}
    devices.fresh("stage")
    assert len(rows()) == 3
    response = rig.client.get("/lab/api/console/history?device=nope", headers=headers())
    assert response.status_code == 404


def test_a_fresh_read_that_times_out_never_returns_the_old_row(monkeypatch):
    from types import SimpleNamespace

    from orchestrator import devices as devices_module

    devices = devices_module.Devices(SimpleNamespace(store=None))
    # No reader runs, so no read starts after the call.
    monkeypatch.setattr(devices, "start", lambda: None)
    devices.entries["robot"] = devices._entry(
        "ready", state={"connected": True}, describe={}, observed=devices.clock()
    )
    assert devices.get("robot")["phase"] == "ready"
    assert devices.fresh("robot", timeout=0.05)["phase"] == "stale"


def test_stop_all_works_before_the_shell_script_runs(rig):
    text = rig.client.get("/lab/").get_data(as_text=True)
    early = text.index('"/lab" + "/api/dashboard/motion"')
    assert text.index('id="lc-stop-all"') < early < text.index("console-static/shell.js")
    # The early handler's request is a valid STOP ALL MOTION.
    response = rig.client.post(
        "/lab/api/dashboard/motion", json={}, headers={"X-MG400-Client": "console-loading"}
    )
    assert response.status_code == 202


RECORDING = "0123456789abcdef0123456789abcdef"


def recording_rig(rig, monkeypatch):
    """The page holds the stage and the microscope; the microscope records for this lease."""
    monkeypatch.setattr(console_module, "WATCH_INTERVAL_S", 0.01)
    scope = rig.devices["microscope"]
    scope.commands["stop_recording"] = {"params": {"type": "object"}, "any_client": False}
    post(rig, "control/stage/take")
    holder = post(rig, "control/microscope/take").get_json()["control"]["holder"]
    with scope.lock:
        scope.state["recording"] = {"id": RECORDING, "client": holder, "status": "recording"}
    rig.service.devices.start()
    session = rig.service.console.sessions["microscope"]
    wait_for(lambda: session.recording is not None)
    return scope, holder


def renewals(device, holder):
    return sum(call == ("renew", holder) for call in device.calls)


def test_a_hidden_page_keeps_its_recording_and_the_console_renews_the_lease(rig, monkeypatch):
    scope, holder = recording_rig(rig, monkeypatch)
    # A hidden tab beats once per minute. The stage keeps the 3 s timeout.
    for _ in range(3):
        count = renewals(scope, holder)
        rig.clock.value += 60
        wait_for(lambda: renewals(scope, holder) > count)
        time.sleep(0.05)
        assert scope.holder == holder
        assert rig.devices["stage"].holder is None
        assert post(rig, "heartbeat").status_code == 200
    assert not any(call[0] == "command" for call in scope.calls)


def test_a_short_gap_keeps_the_recording_and_3_s_returns_after_it(rig, monkeypatch):
    scope, holder = recording_rig(rig, monkeypatch)
    rig.clock.value += 10
    time.sleep(0.05)
    assert scope.holder == holder
    post(rig, "heartbeat")
    # The operator stops the recording: the 3 s timeout applies again.
    with scope.lock:
        scope.state["recording"] = {"id": RECORDING, "client": holder, "status": "completed"}
    session = rig.service.console.sessions["microscope"]
    wait_for(lambda: session.recording["status"] == "completed")
    rig.clock.value += 3.1
    wait_for(lambda: scope.holder is None)
    ended = rig.client.get("/lab/api/console/state", headers=headers()).get_json()
    assert ended["control_ended"]["microscope"] == "No browser heartbeat for 3 s."


def test_a_long_gap_finalizes_the_recording_before_the_release(rig, monkeypatch):
    scope, holder = recording_rig(rig, monkeypatch)
    rig.clock.value += 121
    wait_for(lambda: any(call[0] == "command" for call in scope.calls))
    stops = [call for call in scope.calls if call[0] == "command"]
    assert stops == [("command", holder, "stop_recording", {"recording_id": RECORDING})]
    # The console keeps the lease while the service finalizes.
    with scope.lock:
        scope.state["recording"]["status"] = "finalizing"
    for _ in range(2):
        count = renewals(scope, holder)
        rig.clock.value += 1
        wait_for(lambda: renewals(scope, holder) > count)
        assert scope.holder == holder
    assert [item["state"] for item in rig.service.console.control()] == ["finalizing"]
    with scope.lock:
        scope.state["recording"]["status"] = "completed"
    wait_for(lambda: scope.holder is None)
    assert ("release", holder) in scope.calls
    assert sum(call[0] == "command" for call in scope.calls) == 1
    message = "No browser heartbeat for 120 s. The recording was stopped and finalized."
    beat = post(rig, "heartbeat").get_json()
    assert beat["control_ended"]["microscope"] == message
    # Only this page reads it, for 10 min, and a new take clears it.
    other = rig.client.get("/lab/api/console/state", headers=headers("console-page-b"))
    assert other.get_json()["control_ended"] == {}
    post(rig, "control/microscope/take")
    assert "microscope" not in post(rig, "heartbeat").get_json()["control_ended"]
    rig.clock.value += 601
    assert post(rig, "heartbeat").get_json()["control_ended"] == {}


def test_a_long_gap_releases_at_once_when_the_stop_is_refused(rig, monkeypatch):
    scope, holder = recording_rig(rig, monkeypatch)
    scope.fail["command"] = ServiceError(409, "Recording has not started or is already stopping")
    rig.clock.value += 121
    wait_for(lambda: scope.holder is None)
    message = "No browser heartbeat for 120 s. The recording ended without a summary."
    assert post(rig, "heartbeat").get_json()["control_ended"]["microscope"] == message
