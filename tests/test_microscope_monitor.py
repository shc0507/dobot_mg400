"""Background status monitoring through simulated serial transport only."""

import os
import threading
import time
from contextlib import contextmanager

import pytest
from test_microscope_service import demo_rig as _demo_rig
from test_microscope_service import dispatch, service_post

from microscope.motors import IdleStatusError
from microscope.side_capture import SideCaptureCancelled

demo_rig = _demo_rig


def until(predicate, *, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "Microscope monitor did not publish expected state"
        time.sleep(0.002)


@contextmanager
def monitor(service):
    thread = threading.Thread(target=service._poll, daemon=True)
    service._poller = thread
    thread.start()
    try:
        yield
    finally:
        service._quit.set()
        thread.join(2)
        assert not thread.is_alive()


def delay_first_status(rig, monkeypatch):
    """Hold a complete firmware reply until the test revokes the pending read."""
    pending = threading.Event()
    rows = []
    write = rig.port.write

    def delayed_write(payload):
        if payload.decode("ascii").strip() == "STATUS" and not pending.is_set():
            with rig.port.lock:
                rig.port.commands.append("STATUS")
                rows.extend(rig.port.sim.command("STATUS"))
            pending.set()
            return len(payload)
        return write(payload)

    monkeypatch.setattr(rig.port, "write", delayed_write)
    return pending, rows


def test_idle_error_recovers_live_encoder_and_preserves_draft_without_zero(demo_rig, monkeypatch):
    rig = demo_rig()
    service, sim = rig.service, rig.port.sim
    assert service_post(rig, "heartbeat").status_code == 200
    assert service_post(rig, "turret-calibration/begin", {"new": True}).status_code == 200
    draft = service_post(rig, "turret-calibration/zero").json["draft"]
    before = len(rig.port.commands)
    # Reproduce the observed offline -> serial error -> readable, lost zero sequence.
    sim.encoder_referenced = False
    sim.encoder_revision += 1
    sim.encoder_health = "offline"
    service._status = service._motor.read_status()
    assert service.snapshot()["turret_encoder"]["health"] == "offline"
    pending, _ = delay_first_status(rig, monkeypatch)
    with monitor(service):
        assert pending.wait(1)
        rig.port.emit(["ERR LINE_CHARACTER"])
        until(lambda: service.snapshot()["locked"])
        failed = service.snapshot()
        assert failed["fault"]["code"] == "status_retry"
        assert "ERR LINE_CHARACTER" in failed["fault"]["message"]
        assert not failed["turret_encoder"]["available"]
        assert failed["motor_power"]["objective"]["enabled"] is None
        assert service_post(rig, "turret-calibration/zero").status_code == 503
        sim.encoder_health = "untrusted"
        until(lambda: not service.snapshot()["locked"])
        live = service.snapshot()["turret_encoder"]
        assert live["health"] == "untrusted" and live["raw_counts"] is not None
        assert live["position_rotations"] is None and not live["referenced"]
        assert service.turret_calibration_state()["draft"] == draft
        assert rig.port.commands[before:] == ["STATUS", "STATUS", "VERSION", "STATUS"]
        assert not service._motor.fault and service._fault is None
        assert service_post(rig, "turret-calibration/zero").json["encoder"]["ready"]


def test_idle_retries_ignore_delayed_status_and_keep_valid_zero(demo_rig, monkeypatch):
    rig = demo_rig()
    motor = rig.service._motor
    assert service_post(rig, "heartbeat").status_code == 200
    assert service_post(rig, "turret-calibration/zero").status_code == 200
    old = rig.port.sim.command("STATUS")
    rig.port.sim.set_encoder_rotations(0.25)
    write = rig.port.write
    commands = []

    def delayed(payload):
        commands.append(payload.strip())
        if len(commands) == 1:
            rig.port.emit(old[:2])
        elif len(commands) == 2:
            rig.port.emit(["ERR UNKNOWN_COMMAND"])
        else:
            if payload.strip() == b"VERSION":
                rig.port.emit(old)
            return write(payload)
        return len(payload)

    monkeypatch.setattr(rig.port, "write", delayed)
    with pytest.raises(IdleStatusError, match="incomplete"):
        motor.read_status(timeout=0.1, monitor=True)
    with pytest.raises(SideCaptureCancelled):
        motor.objective_enable()
    with pytest.raises(SideCaptureCancelled):
        motor.read_status()
    with pytest.raises(IdleStatusError, match="UNKNOWN_COMMAND"):
        motor.read_status(monitor=True)
    current = motor.read_status(monitor=True).objective_reference
    assert current.referenced and current.rotations == 0.25
    assert current.revision == 1 and motor.fault is None
    assert commands == [b"STATUS", b"VERSION", b"VERSION", b"STATUS"]


@pytest.mark.parametrize("interrupt_at", [b"VERSION", b"STATUS"])
def test_stop_during_communication_retry_remains_independent(demo_rig, monkeypatch, interrupt_at):
    rig = demo_rig()
    motor = rig.service._motor
    write = rig.port.write
    blocked = threading.Event()
    failed = False

    def interrupt(payload):
        nonlocal failed
        if payload.strip() == b"STATUS" and not failed:
            failed = True
            rig.port.emit(["ERR LINE_TOO_LONG"])
            return len(payload)
        if payload.strip() == interrupt_at and not blocked.is_set():
            blocked.set()
            return len(payload)
        return write(payload)

    monkeypatch.setattr(rig.port, "write", interrupt)
    with monitor(rig.service):
        assert blocked.wait(2)
        assert rig.service.stop("operator", 1) == "confirmed"
        until(lambda: not rig.service.snapshot()["locked"])
        assert rig.service.snapshot()["stop_epoch"] == 1
        assert motor.fault is None


def test_idle_recovery_cannot_clear_a_hard_fault(demo_rig, monkeypatch):
    rig = demo_rig()
    service = rig.service
    pending, _ = delay_first_status(rig, monkeypatch)
    with monitor(service):
        assert pending.wait(1)
        rig.port.emit(["ERR UNKNOWN_COMMAND"])
        until(lambda: service._monitor_issue)
        rig.port.emit(rig.port.sim.reset())
        until(lambda: service._fault)
        assert service._stop_done.wait(2)
        assert "firmware reset" in service.snapshot()["fault"]["message"]
        assert service.snapshot()["locked"]


def test_command_status_error_is_not_an_idle_retry(demo_rig, monkeypatch):
    rig = demo_rig()
    write = rig.port.write

    def error(payload):
        if payload.strip() == b"STATUS":
            rig.port.emit(["ERR OBJ DIRECTION"])
            return len(payload)
        return write(payload)

    monkeypatch.setattr(rig.port, "write", error)
    with pytest.raises(RuntimeError, match="ERR OBJ DIRECTION"):
        rig.service._motor.read_status()
    assert rig.service._motor.fault
    assert rig.service.snapshot()["locked"]
    assert rig.service._stop_done.wait(2)


def test_revoked_monitor_status_recovers_and_raw_capture_starts_without_motion(
    demo_rig, monkeypatch, tmp_path
):
    rig = demo_rig()
    service = rig.service
    before = service._status
    command_start = len(rig.port.commands)
    pending, rows = delay_first_status(rig, monkeypatch)
    if os.name == "nt":
        # File ownership and mode checks run in the Linux raw snapshot tests.
        def writer(path, mode):
            path.parent.mkdir(parents=True, exist_ok=True)
            return open(path, mode)

        monkeypatch.setattr("microscope.raw_snapshot.private_open", writer)

    with monitor(service):
        assert pending.wait(1)
        assert service.stop("offline-stop", 1) == "confirmed"
        rig.port.emit(rows)
        until(lambda: service._status is not before or service._fault is not None)
        assert service._fault is None
        assert service._motor.fault is None
        assert service._status.reference_epoch == service._motor.reference_epoch
        assert not service.snapshot()["locked"]
        assert service_post(rig, "heartbeat").status_code == 200
        state = dispatch(rig, "snapshot", raw=True, path="monitor-recovery.png")
        assert state["last_command"]["result"] == "ok", state
        assert (tmp_path / "runs/monitor-recovery.png").is_file()
        assert not state["focus_zero_known"]
        assert not rig.port.sim.focus.enabled and not rig.port.sim.objective.enabled
        assert set(rig.port.commands[command_start:]) <= {
            "STATUS",
            "STOP ALL",
            "OBJ DISABLE",
            "FOCUS DISABLE",
        }


def test_revoked_monitor_status_with_missing_tail_still_locks(demo_rig, monkeypatch):
    rig = demo_rig()
    service = rig.service
    pending, rows = delay_first_status(rig, monkeypatch)
    read_status = service._motor.read_status
    monkeypatch.setattr(
        service._motor, "read_status", lambda **kwargs: read_status(timeout=0.25, **kwargs)
    )
    with monitor(service):
        assert pending.wait(1)
        assert service.stop("offline-stop", 1) == "confirmed"
        rig.port.emit(rows[:-1])
        until(lambda: service._fault is not None)
        assert service._fault == {
            "code": "monitor",
            "message": "Microscope status is incomplete",
        }
        assert service._motor.fault == "Microscope status is incomplete"
        assert service._stop_done.wait(1)
        assert service.snapshot()["locked"]
        assert service_post(rig, "heartbeat").status_code == 200
        assert service_post(rig, "command", {"action": "snapshot", "raw": True}).status_code == 409


def test_firmware_reset_during_monitor_read_still_locks(demo_rig, monkeypatch):
    rig = demo_rig()
    service = rig.service
    pending, _ = delay_first_status(rig, monkeypatch)
    with monitor(service):
        assert pending.wait(1)
        rig.port.emit(rig.port.sim.reset())
        until(lambda: service._fault is not None)
        assert service._fault == {
            "code": "motor",
            "message": "Microscope firmware reset; reconnect required",
        }
        assert service._stop_done.wait(1)
        assert service.snapshot()["locked"]
        assert not rig.port.sim.focus.enabled and not rig.port.sim.objective.enabled


def test_stop_between_idle_check_and_status_admission_does_not_lock(demo_rig, monkeypatch):
    rig = demo_rig()
    service = rig.service
    before = service._status
    entered, resume, cancelled, stopping = (threading.Event() for _ in range(4))
    read_status, write = service._motor.read_status, rig.port.write
    stop_reply = []

    def delayed_read(**kwargs):
        if not entered.is_set():
            entered.set()
            assert resume.wait(1)
        try:
            return read_status(**kwargs)
        except SideCaptureCancelled:
            cancelled.set()
            raise

    def delayed_stop(payload):
        if payload.decode("ascii").strip() == "STOP ALL" and not stopping.is_set():
            with rig.port.lock:
                rig.port.commands.append("STOP ALL")
                stop_reply.extend(rig.port.sim.command("STOP ALL"))
            stopping.set()
            return len(payload)
        return write(payload)

    monkeypatch.setattr(service._motor, "read_status", delayed_read)
    monkeypatch.setattr(rig.port, "write", delayed_stop)
    with monitor(service):
        assert entered.wait(1)
        try:
            assert service.stop("offline-stop", 0) == "pending"
            assert stopping.wait(1)
            resume.set()
            assert cancelled.wait(1)
            assert service._fault is None and service._motor.fault is None
        finally:
            resume.set()
            rig.port.emit(stop_reply)
        assert service._stop_done.wait(1)
        until(lambda: service._status is not before or service._fault is not None)
        assert service._fault is None
        assert service._motor.fault is None
        assert service._status.reference_epoch == service._motor.reference_epoch


@pytest.mark.parametrize("gate", ["_stopping", "_cleaning"])
@pytest.mark.parametrize("failure", [None, "fault", "disconnected", "handshake"])
def test_status_stop_admission_preserves_failures_and_normal_command_gate(
    demo_rig, monkeypatch, gate, failure
):
    rig = demo_rig()
    motor = rig.service._motor
    with monkeypatch.context() as patch:
        patch.setattr(motor, gate, 1)
        if failure == "fault":
            patch.setattr(motor, "_fault", "Microscope transport failed")
            message = "transport failed"
        elif failure == "disconnected":
            patch.setattr(motor.ser, "is_open", False)
            message = "not connected"
        elif failure == "handshake":
            patch.setattr(motor, "_validated", False)
            message = "handshake"
        else:
            message = "stop is pending"
        before = list(rig.port.commands)
        if failure is None:
            with pytest.raises(SideCaptureCancelled, match="revoked by Stop"):
                motor.read_status()
        else:
            with pytest.raises(RuntimeError, match=message) as error:
                motor.read_status()
            assert not isinstance(error.value, SideCaptureCancelled)
        with pytest.raises(RuntimeError, match=message) as error:
            motor.focus_enable()
        assert not isinstance(error.value, SideCaptureCancelled)
        assert rig.port.commands == before
