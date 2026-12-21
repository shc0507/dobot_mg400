"""Offline lifecycle tests through real drivers and memory-only transports."""

import contextlib
import os
import re
import socket
import stat
import subprocess
import sys
import threading
from types import SimpleNamespace

import minimalmodbus
import pytest
import serial

from furnace import controller as p
from furnace.config import FurnaceConfig
from furnace.controller import Furnace, MFCFlowController
from furnace.service import (
    COOLING_MAX_S,
    COOLING_WARN_S,
    FRAME_METADATA_FIELDS,
    LINK_RETRY_S,
    LINK_STALE_S,
    MAX_HOLD_MIN,
    POLL_READ_FAILURES,
    STEP_REACH_FACTOR,
    STEP_REACH_MIN_S,
    STOP_RETRY_S,
    FurnaceService,
)
from furnace.sim import FurnaceSerial, MFCSerial
from furnace.state import StateError, StateStore
from labkit.errors import ServiceError

Instrument = minimalmodbus.Instrument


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
        raise AssertionError("Real devices, network, and automatic threads are forbidden")

    monkeypatch.setattr(serial, "Serial", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(threading.Thread, "start", forbidden)
    monkeypatch.setattr(p, "time", SimpleNamespace(time=clock.wall, sleep=clock.advance))
    monkeypatch.setattr(
        minimalmodbus, "time", SimpleNamespace(monotonic=clock, sleep=lambda _: None)
    )
    monkeypatch.setattr(minimalmodbus, "_latest_read_times", {})
    monkeypatch.setattr(minimalmodbus, "_serialports", {})
    for name in (
        "MG400_FURNACE_SERIAL",
        "MG400_FURNACE_SLAVE",
        "MG400_MFC_SERIAL",
        "MG400_FURNACE_MAX_C",
        "MG400_FURNACE_MAX_RAMP",
        "MG400_FURNACE_GAS_MAP",
        "MG400_FURNACE_IDLE_GAS",
        "MG400_FURNACE_ORPHAN_GRACE_MIN",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def lab(tmp_path, clock):
    transport = FurnaceSerial(clock=clock, time_constant_s=1)
    mfc = MFCSerial()
    instrument = Instrument(transport, 1)
    store = StateStore(tmp_path / "furnace" / "state.json")
    factories = []

    def make(**kwargs):
        def attach(**settings):
            factories.append(("furnace", settings["port"]))
            transport.open()
            return Furnace.attach(instrument=instrument, **settings)

        def flow(**settings):
            factories.append(("flow", settings["port"]))
            mfc.open()
            return MFCFlowController(serial_connection=mfc, **settings)

        defaults = dict(
            config=FurnaceConfig(port="sim://furnace", flow_port="sim://mfc"),
            gas_map={0: "test gas A", 1: "test gas B", 2: "test gas C"},
            state_store=store,
            furnace_factory=attach,
            flow_factory=flow,
            clock=clock,
            wall_clock=clock.wall,
        )
        defaults.update(kwargs)
        return FurnaceService(**defaults)

    service = make()
    service.start(background=False)
    service.lease.acquire("operator")
    return SimpleNamespace(
        service=service,
        make=make,
        serial=transport,
        mfc=mfc,
        instrument=instrument,
        clock=clock,
        store=store,
        factories=factories,
    )


def recipe(target=30, hold=0.1, **extra):
    return [dict(temperature_c=target, ramp_rate_c_per_min=60, hold_minutes=hold, **extra)]


def enter_hold(lab):
    # 5 s SPr ramp wait from 25 to 30 C at 60 C/min, then the 6 s step-1 time.
    lab.clock.advance(12)
    result = lab.service.poll_once()
    assert result["sequence"]["phase"] == "holding", result
    return result


def poll_until_read_fault(lab):
    """Poll while every controller read fails: the last allowed poll faults."""
    for _ in range(POLL_READ_FAILURES - 1):
        assert not lab.service.poll_once()["locked"]
        lab.clock.advance(1)
    return lab.service.poll_once()


def writes(transport):
    return [packet for packet in transport.requests if len(packet) == 8 and packet[1] == 6]


def test_service_instance_survives_reconnect_but_changes_on_recreation(lab):
    service = lab.service
    instance = service.status()["instance"]
    assert instance == service.events.instance
    service.disconnect(client="operator")
    assert not service.connected
    assert service.status()["instance"] == instance
    service.connect(client="operator")
    assert service.connected
    assert service.status()["instance"] == instance
    service.events.add("info", "Furnace reconnected")
    assert {event["instance"] for event in service.events.since()["events"]} == {instance}
    service.close()
    replacement = lab.make()
    assert replacement.status()["instance"] != instance
    assert replacement.status()["instance"] == replacement.events.instance


def test_import_and_constructor_are_inert():
    code = """
import builtins, os, socket, threading, serial
from pathlib import Path
def forbidden(*a, **k):
    raise AssertionError("unexpected external action")
serial.Serial = socket.socket = threading.Thread.start = os.open = forbidden
builtins.open = Path.write_text = Path.write_bytes = forbidden
from furnace.service import FurnaceService
service = FurnaceService()
assert not service.connected
assert service._thread is None
"""
    subprocess.run([sys.executable, "-B", "-c", code], check=True, capture_output=True, timeout=10)


# These preserve the seven selected source service test cases, with leases,
# configurable ports, safe memory transports, and explicit readback semantics.
@pytest.mark.parametrize("channel", range(3))
def test_service_open_uses_100_percent_setpoint_for_each_channel(lab, channel):
    result = lab.service.set_gas_valve(channel, True, client="operator")
    assert result["gas_channels"][channel]["target_percent"] == 100
    assert lab.mfc.channel_state(7 + channel)["actual_percent"] == 100


@pytest.mark.parametrize("opened", ["false", 0, 1, None])
def test_service_open_rejects_non_boolean_before_sending(lab, opened):
    with pytest.raises(ValueError, match="true or false"):
        lab.service.set_gas_valve(2, opened, client="operator")
    assert not lab.mfc.requests


def test_inspection_preserves_target_when_write_only_channel_is_silent(lab):
    lab.mfc.reply_ascii = False
    result = lab.service.set_gas_flow(2, 20, client="operator")
    snapshot = result["gas_channels"][2]
    assert snapshot["target_percent"] == 20
    assert snapshot["actual_percent"] is None
    assert snapshot["readback"] == "unverified"
    assert snapshot["error"] is None
    assert not lab.service.status()["locked"]
    lab.service.inspect_gas_flow(2, client="operator")
    assert not lab.service.status()["locked"]


def test_service_sets_gas_flow_and_opens_the_valve_in_same_call(lab):
    lab.service.set_gas_flow(0, 30, client="operator")
    packets = list(lab.mfc.requests)
    assert packets[0:2] == [b"\x0207SFR$BB8\r", b"\x0207SVN\r"]
    assert packets[2][0:2] == bytes([4, 5])
    assert lab.mfc.channel_state(7)["actual_percent"] == 30
    lab.service.set_gas_flow(0, 0, client="operator")
    assert lab.mfc.channel_state(7)["actual_percent"] == 0


def test_service_rejects_percentage_above_full_scale_before_connecting(lab):
    with pytest.raises(ValueError, match="Flow percentage"):
        lab.service.set_gas_flow(0, 100.01, client="operator")
    assert lab.factories == [("furnace", "sim://furnace")]


def test_frame_metadata_includes_gas_setpoints_in_percent(lab):
    for channel, percent in enumerate([20, 50, 60]):
        lab.service.set_gas_flow(channel, percent, client="operator")
    metadata = lab.service.frame_metadata()
    assert set(metadata) == set(FRAME_METADATA_FIELDS)
    assert [metadata[f"gas_{i}_target_percent"] for i in (1, 2, 3)] == [20, 50, 60]


def test_service_connect_uses_configured_furnace_ports(lab):
    lab.service.connect(client="operator")
    lab.service.connect_flow_controller(port="sim://selected-mfc", client="operator")
    assert lab.factories == [("furnace", "sim://furnace"), ("flow", "sim://selected-mfc")]
    assert lab.service.flow_port == "sim://selected-mfc"


def test_lease_loss_mid_hold_completes_bounded_run(lab):
    lab.service.start_sequence(recipe(), client="operator")
    enter_hold(lab)
    assert lab.service.lease.holder is None
    before = len(writes(lab.serial))
    lab.clock.advance(2)
    lab.service.poll_once()
    assert len(writes(lab.serial)) == before
    lab.clock.advance(5)
    result = lab.service.poll_once()
    assert result["sequence"]["phase"] == "complete"
    assert result["run_state_code"] == 1
    assert not result["locked"]


def test_hold_timer_waits_for_step2_and_target_tolerance(lab):
    lab.service.start_sequence(recipe(target=100), client="operator")
    p.write_register(lab.instrument, p.PROGRAM_STEP_REGISTER, 2)
    result = lab.service.poll_once()
    assert result["run_state_code"] == 2
    assert result["sequence"]["phase"] == "ramping"
    assert result["sequence"]["hold_remaining_seconds"] is None


def test_status_shows_program_settings_and_step_1_elapsed_time(lab):
    # Startup attach reads the settings before any command.
    assert lab.service.status()["controller_program_settings"]["paf"] == 0
    lab.service.start_sequence(recipe(target=100), client="operator")
    # The SPr ramp from 25 to 100 C at 60 C/min takes 75 s; no step time counts then.
    lab.clock.advance(30)
    result = lab.service.poll_once()
    assert result["controller_program_step"] == 1
    assert result["controller_program_settings"] == {
        "paf": 0,
        "ready_function": False,
        "deviation_high_c": 5.0,
        "deviation_low_c": -5.0,
    }
    assert result["controller_step_elapsed_min"] == 0
    # Step 2 and HOLD follow 6 s after the ramp wait ends.
    lab.clock.advance(46)
    assert lab.service.poll_once()["run_state_code"] == 0
    lab.clock.advance(6)
    assert lab.service.poll_once()["run_state_code"] == 2


@pytest.mark.parametrize("release", [False, True])
def test_manual_client_loss_grace_stops_and_applies_idle(lab, release):
    service = lab.make(orphan_grace_min=0.1, idle_gas={0: 10})
    service.start(background=False)
    service.lease.acquire("operator")
    service.apply_setpoint(30, 60, client="operator")
    if release:
        service.lease.release("operator")
    else:
        lab.clock.advance(4)
    service.poll_once()
    assert service.status()["orphan_time"] is not None
    assert service.status()["run_state_code"] == 0
    lab.clock.advance(7)
    result = service.poll_once()
    assert result["run_state_code"] == 1
    assert result["sequence"]["phase"] == "stopped"
    assert lab.mfc.channel_state(7)["actual_percent"] == 10


def test_new_holder_clears_orphan_grace(lab):
    lab.service.apply_setpoint(30, 60, client="operator")
    lab.clock.advance(4)
    lab.service.poll_once()
    lab.service.lease.acquire("replacement")
    lab.service.poll_once()
    assert lab.service.status()["orphan_time"] is None
    assert lab.store.load()["orphan_time"] is None


@pytest.mark.parametrize(
    "command,args",
    [
        ("apply_setpoint", (30, 5)),
        ("start_sequence", (recipe(),)),
        ("set_gas_flow", (0, 20)),
        ("connect_flow_controller", ()),
    ],
)
def test_non_stop_commands_require_lease(lab, command, args):
    lab.service.lease.release("operator")
    before = (list(lab.serial.requests), list(lab.mfc.requests))
    with pytest.raises(ServiceError):
        getattr(lab.service, command)(*args, client="stranger")
    assert (list(lab.serial.requests), list(lab.mfc.requests)) == before
    assert not lab.service.stop_furnace()["locked"]


def test_stop_bypasses_failed_lease_expiry(lab):
    def failed():
        raise RuntimeError("expiry failed")

    lab.service.apply_setpoint(30, 60, client="operator")
    lab.service.lease.on_expire = failed
    lab.clock.advance(4)
    with pytest.raises(RuntimeError):
        lab.service.lease.poll()
    assert lab.service.stop_furnace()["run_state_code"] == 1


def test_step_gas_and_end_plan_follow_temperature_after_client_loss(lab):
    steps = recipe(30, 0, gas={0: 10}) + recipe(35, 0, gas={0: 20, 1: 30})
    lab.service.start_sequence(steps, end_gas={0: 5}, end_gas_until_c=26, client="operator")
    assert lab.mfc.channel_state(7)["actual_percent"] == 10
    enter_hold(lab)
    lab.service.poll_once()
    assert lab.mfc.channel_state(7)["actual_percent"] == 20
    assert lab.mfc.channel_state(8)["actual_percent"] == 30
    enter_hold(lab)
    result = lab.service.poll_once()
    assert result["sequence"]["phase"] == "cooling"
    assert result["run_state_code"] == 1
    assert lab.mfc.channel_state(7)["actual_percent"] == 5
    assert lab.mfc.channel_state(8)["actual_percent"] == 0
    lab.clock.advance(10)
    result = lab.service.poll_once()
    assert result["sequence"]["phase"] == "complete"
    assert all(lab.mfc.channel_state(unit)["actual_percent"] == 0 for unit in GAS_UNITS)


GAS_UNITS = (7, 8, 9)


@pytest.mark.parametrize("kwargs", [{}, {"end_gas": {}}, {"end_gas_until_c": 30}])
def test_gas_recipe_needs_complete_end_plan_before_io(lab, kwargs):
    before = list(lab.serial.requests)
    with pytest.raises(ValueError):
        lab.service.start_sequence(recipe(gas={0: 20}), client="operator", **kwargs)
    assert list(lab.serial.requests) == before
    assert not lab.mfc.requests


def test_unset_map_allows_gas_with_default_labels_and_stop(lab):
    service = lab.make(gas_map={})
    service.start(background=False)
    service.lease.acquire("operator")
    service.set_gas_flow(0, 2, client="operator")
    assert lab.mfc.requests
    # The name that the MFC reports replaces the default label.
    assert service.flow_status()["gas_channels"][0]["gas_name"] == "O2"
    assert service.stop_furnace()["run_state_code"] == 1


@pytest.mark.parametrize(
    "temperature,ramp", [(101, 10), (50, 11), (float("nan"), 10), (50, float("inf")), (True, 5)]
)
def test_caps_reject_entire_command_before_writes(lab, temperature, ramp):
    service = lab.make(
        config=FurnaceConfig(port="sim://furnace", flow_port="sim://mfc", max_c=100, max_ramp=10)
    )
    service.start(background=False)
    service.lease.acquire("operator")
    before = list(lab.serial.requests)
    with pytest.raises(ValueError):
        service.apply_setpoint(temperature, ramp, client="operator")
    with pytest.raises(ValueError):
        service.start_sequence(
            [dict(temperature_c=temperature, ramp_rate_c_per_min=ramp)], client="operator"
        )
    assert list(lab.serial.requests) == before


@pytest.mark.parametrize("phase", ["ramping", "holding", "manual"])
def test_restart_resumes_matching_state_without_output_writes(lab, phase):
    if phase == "manual":
        lab.service.apply_setpoint(30, 60, client="operator")
    else:
        lab.service.start_sequence(recipe(hold=5), client="operator")
        if phase == "holding":
            enter_hold(lab)
    before = len(writes(lab.serial))
    gas_before = list(lab.mfc.requests)
    resumed = lab.make()
    result = resumed.start(background=False)
    assert not result["locked"], result
    assert result["sequence"]["phase"] == phase
    assert len(writes(lab.serial)) == before
    assert list(lab.mfc.requests) == gas_before
    assert any(
        event["message"] == "Resumed furnace state" for event in resumed.events.since()["events"]
    )
    if phase == "ramping":
        assert resumed.furnace.pending_hold_target == 30
        lab.clock.advance(12)
        assert resumed.poll_once()["sequence"]["phase"] == "holding"


def test_restart_honors_elapsed_hold_and_persists_every_60_seconds(lab):
    lab.service.start_sequence(recipe(hold=5), client="operator")
    enter_hold(lab)
    saved = lab.store.load()
    assert saved["elapsed_s"] == 0
    lab.clock.advance(61)
    lab.service.poll_once()
    saved = lab.store.load()
    assert saved["elapsed_s"] >= 61
    lab.clock.advance(100)
    resumed = lab.make()
    state = resumed.start(background=False)
    assert state["sequence"]["hold_remaining_seconds"] == pytest.approx(139, abs=0.1)


def test_restart_does_not_reset_manual_orphan_deadline(lab):
    service = lab.make(orphan_grace_min=1)
    service.start(background=False)
    service.lease.acquire("operator")
    service.apply_setpoint(30, 60, client="operator")
    lab.clock.advance(4)
    service.poll_once()
    orphan = service.status()["orphan_time"]
    lab.clock.advance(55)
    resumed = lab.make(orphan_grace_min=1)
    resumed.start(background=False)
    assert resumed.status()["orphan_time"] == orphan
    lab.clock.advance(6)
    assert resumed.poll_once()["run_state_code"] == 1


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "corrupt",
        "target",
        "bank",
        "caps",
        "manual_caps",
        "ramp",
        "identity",
        "incomplete",
        "intent",
        "future",
    ],
)
def test_bad_recovery_stops_locks_and_requires_acknowledgement(lab, bad):
    if bad == "manual_caps":
        lab.service.apply_setpoint(30, 60, client="operator")
    else:
        lab.service.start_sequence(recipe(hold=5), client="operator")
    if bad in ("caps", "manual_caps"):
        pass
    elif bad == "ramp":
        # 101 C/min at 1 decimal place, above the 100 C/min cap.
        p.write_register(lab.instrument, p.SPR_REGISTER, 1010)
    elif bad == "missing":
        lab.store.path.unlink()
    elif bad == "corrupt":
        lab.store.path.write_text('{"invalid"')
    elif bad == "target":
        p.write_register(lab.instrument, p.SV_REGISTER, 600)
    elif bad == "bank":
        p.write_register(lab.instrument, p.PROGRAM_SP2_REGISTER, 600)
    else:
        saved = lab.store.load()
        if bad == "identity":
            saved["identity"]["port"] = "sim://other"
        elif bad == "incomplete":
            del saved["elapsed_s"]
        elif bad == "intent":
            saved["phase"] = "applying"
        elif bad == "future":
            saved["saved_at"] += 100
        lab.store.save(saved)
    kwargs = (
        {}
        if bad not in ("caps", "manual_caps")
        else dict(config=FurnaceConfig(port="sim://furnace", flow_port="sim://mfc", max_c=29))
    )
    resumed = lab.make(**kwargs)
    state = resumed.start(background=False)
    assert state["locked"] and state["run_state_code"] == 1
    assert all(lab.mfc.channel_state(unit)["actual_percent"] == 0 for unit in GAS_UNITS)
    resumed.lease.acquire("operator")
    with pytest.raises(ServiceError):
        resumed.apply_setpoint(25, 10, client="operator")
    assert not resumed.acknowledge(client="operator")["locked"]


