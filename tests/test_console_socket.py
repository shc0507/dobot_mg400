"""The console control socket runs the control routes of one page over a WebSocket."""

import base64
import json
import os
import socket

import pytest
from test_console_motion import HOLD, mode, post, sim, stage_ready, wait_for  # noqa: F401
from websockets.sync.client import connect

from mg400.websocket import Connection
from orchestrator.app import create_app
from orchestrator.web.chip_transfer import BEAT_TIMEOUT_S
from orchestrator.web.control_socket import ControlSocket

PAGE = "console-page-a"
SOCKET = "/lab/api/console/socket"
CHIP = "ws/sample-transfer/chip/"
CHIP_BEAT = "/api/console/" + CHIP + "heartbeat"


@pytest.fixture
def served(sim):  # noqa: F811
    control = ControlSocket(
        create_app(sim.service, base_path="/lab"), host="127.0.0.1", port=0, base_path="/lab/"
    ).start()
    sim.port = control.port
    yield sim
    control.close()


def handshake(port, *, path=SOCKET, query=f"client={PAGE}", origin=None, upgrade=True):
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    lines = [f"GET {path}?{query} HTTP/1.1", f"Host: 127.0.0.1:{port}"]
    if upgrade:
        key = base64.b64encode(os.urandom(16)).decode()
        lines += ["Upgrade: websocket", "Connection: Upgrade", f"Sec-WebSocket-Key: {key}"]
        lines.append("Sec-WebSocket-Version: 13")
    if origin is not None:
        lines.append(f"Origin: {origin}")
    sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
    rfile, wfile = sock.makefile("rb"), sock.makefile("wb")
    status = int(rfile.readline().split()[1])
    while rfile.readline() not in (b"\r\n", b""):
        pass
    if status != 101:
        sock.close()
        return status, None
    return status, Connection(sock, rfile, wfile, client=True)


def call(connection, path, body, seq=1):
    connection.send_text(json.dumps({"seq": seq, "path": path, "body": body}))
    return json.loads(connection.receive())


def test_socket_runs_stage_holds_for_the_page_that_opened_it(served):
    motor = stage_ready(served)[0]
    status, connection = handshake(served.port)
    assert status == 101
    hold = {"id": HOLD, "motor": motor, "direction": "cw", "speed": 0.25}
    reply = call(connection, "/api/console/ws/motion/stage/hold", hold)
    assert reply["seq"] == 1 and reply["status"] == 200
    assert reply["body"] == {"outcome": "accepted"} and isinstance(reply["t"], float)
    wait_for(lambda: mode(served, motor) == "continuous")
    reply = call(connection, "/api/console/ws/motion/stage/release", {"id": HOLD}, seq=2)
    assert (reply["seq"], reply["status"]) == (2, 200)
    wait_for(lambda: mode(served, motor) == "idle")
    # The socket acts for its own page only. Another page has no control.
    _, other = handshake(served.port, query="client=console-page-b")
    reply = call(
        other, "/api/console/ws/motion/stage/hold", {**hold, "id": "hold-fedcba9876543210"}
    )
    assert reply["status"] == 409 and "Take control" in reply["body"]["error"]


def test_socket_stops_need_no_control(served):
    _, connection = handshake(served.port, query="client=console-page-b")
    reply = call(connection, "/api/console/stop/stage", {})
    assert reply["status"] == 200 and reply["body"]["device"] == "stage"
    reply = call(connection, "/api/dashboard/motion", {}, seq=2)
    assert reply["status"] == 202 and "operation_id" in reply["body"]
    for seq, action in ((3, "heat"), (4, "gas")):
        reply = call(connection, f"/api/dashboard/{action}", {"confirmed": True}, seq=seq)
        assert reply["status"] == 202 and "operation_id" in reply["body"]
    reply = call(connection, "/api/dashboard/heat", {}, seq=5)
    assert reply["status"] == 400


def test_socket_sends_other_requests_back_to_http(served):
    _, connection = handshake(served.port)
    reply = call(connection, "/api/console/control/stage/take", {})
    assert reply["status"] == 404 and "HTTP" in reply["body"]["error"]
    reply = call(connection, "/api/console/stop/stage", [], seq=2)
    assert reply["status"] == 400
    # A message without a whole-number seq closes the socket.
    connection.send_text(json.dumps({"seq": "1", "path": "/api/dashboard/motion", "body": {}}))
    assert connection.receive() is None and connection.close_received == 1007


