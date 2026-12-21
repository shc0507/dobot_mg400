"""HTTP/entrypoint checks with simulated serial, fake servers, and no sockets."""

import signal
import socket
import subprocess
import sys
import threading
from types import SimpleNamespace

import minimalmodbus
import pytest
import serial
from contract_helpers import assert_error, check_contract

from furnace import app as app_module
from furnace import controller as p
from furnace.__main__ import main
from furnace.app import create_app, make_service

THREAD_START = threading.Thread.start


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def wall(self):
        return 1_000_000 + self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture(autouse=True)
def offline(monkeypatch, clock):
    def forbidden(*args, **kwargs):
        raise AssertionError("A furnace HTTP test attempted real I/O or thread startup")

    monkeypatch.setattr(serial, "Serial", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(threading.Thread, "start", forbidden)
    monkeypatch.setattr(p, "time", SimpleNamespace(time=clock.wall, sleep=clock.advance))
    monkeypatch.setattr(
        minimalmodbus, "time", SimpleNamespace(monotonic=clock, sleep=lambda _: None)
    )
    monkeypatch.setattr(minimalmodbus, "_latest_read_times", {})
    monkeypatch.setattr(minimalmodbus, "_serialports", {})


@pytest.fixture
def service(clock):
    value = make_service(demo=True, clock=clock, wall_clock=clock.wall)
    value.start(background=False)
    yield value
    value.close()


def post(client, path, body=None, *, actor="page-test", method="POST", headers=None):
    request_headers = {"X-MG400-Client": actor, **(headers or {})}
    return client.open(
        path, method=method, json={} if body is None else body, headers=request_headers
    )


def test_imports_are_inert():
    code = """
import builtins, os, socket, ssl, threading, serial
from pathlib import Path
def forbidden(*args, **kwargs): raise AssertionError("import side effect")
serial.Serial = socket.socket = threading.Thread.start = os.open = forbidden
Path.write_text = Path.write_bytes = builtins.open = forbidden
import furnace.app
import furnace.__main__
"""
    subprocess.run([sys.executable, "-B", "-c", code], check=True, capture_output=True, timeout=10)


@pytest.mark.parametrize("base", ["/", "/lab/furnace/"])
def test_demo_contract(service, clock, base):
    expired = []
    original = service.lifecycle.lease.on_expire

    def expiry():
        expired.append(True)
        original()

    service.lifecycle.lease.on_expire = expiry
    client = create_app(service, base_path=base).test_client()
    check_contract(
        client,
        advance=clock.advance,
        expiry_count=lambda: len(expired),
        base_path=base,
    )


def test_removed_page_and_legacy_routes_are_not_served(service):
    client = create_app(service, base_path="/heat/").test_client()
    for path in ("/heat/", "/heat/static/app.js", "/heat/api/status", "/heat/video_feed"):
        assert_error(client.get(path), 404)
    for path in ("/heat/api/furnace/apply", "/heat/api/sequence/start", "/heat/api/flow/connect"):
        assert_error(post(client, path), 404)


@pytest.mark.parametrize(
    "path,method,body",
    [
        ("/api/state", "GET", None),
        ("/api/command", "POST", {}),
        ("/api/stop", "POST", {}),
    ],
)
def test_contract_post_checks_are_uniform(service, path, method, body):
    client = create_app(service).test_client()
    if method != "GET":
        assert_error(
            client.open(
                path,
                method=method,
                data="{}",
                content_type="text/plain",
                headers={"X-MG400-Client": "test"},
            ),
            415,
        )
        assert_error(client.open(path, method=method, json={}), 400)


def test_acknowledge_is_a_recovery_command_for_the_lease_holder(service, monkeypatch):
    calls = []
    monkeypatch.setattr(service.lifecycle, "acknowledge", lambda *, client: calls.append(client))
    assert service.describe()["commands"]["acknowledge"]["recovery"] is True
    client = create_app(service).test_client()
    ack = {"action": "acknowledge"}
    assert_error(post(client, "/api/command", ack, actor="page-test"), 409)
    assert post(client, "/api/heartbeat", actor="automation").status_code == 200
    assert_error(post(client, "/api/command", ack, actor="page-test"), 409)
    assert_error(post(client, "/api/command", {**ack, "x": 1}, actor="automation"), 400)
    assert calls == []
    assert post(client, "/api/command", ack, actor="automation").status_code == 202
    assert calls == ["automation"]


def test_gas_channel_stop_needs_no_lease_and_checks_its_channel(service):
    client = create_app(service).test_client()
    assert post(client, "/api/heartbeat", actor="automation").status_code == 200
    reply = post(client, "/api/stop", {"gas_channel": 1}, actor="other")
    assert reply.status_code == 200
    assert reply.get_json()["stop"] in ("confirmed", "unconfirmed")
    assert reply.get_json()["state"]["last_command"]["action"] == "gas_stop"
    for body in ({"gas_channel": 3}, {"gas_channel": True}, {"channel_index": 0}):
        assert_error(post(client, "/api/stop", body, actor="other"), 400)


def test_sequence_commands_preserve_editor_and_gas_plan(service):
    client = create_app(service).test_client()
    body = dict(
        steps=[dict(temperature_c=30, ramp_rate_c_per_min=5, hold_minutes=1, gas={"0": 10})],
        end_gas={"0": 0},
        end_gas_until_c=26,
    )
    assert post(client, "/api/heartbeat").status_code == 200
    for action in ("set_sequence", "start_sequence"):
        assert post(client, "/api/command", {"action": action, **body}).status_code == 202
    state = client.get("/api/state").get_json()
    assert state["busy"] and state["sequence"]["running"]
    assert state["last_command"]["result"] == "ok"
    assert state["flow"]["gas_channels"][0]["target_percent"] == 10
    assert post(client, "/api/stop", actor="bystander").get_json()["stop"] == "confirmed"


def test_stop_stays_available_after_expiry_callback_failure(service, clock):
    client = create_app(service).test_client()
    post(client, "/api/heartbeat", actor="automation")

    def failed():
        raise RuntimeError("expiry failed")

    service.lifecycle.lease.on_expire = failed
    clock.advance(4)
    with pytest.raises(RuntimeError):
        service.lifecycle.lease.poll()
    assert post(client, "/api/stop", actor="other").status_code == 200
    assert post(client, "/api/stop", {"gas_channel": 0}, actor="other").status_code == 200


def test_stop_confirms_by_relay_echo_and_reports_silent_mfc_flow_unverified(service):
    service.lifecycle.connect_flow_controller(
        client=service.lifecycle.lease.acquire("setup")["holder"]
    )
    service.lifecycle.flow_controller.serial.reply_ascii = False
    client = create_app(service).test_client()
    response = post(client, "/api/stop", actor="other")
    assert response.status_code == 200
    assert response.get_json()["stop"] == "confirmed"
    state = response.get_json()["state"]
    assert state["last_command"]["result"] == "stopped"
    assert state["last_command"]["message"] == "MFC flow not readable on gas 1, 2, 3 (unverified)"
    assert all(row["readback"] == "unverified" for row in state["flow"]["gas_channels"])
    assert all(row["actual_percent"] is None for row in state["flow"]["gas_channels"])
    assert all(row["target_percent"] == 0 for row in state["flow"]["gas_channels"])
    valves = state["flow"]["gas_valves"]
    assert all(valve["open"] is False and valve["verified"] for valve in valves)
    gas = post(client, "/api/stop", {"gas_channel": 1}, actor="other").get_json()
    assert gas["stop"] == "confirmed"
    assert gas["state"]["last_command"]["message"] == "MFC flow not readable on gas 2 (unverified)"


def test_stop_without_relay_echo_stays_unconfirmed_with_the_reason(service):
    service.lifecycle.connect_flow_controller(
        client=service.lifecycle.lease.acquire("setup")["holder"]
    )
    serial = service.lifecycle.flow_controller.serial
    serial.reply_ascii = False
    # The silent relay state: the box receives FC05 but sends no echo.
    serial.echo_solenoids = False
    client = create_app(service).test_client()
    reply = post(client, "/api/stop", {"gas_channel": 0}, actor="other").get_json()
    assert reply["stop"] == "unconfirmed"
    assert reply["state"]["last_command"]["result"] == "failed"
    assert reply["state"]["last_command"]["message"] == (
        "Gas stop is unconfirmed: gas 1 relay did not echo the close"
    )


def test_stop_while_locked_names_the_lock_as_the_reason(service):
    service.lifecycle.connect_flow_controller(
        client=service.lifecycle.lease.acquire("setup")["holder"]
    )
    service.lifecycle.flow_controller.serial.reply_ascii = False
    with service.lifecycle._operation_lock:
        service.lifecycle._fail(OSError(5, "Input/output error"))
    client = create_app(service).test_client()
    reply = post(client, "/api/stop", actor="other").get_json()
    assert reply["stop"] == "unconfirmed"
    # Heat and gas are stopped and verified: only the lock keeps the stop unconfirmed.
    assert reply["state"]["run_state_code"] == 1
    assert reply["state"]["last_command"]["message"] == (
        "Output stop is unconfirmed because the service is locked after a fault "
        "([Errno 5] Input/output error). Make sure the controller shows STOP, "
        "then acknowledge the fault"
    )


def test_contract_command_has_completed_id_and_events(service):
    client = create_app(service).test_client()
    post(client, "/api/heartbeat", actor="automation")
    response = post(
        client,
        "/api/command",
        {"action": "apply_setpoint", "temperature_c": 30, "ramp_rate_c_per_min": 5},
        actor="automation",
    )
    assert response.status_code == 202
    result = response.get_json()
    assert result["command_id"] == result["state"]["last_command"]["id"]
    assert result["state"]["last_command"]["result"] == "ok"
    finished = client.get("/api/events").get_json()["events"][-1]
    assert finished["message"] == "Furnace command finished"
    assert finished["fields"]["params"] == {"temperature_c": 30, "ramp_rate_c_per_min": 5}
    assert finished["fields"]["action"] == "apply_setpoint"
    assert finished["fields"]["result"] == "ok" and finished["fields"]["client"]


@pytest.mark.parametrize(
    "body", [[], {"wait_s": 10**1000}, {"wait_s": True}, {"wait_s": float("nan")}]
)
def test_malformed_stop_is_rejected_before_device_access(service, body):
    client = create_app(service).test_client()
    assert_error(post(client, "/api/stop", body), 400)


def test_configuration_errors_do_not_create_a_server_or_service():
    calls = []

    def factory(**kwargs):
        calls.append(kwargs)
        raise AssertionError("unexpected startup")

    with pytest.raises(SystemExit) as result:
        main(
            ["--port", "0", "--demo"],
            environ={},
            service_factory=factory,
            server_factory=factory,
        )
    assert result.value.code == 2 and calls == []


def test_bad_base_path_cleanup_never_opens_configured_devices(monkeypatch):
    with pytest.raises(SystemExit) as result:
        main(
            ["--base-path", "//invalid"],
            environ={
                "MG400_FURNACE_SERIAL": "/dev/must-not-open",
                "MG400_MFC_SERIAL": "/dev/must-not-open-mfc",
            },
            server_factory=lambda *a, **k: (_ for _ in ()).throw(AssertionError("server created")),
        )
    assert result.value.code == 2


def test_cli_demo_signals_stop_and_close_fake_server(service, monkeypatch):
    events = []
    original_start = service.start
    monkeypatch.setattr(service, "start", lambda: original_start(background=False))

    class Server:
        def run(self):
            events.append("run")
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

        def close(self):
            events.append("close")

    def server(app, **options):
        assert options["port"] == 8769 and options["host"] == "127.0.0.1"
        assert options["clear_untrusted_proxy_headers"] is False
        return Server()

    assert (
        main(["--demo"], environ={}, service_factory=lambda **kw: service, server_factory=server)
        == 0
    )
    assert events == ["run", "close"]
    assert service.lifecycle.status()["run_state_code"] == 1


def test_stop_finishes_while_expiry_callback_is_pending(service, clock, monkeypatch):
    monkeypatch.setattr(threading.Thread, "start", THREAD_START)
    entered, release = threading.Event(), threading.Event()
    errors = []
    original = service.lifecycle.lease.on_expire

    def expiry():
        entered.set()
        assert release.wait(2)
        original()

    service.lifecycle.lease.on_expire = expiry
    service.lease.acquire("automation")
    clock.advance(4)

    def poll():
        try:
            service.lease.poll()
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=poll)
    worker.start()
    try:
        assert entered.wait(2)
        response = post(create_app(service).test_client(), "/api/stop", actor="bystander")
        assert response.status_code == 200 and response.get_json()["stop"] == "confirmed"
        assert worker.is_alive()
    finally:
        release.set()
        worker.join(2)
    assert not worker.is_alive() and not errors