def test_stop_startup_resumes_saved_end_gas_plan_without_gas_commands(lab):
    lab.service.start_sequence(
        recipe(hold=0, gas={0: 20}), end_gas={0: 10}, end_gas_until_c=26, client="operator"
    )
    enter_hold(lab)
    lab.service.poll_once()
    assert lab.store.load()["phase"] == "cooling"
    before = (list(lab.mfc.requests), len(writes(lab.serial)))
    # The process dies without close(): the restart finds STOP and the saved cooling phase.
    resumed = lab.make()
    result = resumed.start(background=False)
    assert result["sequence"]["phase"] == "cooling"
    assert result["sequence"]["end_gas_until_c"] == 26
    assert (list(lab.mfc.requests), len(writes(lab.serial))) == before
    assert lab.mfc.channel_state(7)["target_percent"] == 10
    lab.clock.advance(60)
    assert resumed.poll_once()["sequence"]["phase"] == "complete"
    assert lab.mfc.channel_state(7)["target_percent"] == 0


def test_end_gas_plan_ends_after_its_time_bound(lab):
    lab.service.start_sequence(
        recipe(hold=0, gas={0: 20}), end_gas={0: 10}, end_gas_until_c=0, client="operator"
    )
    enter_hold(lab)
    lab.service.poll_once()
    assert lab.service.status()["sequence"]["phase"] == "cooling"
    lab.clock.advance(COOLING_MAX_S - 10)
    assert lab.service.poll_once()["sequence"]["phase"] == "cooling"
    lab.clock.advance(10)
    result = lab.service.poll_once()
    assert result["sequence"]["phase"] == "complete" and not result["locked"]
    assert lab.mfc.channel_state(7)["target_percent"] == 0


def warnings(lab, code):
    return [
        event
        for event in lab.service.events.since()["events"]
        if event["level"] == "warning" and event["fields"].get("code") == code
    ]