@pytest.mark.parametrize(
    "options,status",
    [
        ({"origin": "http://other.example"}, 403),
        ({"query": "client="}, 400),
        ({"query": ""}, 400),
        ({"upgrade": False}, 426),
        ({"path": "/lab/api/console/state"}, 404),
    ],
)
def test_socket_handshake_refuses_other_sites_and_plain_requests(served, options, status):
    assert handshake(served.port, **options)[0] == status


def test_socket_accepts_the_console_origin(served):
    status, connection = handshake(served.port, origin=f"http://127.0.0.1:{served.port}")
    assert status == 101
    connection.close()


def _chip_browser(served, page=PAGE):
    # The WebSocket implementation answers server pings even while the page sends no JSON.
    url = f"ws://127.0.0.1:{served.port}{SOCKET}?client={page}"
    origin = f"http://127.0.0.1:{served.port}"
    return connect(url, origin=origin, proxy=None, ping_interval=None, close_timeout=1)


def _chip_heartbeat(browser, status=200, *, detach=False, **fields):
    body = {"detach": True} if detach else {}
    browser.send(json.dumps({"seq": 2 if detach else 1, "path": CHIP_BEAT, "body": body, **fields}))
    assert json.loads(browser.recv(timeout=2))["status"] == status


def _start_transfer(served):
    def run(action, payload, emit, cancelled):
        wait_for(cancelled, timeout=12)
        return {"status": "stopped", "held": False, "chip_at": "trench"}

    manager = served.service.chip_transfer
    manager.bench.run = run
    result = post(served, CHIP + "start", {"direction": "out", "revision": manager.revision})
    assert result.status_code == 200, result.data
    assert manager.run["status"] == "running"
    return manager


def _check_watchdog_stop(manager):
    wait_for(
        lambda: not manager.active() and not manager.stopping and manager.holder is None,
        timeout=BEAT_TIMEOUT_S + 2,
    )
    assert manager.run["code"] == "CANCELLED"
    assert manager.stops == {"robot": "confirmed", "stage": "confirmed"}


def test_chip_transfer_survives_suspended_page_timers_until_socket_disconnect(served):
    assert post(served, CHIP + "take").status_code == 200
    with _chip_browser(served) as browser:
        _chip_heartbeat(browser)
        manager = _start_transfer(served)
        first = manager.beat
        wait_for(lambda: manager.beat - first > BEAT_TIMEOUT_S, timeout=BEAT_TIMEOUT_S + 3)
        assert manager.holder == PAGE and manager.run["status"] == "running"
    _check_watchdog_stop(manager)


def test_chip_transfer_stops_without_pongs_even_with_another_page_connected(served):
    assert post(served, CHIP + "take").status_code == 200
    _, connection = handshake(served.port)
    try:
        assert call(connection, CHIP_BEAT, {})["status"] == 200
        # This client stops reading frames and thus sends no more pongs.
        manager = _start_transfer(served)
        with _chip_browser(served, "console-page-b") as other, _chip_browser(served) as stale:
            _chip_heartbeat(other, 409)
            _chip_heartbeat(stale, 409, control_epoch="previous-boot:1")
            _check_watchdog_stop(manager)
    finally:
        connection.abort()


def test_old_chip_socket_cannot_renew_a_new_take_by_the_same_page(served):
    assert post(served, CHIP + "take").status_code == 200
    with _chip_browser(served) as browser:
        _chip_heartbeat(browser)
        assert post(served, CHIP + "release").status_code == 200
        assert post(served, CHIP + "take").status_code == 200
        manager = _start_transfer(served)
        first = manager.beat
        _check_watchdog_stop(manager)
        assert manager.beat == first


def test_chip_socket_detach_ends_renewal_while_the_browser_stays_open(served):
    assert post(served, CHIP + "take").status_code == 200
    with _chip_browser(served) as browser:
        _chip_heartbeat(browser)
        manager = _start_transfer(served)
        first = manager.beat
        wait_for(lambda: manager.beat > first, timeout=BEAT_TIMEOUT_S)
        _chip_heartbeat(browser, detach=True)
        _check_watchdog_stop(manager)