def test_stop_repeats_until_confirmed_within_wait_s(service, monkeypatch):
    calls = []
    real = service.lifecycle.stop_sequence

    def flaky():
        status = real()
        calls.append(status)
        if len(calls) == 1:
            status = {**status, "run_state_code": 0}
        return status

    monkeypatch.setattr(service.lifecycle, "stop_sequence", flaky)
    monkeypatch.setattr(app_module, "STOP_RETRY_S", 0)
    assert service.stop("other", 0) == "unconfirmed"
    calls.clear()
    assert service.stop("other", 1) == "confirmed"
    assert len(calls) == 2


@pytest.mark.parametrize(
    "change",
    [
        None,
        "disconnected",
        "locked",
        "fault",
        "flow-unread",
        "flow-silent",
        "flow-nonzero",
        "flow-offset",
        "target-unset",
        "flow-error",
        "valve-open",
        "valve-unverified",
        "duplicate",
    ],
)
def test_gas_channel_stop_confirms_by_relay_echo_and_zero_write(service, monkeypatch, change):
    flow = {
        "connected": True,
        "locked": False,
        "fault": None,
        "error": None,
        "gas_channels": [
            {
                "channel_index": 1,
                "available": True,
                "actual_percent": 0,
                "readback": "measured",
                "target_percent": 0.0,
                "error": None,
            }
        ],
        "gas_valves": [{"channel_index": 1, "open": False, "verified": True}],
    }
    edits = {
        "disconnected": lambda: flow.update(connected=False),
        "locked": lambda: flow.update(locked=True),
        "fault": lambda: flow.update(fault={"code": "unknown"}),
        "flow-unread": lambda: flow["gas_channels"][0].update(available=False, actual_percent=None),
        "flow-silent": lambda: flow["gas_channels"][0].update(readback="unverified"),
        "flow-nonzero": lambda: flow["gas_channels"][0].update(actual_percent=2.5),
        # A closed MFC reads a small signed zero offset: inside the zero band.
        "flow-offset": lambda: flow["gas_channels"][0].update(actual_percent=-1.1),
        "target-unset": lambda: flow["gas_channels"][0].update(target_percent=None),
        "flow-error": lambda: flow["gas_channels"][0].update(error="bad reply"),
        "valve-open": lambda: flow["gas_valves"][0].update(open=True),
        "valve-unverified": lambda: flow["gas_valves"][0].update(verified=False),
        "duplicate": lambda: flow["gas_channels"].append(dict(flow["gas_channels"][0])),
    }
    if change:
        edits[change]()
    monkeypatch.setattr(service.lifecycle, "stop_gas_flow", lambda channel: flow)
    # A flow that the write-only MFC does not report stays unverified: it is no failed stop.
    confirmed = change in (None, "flow-unread", "flow-silent", "flow-offset")
    assert service.stop("other", 0, gas_channel=1) == ("confirmed" if confirmed else "unconfirmed")
    message = service.snapshot()["last_command"]["message"]
    if change in ("flow-unread", "flow-silent"):
        assert message == "MFC flow not readable on gas 2 (unverified)"
    elif change == "flow-offset":
        assert message == "MFC flow measured on gas 2: -1.10 %"
    elif change == "flow-nonzero":
        assert message == "Gas stop is unconfirmed: gas 2 measured flow 2.50 %"
    elif change is None:
        assert message == "MFC flow measured on gas 2: 0.00 %"
    elif change in ("locked", "fault"):
        # The lock is the reason, not one problem among others.
        assert message.startswith("Gas stop is unconfirmed because the service is locked")
        assert message.endswith("then acknowledge the fault")
    elif change:
        assert message.startswith("Gas stop is unconfirmed: ")