@pytest.mark.parametrize(
    ("target", "ramp", "limit_s"),
    [(100, 60, STEP_REACH_MIN_S), (500, 1, STEP_REACH_FACTOR * 475 * 60)],
)
def test_slow_step_warns_and_keeps_running(lab, monkeypatch, target, ramp, limit_s):
    steps = [dict(temperature_c=target, ramp_rate_c_per_min=ramp, hold_minutes=0.1)]
    lab.service.start_sequence(steps, client="operator")
    # The furnace cannot heat: PV stays at ambient.
    monkeypatch.setattr(lab.serial, "_evolve", lambda *args, **kwargs: None)
    lab.clock.advance(limit_s - 1)
    assert lab.service.poll_once()["sequence"]["warning"] is None
    lab.clock.advance(1)
    result = lab.service.poll_once()
    warning = result["sequence"]["warning"]
    assert warning["code"] == "step_slow" and warning["step_index"] == 0
    assert result["sequence"]["running"] and result["sequence"]["phase"] == "ramping"
    assert not result["locked"] and result["run_state_code"] != 1
    lab.service.poll_once()
    assert len(warnings(lab, "step_slow")) == 1
    monkeypatch.undo()
    lab.clock.advance(limit_s)
    result = lab.service.poll_once()
    assert result["sequence"]["phase"] == "holding"
    assert result["sequence"]["warning"] is None


def test_slow_end_gas_warns_and_keeps_the_plan(lab):
    lab.service.start_sequence(
        recipe(hold=0, gas={0: 20}), end_gas={0: 10}, end_gas_until_c=0, client="operator"
    )
    enter_hold(lab)
    lab.service.poll_once()
    lab.clock.advance(COOLING_WARN_S - 10)
    assert lab.service.poll_once()["sequence"]["warning"] is None
    lab.clock.advance(10)
    result = lab.service.poll_once()
    assert result["sequence"]["warning"]["code"] == "end_gas_slow"
    assert result["sequence"]["phase"] == "cooling" and not result["locked"]
    assert lab.mfc.channel_state(7)["target_percent"] == 10
    lab.clock.advance(COOLING_MAX_S - COOLING_WARN_S)
    result = lab.service.poll_once()
    assert result["sequence"]["phase"] == "complete"
    assert result["sequence"]["warning"] is None
    assert len(warnings(lab, "end_gas_slow")) == 1


def test_stop_clears_the_step_warning(lab, monkeypatch):
    lab.service.start_sequence(recipe(target=100), client="operator")
    monkeypatch.setattr(lab.serial, "_evolve", lambda *args, **kwargs: None)
    lab.clock.advance(STEP_REACH_MIN_S)
    assert lab.service.poll_once()["sequence"]["warning"] is not None
    assert lab.service.stop_sequence()["sequence"]["warning"] is None


def test_hold_time_has_a_fixed_maximum(lab):
    with pytest.raises(ValueError, match="hold time must be at most"):
        lab.service.start_sequence(recipe(hold=MAX_HOLD_MIN + 1), client="operator")
    assert lab.serial.registers[p.SRUN_REGISTER] == 1


def test_running_edit_without_end_gas_keeps_the_end_plan(lab):
    lab.service.start_sequence(
        recipe(hold=60, gas={0: 50}), end_gas={0: 0}, end_gas_until_c=30, client="operator"
    )
    lab.service.set_sequence(recipe(hold=60), client="operator")
    sequence = lab.service.status()["sequence"]
    assert sequence["end_gas"] == {0: 0.0, 1: 0.0, 2: 0.0}
    assert sequence["end_gas_until_c"] == 30


def test_front_panel_stop_at_program_step_2_is_not_overridden(lab):
    lab.service.start_sequence(recipe(hold=60), client="operator")
    # The operator presses STOP on the controller while the program is at step 2.
    lab.serial._registers[p.SRUN_REGISTER] = 1
    lab.serial._registers[p.PROGRAM_STEP_REGISTER] = 2
    before = len(writes(lab.serial))
    lab.clock.advance(1)
    result = lab.service.poll_once()
    assert result["locked"]
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    assert all(packet[3] == p.SRUN_REGISTER for packet in writes(lab.serial)[before:])
    assert all(packet[5] == 1 for packet in writes(lab.serial)[before:])


def test_flow_readback_above_100_percent_does_not_fault(lab, monkeypatch):
    lab.service.set_gas_flow(0, 100, client="operator")
    controller = lab.service.flow_controller
    original = controller.gas_channel_status
    monkeypatch.setattr(
        controller,
        "gas_channel_status",
        lambda channel: dict(original(channel), actual_percent=100.4),
    )
    result = lab.service.inspect_gas_flow(0, client="operator")
    assert result["gas_channels"][0]["actual_percent"] == 100.4
    assert not lab.service.status()["locked"]


def test_measured_flow_shows_reply_status_time_and_mfc_gas_name(lab):
    # Zero offsets of the bench MFCs with closed cylinders, one of them negative.
    lab.mfc.flow_offsets.update({7: -110, 8: 39})
    for channel in (0, 1):
        lab.service.inspect_gas_flow(channel, client="operator")
    rows = lab.service.flow_status()["gas_channels"]
    assert not lab.service.status()["locked"]
    assert [row["actual_percent"] for row in rows[:2]] == [-1.1, 0.39]
    assert [row["mfc_gas_name"] for row in rows] == ["O2", "H2", None]
    # The MFC name replaces the configured label; an unread channel keeps the label.
    assert [row["gas_name"] for row in rows] == ["O2", "H2", "test gas C"]
    assert [row["readback"] for row in rows] == ["measured", "measured", None]
    assert rows[0]["controller_status"] == "N"
    assert rows[0]["measured_at"] == lab.clock.wall()
    assert rows[2]["measured_at"] is None
    # A stop clears the measurement until the MFC answers again.
    lab.mfc.reply_ascii = False
    row = lab.service.stop_gas_flow(1)["gas_channels"][1]
    assert (row["readback"], row["actual_percent"], row["measured_at"]) == (
        "unverified",
        None,
        None,
    )
    # A new connection forgets names and flows read before it.
    lab.service.disconnect_flow_controller()
    lab.service.connect_flow_controller(client="operator")
    rows = lab.service.flow_status()["gas_channels"]
    assert [row["gas_name"] for row in rows] == ["test gas A", "test gas B", "test gas C"]
    assert all(row["readback"] is None and row["mfc_gas_name"] is None for row in rows)


def test_fault_lock_survives_stop_and_restart(lab):
    lab.service.start_sequence(recipe(), client="operator")
    saved = lab.store.load()
    saved["phase"] = "applying"
    lab.store.save(saved)
    first = lab.make()
    assert first.start(background=False)["locked"]
    assert first.stop_furnace()["locked"]
    assert lab.make().start(background=False)["locked"]


def test_write_failure_faults_without_replay_on_later_poll(lab, monkeypatch):
    original = lab.mfc.write
    failed = False

    def write(packet):
        nonlocal failed
        if b"SFR$BB8" in packet:
            failed = True
            raise OSError("unknown gas write")
        return original(packet)

    monkeypatch.setattr(lab.mfc, "write", write)
    with pytest.raises(OSError):
        lab.service.start_sequence(
            recipe(gas={0: 30}), end_gas={}, end_gas_until_c=30, client="operator"
        )
    assert failed and lab.service.status()["locked"]
    assert lab.store.load()["phase"] == "fault"
    before = (list(lab.mfc.requests), writes(lab.serial))
    lab.clock.advance(100)
    lab.service.poll_once()
    # The locked poll only reads the controller.
    assert before == (list(lab.mfc.requests), writes(lab.serial))


def test_shutdown_attempts_all_channels_after_heat_and_coil_failure(lab, monkeypatch):
    lab.service.set_gas_flow(0, 25, client="operator")
    original = lab.mfc.write
    seen = []

    def write(packet):
        seen.append(packet)
        if packet[:2] == bytes([4, 5]) and packet[2:6] == bytes(4):
            raise OSError("coil close failure")
        return original(packet)

    monkeypatch.setattr(lab.mfc, "write", write)
    monkeypatch.setattr(
        lab.service.furnace, "set_stop", lambda: (_ for _ in ()).throw(OSError("heat stop failed"))
    )
    result = lab.service.close()
    assert result["locked"]
    for unit in GAS_UNITS:
        assert f"\x02{unit:02X}SVC\r".encode() in seen
    assert not any(b"SVN" in packet for packet in seen)
    assert not lab.serial.is_open and not lab.mfc.is_open


def test_sigterm_close_stops_heat_and_gas(lab):
    lab.service.start_sequence(
        recipe(gas={0: 20}), end_gas={}, end_gas_until_c=30, client="operator"
    )
    result = lab.service.close()
    assert not result["locked"]
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    assert all(lab.mfc.channel_state(unit)["actual_percent"] == 0 for unit in GAS_UNITS)


def test_gas_flows_after_restart_that_left_the_valve_forced_closed(lab):
    lab.service.set_gas_flow(0, 20, client="operator")
    lab.service.close()
    assert lab.mfc.channel_state(7)["override"] == "closed"
    restarted = lab.make()
    restarted.start(background=False)
    restarted.lease.acquire("operator")
    restarted.set_gas_flow(0, 20, client="operator")
    assert lab.mfc.channel_state(7)["override"] == "normal"
    assert lab.mfc.channel_state(7)["actual_percent"] == 20


def test_stop_reopens_ports_after_a_dead_serial_handle(lab, monkeypatch):
    lab.service.start_sequence(
        recipe(gas={0: 20}), end_gas={}, end_gas_until_c=30, client="operator"
    )
    dead = lambda packet: (_ for _ in ()).throw(OSError("device unplugged"))  # noqa: E731
    monkeypatch.setattr(lab.serial, "write", dead)
    monkeypatch.setattr(lab.mfc, "write", dead)
    assert lab.service.stop_sequence()["locked"]
    monkeypatch.undo()  # The USB devices are back.
    lab.factories.clear()
    lab.service.stop_sequence()
    assert sorted(lab.factories) == [("flow", "sim://mfc"), ("furnace", "sim://furnace")]
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    assert all(lab.mfc.channel_state(unit)["actual_percent"] == 0 for unit in GAS_UNITS)


def replug(transport):
    """Model a USB reset: the old handle stays open but fails; a new open works."""

    def dead(data):
        raise serial.SerialException("write failed: [Errno 5] Input/output error")

    def reopen():
        del transport.write, transport.open
        transport.open()

    transport.write, transport.open = dead, reopen


def test_poll_fault_after_furnace_usb_reset_stops_heat_on_a_new_handle(lab):
    lab.service.start_sequence(
        recipe(hold=60, gas={0: 20}), end_gas={}, end_gas_until_c=30, client="operator"
    )
    enter_hold(lab)
    replug(lab.serial)
    lab.factories.clear()
    result = poll_until_read_fault(lab)
    assert result["locked"]
    assert lab.factories == [("furnace", "sim://furnace")]
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    assert lab.mfc.channel_state(7)["actual_percent"] == 0
    assert lab.service.connected
    lab.service.lease.acquire("operator")
    assert not lab.service.acknowledge(client="operator")["locked"]


def unplug(transport):
    """Model a USB reset with an absence: old writes fail and a new open fails until replug."""

    def dead(data):
        raise serial.SerialException("write failed: [Errno 5] Input/output error")

    def absent():
        raise serial.SerialException("could not open port: No such file or directory")

    transport.write, transport.open = dead, absent

    def back():
        del transport.write, transport.open

    return back


def test_failed_stop_retries_while_locked_until_the_port_returns(lab):
    lab.service.start_sequence(
        recipe(hold=60, gas={0: 20}), end_gas={}, end_gas_until_c=30, client="operator"
    )
    enter_hold(lab)
    back = unplug(lab.serial)
    assert poll_until_read_fault(lab)["locked"]
    assert lab.serial.registers[p.SRUN_REGISTER] == 2
    lab.clock.advance(STOP_RETRY_S)
    lab.service.poll_once()
    assert lab.serial.registers[p.SRUN_REGISTER] == 2
    back()
    lab.clock.advance(STOP_RETRY_S / 2)
    lab.service.poll_once()
    assert lab.serial.registers[p.SRUN_REGISTER] == 2
    lab.clock.advance(STOP_RETRY_S / 2)
    result = lab.service.poll_once()
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    assert result["locked"] and result["connected"]
    assert result["fault"]["message"].endswith("; stop retry succeeded")
    before = len(writes(lab.serial))
    lab.clock.advance(STOP_RETRY_S)
    lab.service.poll_once()
    assert len(writes(lab.serial)) == before


def linked(lab, device="/dev/ttyUSB1"):
    """A started service whose port probe reports the node in the returned dict."""
    devices = {"now": device}
    service = lab.make(port_probe=lambda port: devices["now"])
    service.start(background=False)
    service.lease.acquire("operator")
    return service, devices


def event_messages(service):
    return [event["message"] for event in service.events.since()["events"]]


def test_unplugged_controller_shows_a_lost_link_and_keeps_the_poll_fault_rule(lab):
    service, devices = linked(lab)
    assert service.status()["controller_link"]["state"] == "connected"
    back = unplug(lab.serial)
    devices["now"] = None
    result = service.poll_once()
    # The link is lost at once; the fault and its stop still wait for the third failed poll.
    assert not result["connected"] and not result["locked"]
    assert result["controller_link"]["state"] == "lost"
    assert result["controller_link"]["lost_at"] == lab.clock.wall()
    assert result["control_mode"] == "DISCONNECTED"
    lost_at = result["controller_link"]["lost_at"]
    for _ in range(POLL_READ_FAILURES - 1):
        lab.clock.advance(1)
        result = service.poll_once()
    assert result["locked"] and not result["connected"]
    assert result["controller_link"]["lost_at"] == lost_at
    # The adapter returns under a new node: the stop retry reopens the by-id path.
    back()
    devices["now"] = "/dev/ttyUSB2"
    lab.clock.advance(STOP_RETRY_S)
    result = service.poll_once()
    assert result["connected"] and result["locked"]
    assert result["controller_link"]["state"] == "connected"
    assert result["controller_link"]["device"] == "/dev/ttyUSB2"
    assert result["controller_link"]["restored_at"] > lost_at
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    assert event_messages(service).count("Controller link lost") == 1


def test_locked_service_reconnects_a_replugged_controller_read_only(lab):
    service, devices = linked(lab)
    assert service.stop_sequence()["run_state_code"] == 1
    service._fail(RuntimeError("earlier fault"))
    assert service.status()["locked"]
    lab.clock.advance(1)
    service.poll_once()
    # The cable is out: the open handle fails and the by-id path is absent.
    back = unplug(lab.serial)
    devices["now"] = None
    before = len(writes(lab.serial))
    lab.factories.clear()
    lab.clock.advance(1)
    result = service.poll_once()
    assert not result["connected"] and result["locked"]
    assert result["controller_link"]["state"] == "lost"
    assert result["controller_link"]["error"].startswith("Controller adapter is absent")
    lost_at = result["controller_link"]["lost_at"]
    service.lease.acquire("operator")
    with pytest.raises(ServiceError, match="Controller link lost"):
        service.acknowledge(client="operator")
    with pytest.raises(ServiceError, match="Controller link lost"):
        service.connect(client="operator")
    # No reopen while the path is absent.
    lab.clock.advance(LINK_RETRY_S)
    service.poll_once()
    assert lab.factories == []
    # The adapter returns as a new node. The poll reopens it and only reads.
    back()
    devices["now"] = "/dev/ttyUSB2"
    lab.clock.advance(LINK_RETRY_S)
    result = service.poll_once()
    assert lab.factories == [("furnace", "sim://furnace")]
    assert len(writes(lab.serial)) == before
    assert result["connected"] and result["locked"]
    assert result["fault"]["message"].startswith("earlier fault")
    assert result["controller_link"]["restored_at"] > lost_at
    assert result["control_mode"] == "STOPPED"
    assert "Controller link restored" in event_messages(service)
    # The lock stays until a person acknowledges.
    lab.clock.advance(60)
    assert service.poll_once()["locked"]
    service.lease.acquire("operator")
    assert not service.acknowledge(client="operator")["locked"]


def test_locked_service_moves_to_a_new_adapter_node(lab):
    service, devices = linked(lab)
    service._fail(RuntimeError("earlier fault"))
    replug(lab.serial)
    devices["now"] = "/dev/ttyUSB2"
    before = len(writes(lab.serial))
    lab.clock.advance(1)
    result = service.poll_once()
    # Lost and reopened in the same poll: the old handle names a deleted node.
    assert result["connected"] and result["locked"]
    assert result["controller_link"]["device"] == "/dev/ttyUSB2"
    assert len(writes(lab.serial)) == before
    assert event_messages(service)[-2:] == ["Controller link lost", "Controller link restored"]


def test_locked_link_is_lost_after_stale_reads(lab, monkeypatch):
    service, _ = linked(lab)
    service._fail(RuntimeError("earlier fault"))

    def silent():
        raise minimalmodbus.NoResponseError("No communication with the instrument (no answer)")

    monkeypatch.setattr(service.furnace, "get_current_values", silent)
    lab.clock.advance(1)
    assert service.poll_once()["connected"]
    lab.clock.advance(LINK_STALE_S - 1)
    assert service.poll_once()["connected"]
    lab.clock.advance(1)
    result = service.poll_once()
    # Stale for LINK_STALE_S: lost, and the reopen gives a new, answering handle.
    assert "Controller link lost" in event_messages(service)
    assert result["connected"] and result["controller_link"]["state"] == "connected"
    assert result["locked"]


def test_connect_reopens_a_lost_link_at_once(lab):
    service, devices = linked(lab)
    service._fail(RuntimeError("earlier fault"))
    back = unplug(lab.serial)
    devices["now"] = None
    lab.clock.advance(1)
    service.poll_once()
    back()
    devices["now"] = "/dev/ttyUSB2"
    service.lease.acquire("operator")
    result = service.connect(client="operator")
    assert result["connected"] and result["locked"]


def test_acknowledge_ends_stop_retries(lab, monkeypatch):
    lab.service.set_gas_flow(0, 20, client="operator")
    monkeypatch.setattr(lab.service, "_flow_off", lambda: (_ for _ in ()).throw(OSError("MFC")))
    assert lab.service.stop_sequence()["locked"]
    lab.service.lease.acquire("operator")
    assert not lab.service.acknowledge(client="operator")["locked"]
    lab.service.apply_setpoint(30, 10, client="operator")
    lab.clock.advance(STOP_RETRY_S)
    lab.service.poll_once()
    assert lab.serial.registers[p.SRUN_REGISTER] != 1


def test_gas_usb_reset_at_step_change_stops_gas_on_a_new_handle(lab):
    steps = recipe(30, 0, gas={0: 10}) + recipe(35, 0, gas={0: 20})
    lab.service.start_sequence(steps, end_gas={0: 5}, end_gas_until_c=26, client="operator")
    enter_hold(lab)
    replug(lab.mfc)
    lab.factories.clear()
    result = lab.service.poll_once()
    assert result["locked"]
    assert lab.factories == [("flow", "sim://mfc")]
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    assert all(lab.mfc.channel_state(unit)["actual_percent"] == 0 for unit in GAS_UNITS)
    assert all(lab.mfc.channel_state(unit)["override"] == "closed" for unit in GAS_UNITS)
    flow = lab.service.flow_status()
    assert [channel["target_percent"] for channel in flow["gas_channels"]] == [0, 0, 0]


def test_failed_zero_keeps_the_last_gas_target(lab, monkeypatch):
    lab.service.set_gas_flow(0, 20, client="operator")
    dead = lambda packet: (_ for _ in ()).throw(OSError("device unplugged"))  # noqa: E731
    monkeypatch.setattr(lab.mfc, "write", dead)
    monkeypatch.setattr(lab.mfc, "open", lambda: None)
    assert lab.service.stop_all_flow()["locked"]
    assert lab.service.flow_status()["gas_channels"][0]["target_percent"] == 20
    assert lab.store.load()["gas_plan"]["0"] == 20


def test_intent_is_durable_before_first_output(lab, monkeypatch):
    original = lab.service.furnace.set_ramp_rate

    def rate(value):
        assert lab.store.load()["phase"] == "applying"
        return original(value)

    monkeypatch.setattr(lab.service.furnace, "set_ramp_rate", rate)
    lab.service.apply_setpoint(30, 10, client="operator")
    assert lab.store.load()["phase"] == "manual"


def test_state_write_failure_before_command_never_starts_heat(lab, monkeypatch):
    def fail(value):
        raise StateError("storage unavailable")

    monkeypatch.setattr(lab.store, "save", fail)
    with pytest.raises(StateError):
        lab.service.apply_setpoint(30, 10, client="operator")
    assert lab.service.status()["locked"]
    assert lab.service.status()["persistence_error"]
    assert not any(
        packet[2:6] == bytes([0, p.SRUN_REGISTER, 0, 0]) for packet in writes(lab.serial)
    )