def test_probe_gas_box_command_reports_a_silent_relay_board(service):
    client = create_app(service).test_client()
    assert post(client, "/api/heartbeat").status_code == 200
    assert "probe_gas_box" in service.describe()["commands"]
    assert post(client, "/api/command", {"action": "connect_flow"}).status_code == 202
    assert client.get("/api/state").get_json()["flow"]["gas_box"]["state"] == "answering"
    service.lifecycle.flow_controller.serial.echo_solenoids = False
    assert post(client, "/api/command", {"action": "probe_gas_box"}).status_code == 202
    state = client.get("/api/state").get_json()
    assert state["flow"]["gas_box"]["state"] == "silent"
    assert state["last_command"]["result"] == "ok"
    assert not state["locked"]


def test_mfc_identity_read_is_an_any_client_command_with_a_raw_reply_message(service):
    client = create_app(service).test_client()
    spec = service.describe()["commands"]["read_mfc_identity"]
    assert spec["any_client"] is True
    assert spec["params"]["required"] == []
    assert service.describe()["commands"]["inspect_gas_flow"]["any_client"] is False
    assert post(client, "/api/heartbeat").status_code == 200
    assert post(client, "/api/command", {"action": "connect_flow"}).status_code == 202
    service.lifecycle.flow_controller.serial.read_replies = {7: {"RFS": "N00002710"}}
    service.lease.release("page-test")
    body = {"action": "read_mfc_identity", "channel_index": 0}
    response = post(client, "/api/command", body, actor="observer")
    assert response.status_code == 202
    state = response.get_json()["state"]
    assert state["last_command"]["result"] == "ok"
    assert state["last_command"]["message"] == (
        "MFC 07 full scale 100 sccm (RFS answered, RSN silent, RCF silent)"
    )
    identity = state["flow"]["gas_channels"][0]["identity"]
    assert identity["reads"]["RFS"]["raw"] == "N00002710"
    assert state["flow"]["gas_channels"][1]["identity"] is None
    assert service.lease.snapshot()["holder"] is None
    assert not state["locked"]