@pytest.mark.parametrize("mode", [0o700, 0o750])
def test_state_roundtrip_uses_installed_directory_and_private_file(tmp_path, mode):
    directory = tmp_path / "furnace"
    directory.mkdir(mode=mode)
    store = StateStore(directory / "state.json")
    store.save({"phase": "holding", "elapsed_s": 60})
    assert store.load()["elapsed_s"] == 60
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(directory.stat().st_mode) == mode


def test_state_created_directory_mode_ignores_restrictive_umask(tmp_path):
    store = StateStore(tmp_path / "furnace" / "state.json")
    old = os.umask(0o077)
    try:
        store.save({"phase": "idle"})
    finally:
        os.umask(old)
    assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o750


@pytest.mark.parametrize("payload", ['{"a":1,"a":2}', '{"a":NaN}', "[1]", '{"a":Infinity}', "{"])
def test_state_rejects_invalid_json(tmp_path, payload):
    store = StateStore(tmp_path / "state.json")
    tmp_path.chmod(0o750)
    store.path.write_text(payload)
    store.path.chmod(0o600)
    with pytest.raises(StateError):
        store.load()


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "public", "directory"])
def test_state_refuses_unsafe_existing_file(tmp_path, kind):
    store = StateStore(tmp_path / "state.json")
    tmp_path.chmod(0o750)
    target = tmp_path / "target"
    target.write_text("keep")
    target.chmod(0o600)
    if kind == "symlink":
        store.path.symlink_to(target)
    elif kind == "hardlink":
        os.link(target, store.path)
    elif kind == "fifo":
        os.mkfifo(store.path, 0o600)
    elif kind == "directory":
        store.path.mkdir(mode=0o700)
    else:
        store.path.write_text("{}")
        store.path.chmod(0o644)
    with pytest.raises(StateError):
        store.load()
    with pytest.raises(StateError):
        store.save({"x": 1})
    assert target.read_text() == "keep"


def test_atomic_replace_failure_preserves_old_state_and_cleans_temp(tmp_path, monkeypatch):
    store = StateStore(tmp_path / "state.json")
    tmp_path.chmod(0o750)
    store.save({"version": 1})

    def fail(*args, **kwargs):
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(StateError):
        store.save({"version": 2})
    assert store.load() == {"version": 1}
    assert {path.name for path in tmp_path.iterdir()} == {"state.json", ".state.json.lock"}


def test_state_refuses_symlink_parent_and_traversal(tmp_path):
    directory = tmp_path / "real"
    directory.mkdir(mode=0o750)
    link = tmp_path / "link"
    link.symlink_to(directory)
    store = StateStore(link / "state.json")
    with pytest.raises(StateError):
        store.save({})
    assert not list(directory.iterdir())
    with pytest.raises(ValueError):
        StateStore(tmp_path / ".." / "escape")


def test_close_blocks_callback_that_tries_to_restart_heat(lab):
    lab.service.start_sequence(recipe(), client="operator")
    attempts = []

    def callback(reason):
        attempts.append(reason)
        with pytest.raises(ServiceError, match="closed"):
            lab.service.apply_setpoint(50, 10, client="operator")

    lab.service.on_sequence_end = callback
    result = lab.service.close()
    assert attempts == ["stopped"]
    assert result["run_state_code"] == 1
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    assert not lab.serial.is_open


@pytest.mark.parametrize("failed", [False, True])
def test_disconnect_clears_tracking_and_preserves_failed_stop(lab, monkeypatch, failed):
    lab.service.start_sequence(recipe(), client="operator")
    if failed:

        def fail(self):
            raise RuntimeError("STOP failed")

        monkeypatch.setattr(Furnace, "set_stop", fail)
    result = lab.service.disconnect(client="operator")
    assert not result["sequence"]["running"]
    assert result["locked"] is failed
    assert lab.store.load()["phase"] == ("fault" if failed else "stopped")


def test_stop_failure_on_one_handle_retries_on_a_new_handle(lab, monkeypatch):
    lab.service.start_sequence(recipe(), client="operator")

    def fail():
        raise RuntimeError("STOP failed")

    monkeypatch.setattr(lab.service.furnace, "set_stop", fail)
    assert not lab.service.stop_sequence()["locked"]
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    assert any(
        event["message"] == "Heat stopped after reopening the furnace port"
        for event in lab.service.events.since()["events"]
    )


def test_reopen_primes_new_target_before_restoring_normal_valve(lab, monkeypatch):
    lab.service.set_gas_flow(0, 50, client="operator")
    controller = lab.service.flow_controller
    controller.set_valve_override(7, False)
    # Simulate a lost zero write with an external solenoid that remains open.
    assert lab.mfc.channel_state(7)["actual_percent"] == 0
    levels = []
    original = lab.mfc.write

    def write(packet):
        result = original(packet)
        levels.append(lab.mfc.channel_state(7)["actual_percent"])
        return result

    monkeypatch.setattr(lab.mfc, "write", write)
    lab.service.lease.acquire("operator")
    lab.service.set_gas_flow(0, 5, client="operator")
    assert levels and max(levels) <= 5
    assert levels[-1] == 5


@pytest.mark.parametrize("phase,locked", [("fault", True), ("applying", False), ("ramping", False)])
def test_failed_fault_save_preserves_durable_lock_and_invalidates_stale_run(
    lab, monkeypatch, phase, locked
):
    lab.service.start_sequence(recipe(), client="operator")
    saved = lab.store.load()
    saved.update(phase=phase, locked=locked)
    lab.store.save(saved)

    def fail(value):
        raise StateError("fault save failed")

    monkeypatch.setattr(lab.store, "save", fail)
    monkeypatch.setattr(
        lab.service.furnace, "set_stop", lambda: (_ for _ in ()).throw(OSError("STOP failed"))
    )
    with lab.service._operation_lock:
        lab.service._fail(RuntimeError("unknown outcome"))
    assert lab.service.status()["locked"]
    if phase == "ramping":
        assert lab.store.load() is None
    else:
        assert lab.store.load()["phase"] == phase


def test_stop_before_start_attaches_read_only_then_stops(lab):
    lab.service.apply_setpoint(30, 10, client="operator")
    unstarted = lab.make()
    assert unstarted.stop_furnace()["run_state_code"] == 1
    assert lab.serial.registers[p.SRUN_REGISTER] == 1


def test_recipe_edit_is_durable_without_current_output_change(lab):
    steps = recipe(hold=5) + recipe(target=40, gas={0: 5})
    lab.service.start_sequence(steps, end_gas={0: 2}, end_gas_until_c=30, client="operator")
    enter_hold(lab)
    lab.service.lease.acquire("operator")
    before = len(writes(lab.serial))
    steps[0]["hold_minutes"] = 10
    steps[1]["temperature_c"] = 45
    steps[1]["gas"] = {0: 15}
    lab.service.set_sequence(steps, end_gas={0: 3}, end_gas_until_c=28, client="operator")
    assert len(writes(lab.serial)) == before
    state = lab.make().start(background=False)
    assert not state["locked"]
    assert state["sequence"]["steps"][0]["hold_minutes"] == 10
    assert state["sequence"]["steps"][1]["temperature_c"] == 45
    assert state["sequence"]["steps"][1]["gas"] == {0: 15}
    assert state["sequence"]["end_gas"][0] == 3
    assert state["sequence"]["end_gas_until_c"] == 28


def test_failed_idle_plan_clears_earlier_channels(lab, monkeypatch):
    lab.service.apply_setpoint(30, 10, client="operator")
    lab.store.path.unlink()
    original = lab.mfc.write

    def write(packet):
        if packet == b"\x0208SFR$7D0\r":
            raise OSError("idle channel write failed")
        return original(packet)

    monkeypatch.setattr(lab.mfc, "write", write)
    recovered = lab.make(idle_gas={0: 10, 1: 20})
    assert recovered.start(background=False)["locked"]
    assert all(lab.mfc.channel_state(unit)["actual_percent"] == 0 for unit in GAS_UNITS)


def test_flow_stop_response_exposes_unknown_outcome(lab, monkeypatch):
    lab.service.set_gas_flow(0, 10, client="operator")
    monkeypatch.setattr(lab.mfc, "write", lambda packet: (_ for _ in ()).throw(OSError("bus lost")))
    result = lab.service.stop_gas_flow(0)
    assert result["locked"] and result["fault"]
    assert "bus lost" in result["error"]


def test_state_transaction_prevents_replacement_between_read_and_invalidation(
    tmp_path, monkeypatch
):
    tmp_path.chmod(0o750)
    store = StateStore(tmp_path / "state.json")
    other = StateStore(store.path)
    store.save({"phase": "ramping"})
    original = store._load
    attempted = []

    def load(directory):
        value = original(directory)
        # A second instance cannot replace the record during this transaction.
        with pytest.raises(StateError):
            other.save({"phase": "fault", "locked": True})
        attempted.append(True)
        return value

    monkeypatch.setattr(store, "_load", load)
    assert store.invalidate_resumable()
    assert attempted == [True]
    other.save({"phase": "fault", "locked": True})
    monkeypatch.setattr(store, "_load", original)
    assert not store.invalidate_resumable()
    assert store.load()["locked"] is True


def test_busy_state_lock_does_not_delay_output_stop(lab):
    lab.service.apply_setpoint(30, 10, client="operator")
    directory = lab.store._directory()
    try:
        with lab.store._transaction(directory):
            result = lab.service.stop_furnace()
        assert result["locked"]
        assert result["persistence_error"]
        assert lab.serial.registers[p.SRUN_REGISTER] == 1
    finally:
        os.close(directory)


@pytest.mark.parametrize("held", [False, True])
def test_recovered_manual_run_without_orphan_starts_grace(lab, held):
    lab.service.apply_setpoint(30, 60, client="operator")
    if held:
        lab.clock.advance(12)
        lab.service.lease.acquire("operator")
        assert lab.service.poll_once()["run_state_code"] == 2
    assert lab.store.load()["orphan_time"] is None
    resumed = lab.make(orphan_grace_min=0.1)
    before = lab.clock.wall()
    state = resumed.start(background=False)
    assert not state["locked"]
    assert state["lease"]["holder"] is None
    assert state["orphan_time"] == before
    assert lab.store.load()["orphan_time"] == before
    lab.clock.advance(7)
    assert resumed.poll_once()["run_state_code"] == 1


def test_expiry_persistence_fault_still_allows_explicit_acknowledgement(lab, monkeypatch):
    lab.service.apply_setpoint(30, 60, client="operator")
    original = lab.store.save
    monkeypatch.setattr(
        lab.store, "save", lambda value: (_ for _ in ()).throw(StateError("disk full"))
    )
    lab.clock.advance(4)
    assert lab.service.poll_once()["locked"]
    monkeypatch.setattr(lab.store, "save", original)
    lab.service.lease.acquire("operator")
    assert not lab.service.acknowledge(client="operator")["locked"]


def test_recovery_with_partially_configured_map_preserves_all_off_end_plan(lab):
    service = lab.make(gas_map={0: "test gas A"})
    service.start(background=False)
    service.lease.acquire("operator")
    service.start_sequence(recipe(gas={0: 20}), end_gas={}, end_gas_until_c=30, client="operator")
    restored = lab.make(gas_map={0: "test gas A"})
    assert not restored.start(background=False)["locked"]
    assert restored.status()["sequence"]["end_gas"] == {0: 0, 1: 0, 2: 0}


@pytest.mark.parametrize("operation", ["stop_furnace", "disconnect"])
def test_interrupted_stop_cannot_resume_previous_committed_run(lab, monkeypatch, operation):
    lab.service.start_sequence(recipe(hold=5), client="operator")

    def interrupted():
        raise SystemExit("simulated process loss before STOP confirmation")

    monkeypatch.setattr(lab.service.furnace, "set_stop", interrupted)
    with pytest.raises(SystemExit):
        if operation == "disconnect":
            lab.service.disconnect(client="operator")
        else:
            lab.service.stop_furnace()
    assert lab.store.load()["phase"] == "applying"
    # A new driver owns the same in-memory controller, which is still RUN.
    restored = lab.make()
    assert restored.start(background=False)["locked"]


@pytest.mark.parametrize(
    "operation,args",
    [
        ("stop_gas_flow", (0,)),
        ("stop_all_flow", ()),
        ("disconnect_flow_controller", ()),
        ("stop_water_flow", (10,)),
    ],
)
def test_interrupted_gas_stop_cannot_resume_committed_recipe(lab, monkeypatch, operation, args):
    lab.service.start_sequence(
        recipe(hold=5, gas={0: 20}), end_gas={}, end_gas_until_c=30, client="operator"
    )

    def interrupted(packet):
        raise SystemExit("simulated process loss during flow stop")

    with monkeypatch.context() as patcher:
        patcher.setattr(lab.mfc, "write", interrupted)
        with pytest.raises(SystemExit):
            getattr(lab.service, operation)(*args)
    assert lab.store.load()["phase"] == "applying"
    assert lab.make().start(background=False)["locked"]


@pytest.mark.parametrize("phase,locked", [("fault", True), ("applying", False)])
@pytest.mark.parametrize(
    "operation,args", [("stop_furnace", ()), ("stop_gas_flow", (0,)), ("stop_all_flow", ())]
)
def test_unstarted_stop_preserves_durable_acknowledgement(lab, phase, locked, operation, args):
    lab.store.save(dict(phase=phase, locked=locked))
    fresh = lab.make()
    result = getattr(fresh, operation)(*args)
    assert result["locked"]
    assert lab.store.load()["locked"]
    fresh.lease.acquire("operator")
    assert fresh.connect(client="operator")["locked"]
    assert not fresh.acknowledge(client="operator")["locked"]


@pytest.mark.parametrize(
    "method,args",
    [
        ("set_sequence", (recipe(),)),
        ("set_gas_flow", (0, 20)),
        ("connect_flow_controller", ()),
        ("apply_setpoint", (30, 10)),
    ],
)
def test_unstarted_commands_cannot_bypass_saved_fault(lab, method, args):
    saved = dict(phase="fault", locked=True)
    lab.store.save(saved)
    fresh = lab.make()
    fresh.lease.acquire("operator")
    before = (list(lab.serial.requests), list(lab.mfc.requests))
    with pytest.raises(ServiceError, match="Start or connect"):
        getattr(fresh, method)(*args, client="operator")
    assert lab.store.load() == saved
    assert before == (list(lab.serial.requests), list(lab.mfc.requests))


def test_unstarted_stop_with_busy_storage_still_stops_outputs(lab):
    lab.service.apply_setpoint(30, 10, client="operator")
    fresh = lab.make()
    directory = lab.store._directory()
    try:
        with lab.store._transaction(directory):
            result = fresh.stop_furnace()
        assert result["locked"] and result["persistence_error"]
        assert lab.serial.registers[p.SRUN_REGISTER] == 1
        assert all(lab.mfc.channel_state(unit)["actual_percent"] == 0 for unit in GAS_UNITS)
    finally:
        os.close(directory)


def test_ramp_over_program_time_is_refused_before_writes_without_lock(lab):
    service = lab.make(
        config=FurnaceConfig(port="sim://furnace", flow_port="sim://mfc", max_c=1000, max_ramp=10)
    )
    service.start(background=False)
    service.lease.acquire("operator")
    before = len(writes(lab.serial))
    with pytest.raises(ValueError, match="controller maximum is 3200.0"):
        service.apply_setpoint(1000, 0.2, client="operator")
    with pytest.raises(ValueError, match="controller maximum"):
        service.start_sequence(
            [dict(temperature_c=1000, ramp_rate_c_per_min=0.2, hold_minutes=1)], client="operator"
        )
    with pytest.raises(ValueError, match="controller maximum"):
        service.start_sequence(
            [
                dict(temperature_c=30, ramp_rate_c_per_min=10, hold_minutes=1),
                dict(temperature_c=1000, ramp_rate_c_per_min=0.2, hold_minutes=1),
            ],
            client="operator",
        )
    assert len(writes(lab.serial)) == before
    status = service.status()
    assert not status["locked"] and not status["sequence"]["running"]
    service.apply_setpoint(30, 10, client="operator")
    assert len(writes(lab.serial)) > before


@pytest.mark.parametrize(("rate", "message"), [(0.149, "controller maximum"), (0.04, "resolution")])
def test_ramp_rounded_by_the_controller_is_refused_before_writes(lab, rate, message):
    # 0.149 passes the time check but SPR stores 0.1; 0.04 stores 0.
    service = lab.make(
        config=FurnaceConfig(port="sim://furnace", flow_port="sim://mfc", max_c=1000, max_ramp=10)
    )
    service.start(background=False)
    service.lease.acquire("operator")
    before = len(writes(lab.serial))
    with pytest.raises(ValueError, match=message):
        service.apply_setpoint(500, rate, client="operator")
    with pytest.raises(ValueError, match=message):
        service.start_sequence(
            [dict(temperature_c=500, ramp_rate_c_per_min=rate, hold_minutes=1)], client="operator"
        )
    assert len(writes(lab.serial)) == before
    assert not service.status()["locked"]


def test_one_failed_poll_read_does_not_end_the_run(lab, monkeypatch):
    lab.service.start_sequence(recipe(hold=60), client="operator")
    enter_hold(lab)
    original = lab.service.furnace.get_current_values
    failures = []

    def flaky():
        if failures:
            failures.pop()
            raise minimalmodbus.InvalidResponseError("Checksum error in rtu mode")
        return original()

    monkeypatch.setattr(lab.service.furnace, "get_current_values", flaky)
    # 2 failures, a good read, 2 failures: the count restarts after each good read.
    for fail in (True, True, False, True, True):
        failures[:] = [fail] if fail else []
        lab.clock.advance(1)
        result = lab.service.poll_once()
        assert not result["locked"], result["fault"]
        assert result["sequence"]["phase"] == "holding"
    assert lab.serial.registers[p.SRUN_REGISTER] == 2
    # The third failure in a row ends the run.
    failures[:] = [True]
    assert lab.service.poll_once()["locked"]
    assert lab.serial.registers[p.SRUN_REGISTER] == 1


def test_locked_poll_keeps_controller_values_current(lab, monkeypatch):
    lab.service.apply_setpoint(30, 10, client="operator")
    monkeypatch.setattr(lab.service, "_flow_off", lambda: (_ for _ in ()).throw(OSError("MFC")))
    assert lab.service.stop_sequence()["locked"]
    before = lab.service.status()["sample_time"]
    lab.clock.advance(1)
    result = lab.service.poll_once()
    assert result["locked"]
    assert result["sample_time"] > before
    assert result["run_state_code"] == 1


def test_stop_skips_flow_readback_on_a_silent_mfc(lab):
    lab.mfc.reply_ascii = False
    lab.service.set_gas_flow(0, 20, client="operator")

    def reads():
        return sum(b"RFR" in packet or b"RGN" in packet for packet in lab.mfc.requests)

    before = reads()
    lab.service.stop_gas_flow(0)
    assert reads() == before
    # Channels 1 and 2 were never read: 1 read each (RGN, 8 tries), then none.
    lab.service.stop_sequence()
    assert reads() == before + 16
    lab.service.stop_sequence()
    lab.service.set_gas_flow(1, 20, client="operator")
    assert reads() == before + 16
    lab.service.inspect_gas_flow(0, client="operator")
    assert reads() == before + 24
    assert lab.mfc.channel_state(7)["target_percent"] == 0


def test_state_read_returns_the_last_state_while_an_operation_runs(lab, monkeypatch):
    lab.service.apply_setpoint(30, 10, client="operator")
    busy = threading.Lock()
    busy.acquire()
    monkeypatch.setattr(lab.service, "_operation_lock", busy)
    result = lab.service.status(wait=0.01)
    assert result["sequence"]["phase"] == "manual"
    assert result["lease"]["holder"] == "operator"


def test_parallel_stops_share_one_stop(lab):
    lab.service.set_gas_flow(0, 20, client="operator")
    waiting = [lab.service._stop_ticket() for _ in range(2)]
    lab.service.stop_sequence()
    with lab.service._operation_lock:
        # Requests that arrived before the stop began need no I/O of their own.
        assert not lab.service._stop_needed(waiting[0], "all")
        assert not lab.service._stop_needed(waiting[1], "gas0")
        assert lab.service._stop_needed(lab.service._stop_ticket(), "gas0")
    before = (len(lab.mfc.requests), len(writes(lab.serial)))
    lab.service.stop_all_flow()
    lab.service.stop_sequence()
    assert len(lab.mfc.requests) > before[0] and len(writes(lab.serial)) > before[1]