def test_mfc_identity_read_runs_after_the_request_returns(service, monkeypatch):
    client = create_app(service).test_client()
    refused = post(client, "/api/command", {"action": "read_mfc_identity"}, actor="observer")
    assert refused.status_code == 409
    assert "connect_flow" in refused.get_json()["error"]
    assert post(client, "/api/heartbeat").status_code == 200
    assert post(client, "/api/command", {"action": "connect_flow"}).status_code == 202
    started = []

    class Deferred:
        def __init__(self, target, **kwargs):
            self.target = target
            self.alive = False

        def start(self):
            self.alive = True
            started.append(self)

        def is_alive(self):
            return self.alive

    monkeypatch.setattr(app_module.threading, "Thread", Deferred)
    service._background = True
    original = service.lifecycle.read_mfc_identity

    def read(*args, **kwargs):
        # Lease renewals must not wait for the reads.
        assert not service.lease._lock._is_owned()
        return original(*args, **kwargs)

    monkeypatch.setattr(service.lifecycle, "read_mfc_identity", read)
    body = {"action": "read_mfc_identity"}
    response = post(client, "/api/command", body, actor="observer")
    assert response.status_code == 202
    command_id = response.get_json()["command_id"]
    assert len(started) == 1
    again = post(client, "/api/command", body, actor="observer")
    assert again.status_code == 409
    assert "running" in again.get_json()["error"]
    started[0].target()
    started[0].alive = False
    state = client.get("/api/state").get_json()
    assert state["last_command"]["result"] == "rejected"  # the refused second request
    finished = [
        event["fields"]
        for event in client.get("/api/events").get_json()["events"]
        if event["fields"].get("command_id") == command_id
    ]
    assert finished[-1]["result"] == "ok"
    assert finished[-1]["message_detail"].startswith("MFC 07 full scale 500 sccm")
    rows = state["flow"]["gas_channels"]
    assert [row["identity"]["full_scale_sccm"] for row in rows] == [500.0, 100.0, 500.0]


def test_mfc_raw_read_command_needs_the_lease_and_reports_answered_replies(service):
    client = create_app(service).test_client()
    spec = service.describe()["commands"]["read_mfc_raw"]
    assert spec["any_client"] is False
    assert spec["params"]["required"] == ["channel_index", "commands"]
    assert spec["params"]["properties"]["commands"]["maxItems"] == 700
    assert post(client, "/api/heartbeat").status_code == 200
    assert post(client, "/api/command", {"action": "connect_flow"}).status_code == 202
    service.lifecycle.flow_controller.serial.read_replies = {8: {"RAB": "N0042"}}
    body = {"action": "read_mfc_raw", "channel_index": 1, "commands": ["RAA", "RAB"]}
    refused = post(client, "/api/command", body, actor="observer")
    assert refused.status_code == 409
    denied = post(client, "/api/command", {**body, "commands": ["RST"]})
    assert denied.status_code == 400
    assert "denylist" in denied.get_json()["error"]
    response = post(client, "/api/command", {**body, "timeout": 0.3, "attempts": 2})
    assert response.status_code == 202
    last = response.get_json()["state"]["last_command"]
    assert last["result"] == "ok"
    assert last["message"] == "MFC 08 raw read: 2 of 2 sent, answered: RAB N0042"
    service.lifecycle.flow_controller.serial.reply_ascii = False
    response = post(client, "/api/command", body)
    last = response.get_json()["state"]["last_command"]
    assert last["result"] == "failed"
    assert last["message"].endswith("stopped: the control read RFR was not answered")


def test_mfc_raw_read_is_not_in_the_console_view_or_the_agent_catalog(service):
    from orchestrator.agent_connect.actions import ACTION_SPECS
    from orchestrator.web.workspaces.process import furnace_view

    assert "mfc_raw_read" in service.status()["flow"]
    assert "mfc_raw_read" not in furnace_view(service.status())["flow"]
    assert not [item for item in ACTION_SPECS if "read_mfc_raw" in str(item)]