def test_command_waiting_when_a_stop_arrives_is_refused(lab, monkeypatch):
    control = lab.service.lease.control

    @contextlib.contextmanager
    def stop_arrives(client):
        lab.service.stop_sequence()
        with control(client):
            yield

    monkeypatch.setattr(lab.service.lease, "control", stop_arrives)
    with pytest.raises(ServiceError, match="stop arrived"):
        lab.service.apply_setpoint(30, 10, client="operator")
    assert lab.serial.registers[p.SRUN_REGISTER] == 1
    monkeypatch.setattr(lab.service.lease, "control", control)
    lab.service.apply_setpoint(30, 10, client="operator")
    assert lab.serial.registers[p.SRUN_REGISTER] != 1


def test_stop_after_close_sends_nothing_and_keeps_the_state(lab):
    lab.service.close()
    saved = lab.store.load()
    before = (len(lab.mfc.requests), len(lab.serial.requests), list(lab.factories))
    result = lab.service.stop_sequence()
    lab.service.stop_gas_flow(0)
    lab.service.stop_all_flow()
    assert not result["locked"]
    assert (len(lab.mfc.requests), len(lab.serial.requests), list(lab.factories)) == before
    assert lab.store.load() == saved


def test_gas_stop_during_a_run_holds_for_later_steps_and_the_end_plan(lab):
    steps = [
        dict(temperature_c=30, ramp_rate_c_per_min=60, hold_minutes=0, gas={0: 20, 1: 30}),
        dict(temperature_c=31, ramp_rate_c_per_min=60, hold_minutes=0, gas={0: 25, 1: 35}),
    ]
    lab.service.start_sequence(steps, end_gas={0: 10, 1: 10}, end_gas_until_c=0, client="operator")
    lab.service.stop_gas_flow(0)
    assert lab.mfc.channel_state(7)["target_percent"] == 0
    for _ in range(40):
        lab.clock.advance(5)
        if lab.service.poll_once()["sequence"]["phase"] == "cooling":
            break
    assert lab.service.status()["sequence"]["phase"] == "cooling"
    # Channel 0 stayed off through step 2 and the end plan; channel 1 followed both.
    assert lab.mfc.channel_state(7)["target_percent"] == 0
    assert lab.mfc.channel_state(8)["target_percent"] == 10


def test_later_step_ramp_rounded_by_the_controller_is_refused_before_writes(lab):
    # 470 C at 0.149 C/min passes the time check, but SPR stores 0.1 (4700 min).
    service = lab.make(
        config=FurnaceConfig(port="sim://furnace", flow_port="sim://mfc", max_c=1000, max_ramp=10)
    )
    service.start(background=False)
    service.lease.acquire("operator")
    steps = [
        dict(temperature_c=30, ramp_rate_c_per_min=10, hold_minutes=0),
        dict(temperature_c=500, ramp_rate_c_per_min=0.149, hold_minutes=1),
    ]
    before = len(writes(lab.serial))
    with pytest.raises(ValueError, match="controller maximum"):
        service.start_sequence(steps, client="operator")
    assert len(writes(lab.serial)) == before
    assert not service.status()["locked"]


def test_connect_flow_probes_the_gas_box_without_changing_any_output(lab):
    assert lab.service.flow_status()["gas_box"]["state"] == "unknown"
    lab.mfc.echo_solenoids = False
    lab.mfc.requests.clear()
    flow = lab.service.connect_flow_controller(client="operator")
    # The probe is an FC01 read on the relay board (sent again 1 time when no reply came):
    # no coil write and no MFC command.
    assert list(lab.mfc.requests) == [bytes.fromhex("04 01 00 00 00 10 3D 93")] * 2
    assert all(lab.mfc.channel_state(unit)["solenoid_open"] is False for unit in GAS_UNITS)
    assert flow["gas_box"]["state"] == "silent"
    assert flow["gas_box"]["source"] == "probe"
    assert flow["gas_box"]["message"] == "Gas box silent: no relay echo. Power cycle the gas box."
    assert [valve["open"] for valve in flow["gas_valves"]] == [None, None, None]
    assert not lab.service.status()["locked"]
    events = lab.service.events.since()["events"]
    assert [event["message"] for event in events].count(flow["gas_box"]["message"]) == 1
    lab.mfc.echo_solenoids = True
    flow = lab.service.probe_gas_box(client="operator")
    assert flow["gas_box"]["state"] == "answering"
    assert flow["gas_box"]["message"] is None


def test_valve_echo_updates_the_gas_box_state(lab):
    lab.service.set_gas_flow(0, 20, client="operator")
    assert lab.service.flow_status()["gas_box"]["state"] == "answering"
    lab.mfc.echo_solenoids = False
    flow = lab.service.set_gas_flow(0, 0, client="operator")
    # The lost echo was resent; the FC01 probe that followed was silent too.
    assert flow["gas_box"] == dict(
        state="silent",
        source="probe",
        checked_at=lab.clock.wall(),
        message="Gas box silent: no relay echo. Power cycle the gas box.",
    )
    assert flow["gas_valves"][0]["verified"] is False


def test_gas_box_probe_failure_is_unknown_and_does_not_lock(lab, monkeypatch):
    lab.service.connect_flow_controller(client="operator")
    monkeypatch.setattr(
        lab.service.flow_controller,
        "probe_gas_relay",
        lambda: (_ for _ in ()).throw(RuntimeError("Gas relay returned an invalid probe reply")),
    )
    flow = lab.service.probe_gas_box(client="operator")
    assert flow["gas_box"]["state"] == "unknown"
    assert flow["gas_box"]["message"] == (
        "Gas box probe failed: Gas relay returned an invalid probe reply"
    )
    assert not lab.service.status()["locked"]
    lab.service.disconnect_flow_controller()
    assert lab.service.flow_status()["gas_box"]["state"] == "unknown"


def test_gas_box_probe_requires_the_lease(lab):
    lab.service.lease.release("operator")
    with pytest.raises(ServiceError):
        lab.service.probe_gas_box(client="other")


def test_mfc_identity_read_needs_no_lease_and_only_reads(lab):
    with pytest.raises(ServiceError, match="connect_flow"):
        lab.service.read_mfc_identity(client="observer")
    lab.service.connect_flow_controller(client="operator")
    gas_box = lab.service.flow_status()["gas_box"]["state"]
    lab.mfc.read_replies = {8: {"RFS": "N00004E20", "RSN": "NSN-0042", "RCF": "N03E8"}}
    lab.mfc.requests.clear()
    controller = lab.service.flow_controller
    original = controller.read_identity

    def read_identity(unit, **kwargs):
        # A stop must never wait behind the reads.
        assert not lab.service._operation_lock._is_owned()
        return original(unit, **kwargs)

    controller.read_identity = read_identity
    lab.service.lease.release("operator")
    flow = lab.service.read_mfc_identity(client="observer")
    assert {packet[3:6] for packet in lab.mfc.requests} == {b"RFS", b"RSN", b"RCF"}
    rows = flow["gas_channels"]
    assert [row["identity"]["full_scale_sccm"] for row in rows] == [None, 200.0, None]
    assert rows[1]["identity"]["serial_number"] == "SN-0042"
    assert rows[1]["identity"]["gas_factor"] == 1.0
    assert rows[1]["identity"]["reads"]["RFS"]["raw"] == "N00004E20"
    assert rows[1]["identity"]["reads"]["RFS"]["status"] == "N"
    assert rows[1]["identity"]["read_at"] == lab.clock.wall()
    assert [read["reply"] for read in rows[0]["identity"]["reads"].values()] == ["silent"] * 3
    # Unsupported commands are silent by design: the gas box state does not change.
    assert flow["gas_box"]["state"] == gas_box
    assert not lab.service.status()["locked"]
    # One channel reads only that MFC.
    lab.mfc.requests.clear()
    lab.service.read_mfc_identity(2, client="observer")
    assert {packet[1:3] for packet in lab.mfc.requests} == {b"09"}
    # A new connection forgets the identity read before it.
    lab.service.disconnect_flow_controller()
    lab.service.lease.acquire("operator")
    lab.service.connect_flow_controller(client="operator")
    assert all(row["identity"] is None for row in lab.service.flow_status()["gas_channels"])


def raw_reads(transport):
    return [packet for packet in transport.requests if packet.startswith(b"\x02")]


def test_mfc_raw_read_batch_sends_only_reads_with_control_reads(lab):
    lab.service.connect_flow_controller(client="operator")
    lab.mfc.read_replies = {9: {"RAB": "N0123", "RZZ": "E"}}
    commands = [f"RA{chr(65 + i)}" for i in range(26)] + ["RZZ", "RAB"]
    lab.mfc.requests.clear()
    flow = lab.service.read_mfc_raw(2, commands, 0.3, 1, client="operator")
    summary = flow["mfc_raw_read"]
    assert (summary["state"], summary["sent"], summary["stop_reason"]) == ("done", 28, None)
    assert [(read["command"], read["raw"]) for read in summary["answered"]] == [
        ("RAB", "N0123"),
        ("RZZ", "E"),
        ("RAB", "N0123"),
    ]
    # RFR before the batch, before command 21, and after the last command.
    packets = raw_reads(lab.mfc)
    assert [index for index, packet in enumerate(packets) if packet[3:6] == b"RFR"] == [0, 21, 30]
    assert all(re.fullmatch(rb"\x0209R[A-Z]{2}\r", packet) for packet in packets)
    assert writes(lab.serial) == []
    event = lab.service.events.since(0)["events"][-1]
    assert event["message"] == "MFC raw read"
    assert len(event["fields"]["replies"]) == 28
    assert event["fields"]["replies"][1] == dict(
        command="RAB", reply="answered", raw="N0123", error=None
    )
    assert [read["after"] for read in event["fields"]["control_reads"]] == [0, 20, 28]
    # Gas state is untouched.
    assert lab.mfc.channel_state(9)["target_percent"] == 0
    assert lab.service.flow_status()["gas_channels"][2]["readback"] is None


@pytest.mark.parametrize(
    "commands, timeout, attempts",
    [
        (["SFR"], 0.6, 1),
        (["RST"], 0.6, 1),
        (["RUN"], 0.6, 1),
        (["RFR$1"], 0.6, 1),
        ([], 0.6, 1),
        (["RAB"] * 701, 0.6, 1),
        (["RAB"], 0.2, 1),
        (["RAB"], 0.6, 3),
        ("RAB", 0.6, 1),
    ],
)
def test_mfc_raw_read_refuses_bad_batches_before_sending(lab, commands, timeout, attempts):
    lab.service.connect_flow_controller(client="operator")
    lab.mfc.requests.clear()
    with pytest.raises(ValueError):
        lab.service.read_mfc_raw(2, commands, timeout, attempts, client="operator")
    assert raw_reads(lab.mfc) == []


def test_mfc_raw_read_needs_the_lease_and_all_gas_off(lab):
    with pytest.raises(ServiceError, match="connect_flow"):
        lab.service.read_mfc_raw(0, ["RAB"], client="operator")
    lab.service.connect_flow_controller(client="operator")
    with pytest.raises(ServiceError, match="lease"):
        lab.service.read_mfc_raw(0, ["RAB"], client="observer")
    lab.service.set_gas_flow(1, 5, client="operator")
    with pytest.raises(ServiceError, match="gas 2 has a target above 0"):
        lab.service.read_mfc_raw(0, ["RAB"], client="operator")
    lab.service.stop_gas_flow(1)
    lab.service._gas_valves[0]["open"] = True
    with pytest.raises(ServiceError, match="gas 1 valve is open"):
        lab.service.read_mfc_raw(0, ["RAB"], client="operator")
    lab.service._gas_valves[0]["open"] = False
    lab.service._sequence_running = True
    with pytest.raises(ServiceError, match="sequence is running"):
        lab.service.read_mfc_raw(0, ["RAB"], client="operator")
    lab.service._sequence_running = False
    assert (
        lab.service.read_mfc_raw(0, ["RAB"], client="operator")["mfc_raw_read"]["state"] == "done"
    )


def test_mfc_raw_read_stops_when_a_control_read_is_silent(lab):
    lab.service.connect_flow_controller(client="operator")
    lab.mfc.reply_ascii = False
    summary = lab.service.read_mfc_raw(0, ["RAB"], 0.3, 1, client="operator")["mfc_raw_read"]
    assert (summary["state"], summary["sent"]) == ("stopped", 0)
    assert summary["stop_reason"] == "the control read RFR was not answered"
    lab.mfc.reply_ascii = True
    controller = lab.service.flow_controller
    original = controller.read_raw_command
    count = [0]

    def read(unit, command, *args):
        # The box goes silent after the 25th command.
        count[0] += 1
        if count[0] > 26:
            lab.mfc.reply_ascii = False
        return original(unit, command, *args)

    controller.read_raw_command = read
    commands = [f"RK{chr(65 + i)}" for i in range(26)] * 2
    summary = lab.service.read_mfc_raw(0, commands, 0.3, 1, client="operator")["mfc_raw_read"]
    assert (summary["state"], summary["sent"]) == ("stopped", 40)
    assert summary["stop_reason"] == "the control read RFR was not answered"
    assert lab.service.events.since(0)["events"][-1]["level"] == "warning"


def test_mfc_raw_read_stops_on_a_stop_or_a_lost_lease(lab):
    lab.service.connect_flow_controller(client="operator")
    controller = lab.service.flow_controller
    original = controller.read_raw_command

    def stop_after_control(unit, command, *args):
        result = original(unit, command, *args)
        if command == "RAC":
            lab.service.stop_gas_flow(0)
        return result

    controller.read_raw_command = stop_after_control
    summary = lab.service.read_mfc_raw(0, ["RAB", "RAC", "RAD"], client="operator")["mfc_raw_read"]
    assert (summary["sent"], summary["stop_reason"]) == (2, "a stop arrived")

    def release_after(unit, command, *args):
        result = original(unit, command, *args)
        if command == "RAB":
            lab.service.lease.release("operator")
        return result

    controller.read_raw_command = release_after
    summary = lab.service.read_mfc_raw(0, ["RAB", "RAC"], client="operator")["mfc_raw_read"]
    assert (summary["sent"], summary["stop_reason"]) == (1, "the control lease was lost")


def test_connect_reads_full_scale_and_reports_flow_in_sccm(lab):
    lab.mfc.requests.clear()
    flow = lab.service.connect_flow_controller(client="operator")
    assert [packet for packet in raw_reads(lab.mfc)] == [
        b"\x0207RFS\r",
        b"\x0208RFS\r",
        b"\x0209RFS\r",
    ]
    rows = flow["gas_channels"]
    assert [(row["full_scale_sccm"], row["full_scale_source"]) for row in rows] == [
        (500.0, "RFS"),
        (100.0, "RFS"),
        (500.0, "RFS"),
    ]
    assert all(row["min_setpoint_percent"] == 2.0 for row in rows)
    lab.service.set_gas_flow(1, 10, client="operator")
    row = lab.service.flow_status()["gas_channels"][1]
    assert (row["target_sccm"], row["actual_sccm"]) == (10.0, 10.0)
    lab.mfc.flow_offsets[7] = -110
    row = lab.service.inspect_gas_flow(0, client="operator")["gas_channels"][0]
    assert row["actual_sccm"] == -5.5
    # A new connection reads full scale again.
    lab.service.disconnect_flow_controller()
    assert lab.service.flow_status()["gas_channels"][0]["full_scale_source"] == "configured"


def test_silent_full_scale_uses_the_configured_value_and_keeps_connect_short(lab):
    lab.mfc.read_replies = {unit: {"RFS": None} for unit in (7, 8, 9)}
    lab.mfc.requests.clear()
    rows = lab.service.connect_flow_controller(client="operator")["gas_channels"]
    # After the first silent MFC (8 tries of 150 ms) the others wait for their first flow read.
    assert raw_reads(lab.mfc) == [b"\x0207RFS\r"] * 8
    assert [(row["full_scale_sccm"], row["full_scale_source"]) for row in rows] == [
        (500.0, "configured"),
        (100.0, "configured"),
        (500.0, "configured"),
    ]
    lab.mfc.read_replies = {9: {"RFS": "N000186A0"}}
    lab.service.inspect_gas_flow(2, client="operator")
    row = lab.service.flow_status()["gas_channels"][2]
    assert (row["full_scale_sccm"], row["full_scale_source"]) == (1000.0, "RFS")
    # Unit 07 was already read (silent) on this connection: it is not read again.
    lab.mfc.requests.clear()
    lab.service.inspect_gas_flow(0, client="operator")
    assert b"\x0207RFS\r" not in raw_reads(lab.mfc)


def test_setpoint_below_two_percent_of_full_scale_is_refused(lab):
    lab.service.connect_flow_controller(client="operator")
    with pytest.raises(
        ValueError, match=r"Gas 2 setpoint 1.5 % is below .* 2 % of full scale \(2 sccm\)"
    ):
        lab.service.set_gas_flow(1, 1.5, client="operator")
    assert lab.mfc.channel_state(8)["target_percent"] == 0
    with pytest.raises(ValueError, match=r"Gas 1 setpoint 0.5 %.*\(10 sccm\)"):
        lab.service.start_sequence(recipe(gas={0: 0.5}), end_gas_until_c=30, client="operator")
    with pytest.raises(ValueError, match="Gas 3 setpoint"):
        lab.service.set_sequence(recipe(), end_gas={2: 1}, end_gas_until_c=30, client="operator")
    lab.service.set_gas_flow(1, 2, client="operator")
    assert lab.mfc.channel_state(8)["target_percent"] == 2
    lab.service.set_gas_flow(1, 0, client="operator")
    assert lab.mfc.channel_state(8)["target_percent"] == 0


def test_gas_flow_survives_a_lost_first_reply_and_reports_the_confirmed_setpoint(lab):
    lab.mfc.lose_reply_after_relay = True
    lab.service.connect_flow_controller(client="operator")
    row = lab.service.set_gas_flow(0, 20, client="operator")["gas_channels"][0]
    assert row["setpoint_verified"] is True
    assert (row["readback"], row["actual_percent"]) == ("measured", 20)
    assert lab.mfc.lost_replies >= 1
    assert not lab.service.status()["locked"]
    # A measured flow read does not clear the setpoint confirmation.
    row = lab.service.inspect_gas_flow(0, client="operator")["gas_channels"][0]
    assert row["setpoint_verified"] is True
    row = lab.service.stop_gas_flow(0)["gas_channels"][0]
    assert (row["target_percent"], row["setpoint_verified"]) == (0, True)
    assert lab.mfc.channel_state(7)["target_percent"] == 0


def test_a_silent_mfc_gets_one_setpoint_try_once_it_is_known_silent(lab):
    lab.mfc.reply_ascii = False
    lab.service.set_gas_flow(0, 20, client="operator")
    sfr = lambda: sum(b"SFR" in packet for packet in lab.mfc.requests)  # noqa: E731
    assert sfr() == p.FLOW_SETPOINT_ATTEMPTS
    row = lab.service.flow_status()["gas_channels"][0]
    assert (row["readback"], row["setpoint_verified"]) == ("unverified", False)
    lab.mfc.requests.clear()
    lab.service.stop_gas_flow(0)
    assert sfr() == 1
    lab.mfc.requests.clear()
    lab.service.set_gas_flow(0, 10, client="operator")
    assert sfr() == 1
    # The commands still reached the MFC.
    assert lab.mfc.channel_state(7)["target_percent"] == 10


def test_one_lost_relay_echo_is_no_silent_box(lab, monkeypatch):
    monkeypatch.setattr(p.time, "sleep", lambda _delay: None)
    lab.service.connect_flow_controller(client="operator")
    # 1 lost echo: the resend answers.
    lab.mfc.lose_relay_replies = 1
    flow = lab.service.set_gas_valve(1, False, client="operator")
    assert flow["gas_box"]["state"] == "answering"
    assert flow["gas_valves"][1]["verified"] is True
    assert flow["link_counts"]["relay"]["lost"] == 1
    # 2 lost echoes: the valve is unverified, but the FC01 probe answers: still no alarm.
    lab.mfc.lose_relay_replies = 2
    flow = lab.service.set_gas_valve(2, False, client="operator")
    assert flow["gas_box"]["state"] == "answering"
    assert flow["gas_box"]["source"] == "probe"
    assert flow["gas_valves"][2]["verified"] is False
    assert flow["link_counts"]["relay"]["lost"] == 3
    events = lab.service.events.since()["events"]
    assert all("Gas box silent" not in event["message"] for event in events)
    lost = [event["fields"] for event in events if event["message"] == "Gas line reply lost"]
    assert [
        (item["link"], item["tries"], item["lost"]) for item in lost if item["link"] == "relay"
    ] == [
        ("relay", 2, 1),
        ("relay", 2, 2),
    ]
    assert not lab.service.status()["locked"]
