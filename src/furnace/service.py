"""Furnace monitoring, bounded recipes, and durable client-loss recovery.

Construction opens nothing. Call start() to attach and recover, then optionally
run the poll thread. Tests and embedding can use start(background=False) and
poll_once(). Factories receive validated configuration and must return the real
driver interface. All output changes use one operation lock. A controlling
client must hold lease before a non-stop command. Stop bypasses lease failures.
Non-stop commands require completed recovery through start() or connect().

Gas map and idle gas settings are JSON objects keyed by channel 0, 1, or 2.
MG400_FURNACE_GAS_MAP maps channels to labels. Unlabelled channels show Gas 1 to Gas 3.
A gas name that the MFC reports (RGN) replaces the label once it is read.
MG400_FURNACE_IDLE_GAS maps channels to percent (unspecified channels are off).
The orphan grace is fixed at 15 minutes.
Signal handlers belong to the application: SIGTERM must call close().
"""

import copy
import json
import math
import os
import termios
import threading
import time
from functools import wraps

import minimalmodbus

from labkit.errors import ServiceError
from labkit.events import EventLog
from labkit.lease import Lease

from . import controller as protocol
from .config import FurnaceConfig, serial_port
from .controller import GAS_UNIT_IDS, Furnace, MFCFlowController, check_program_minutes
from .state import StateError, StateStore

# Minutes without a lease renewal before an orphaned run cools down.
ORPHAN_GRACE_MIN = 15
# While locked after a failed stop, the poll loop repeats the stop at this interval.
STOP_RETRY_S = 5.0
# A run faults only after this many polls in a row fail to read the controller.
POLL_READ_FAILURES = 3
# The controller link counts as lost when controller reads fail for this time.
LINK_STALE_S = 10.0
# While locked with a lost controller link, a read-only reopen of the port runs at this interval.
LINK_RETRY_S = 2.0
# A read error of these types comes from the serial port, not from the controller's reply.
# Modbus reply errors (timeout, checksum) are OSError subclasses but are not port errors.
LINK_ERRORS = (OSError, termios.error)
# Longest hold of 1 step: 30 days.
MAX_HOLD_MIN = 43_200
# The end-gas plan ends after this time even if PV stays above its threshold.
COOLING_MAX_S = 24 * 3600
# A raw MFC read batch: at most 700 commands (all R[A-Z][A-Z] minus the denylist on 1 unit),
# with an RFR control read first, before every 20th command and after the last one.
MFC_RAW_READ_MAX_COMMANDS = 700
MFC_RAW_READ_CONTROL_EVERY = 20
# A step that has not reached its target after this multiple of its ramp time raises a
# warning, never sooner than STEP_REACH_MIN_S. A warning never stops the run.
STEP_REACH_FACTOR = 2
STEP_REACH_MIN_S = 30 * 60
# The end-gas plan raises a warning when PV is still above its threshold after this time.
COOLING_WARN_S = 12 * 3600
FRAME_METADATA_FIELDS = (
    "temperature_sample_time",
    "temperature_c",
    "target_c",
    "ramp_rate_c_per_min",
    "furnace_state",
    "sequence_running",
    "sequence_step",
    "sequence_phase",
    "gas_1_target_percent",
    "gas_2_target_percent",
    "gas_3_target_percent",
)


GAS_BOX_SILENT = "Gas box silent: no relay echo. Power cycle the gas box."


def _port_error(error):
    return isinstance(error, LINK_ERRORS) and not isinstance(error, minimalmodbus.ModbusException)


def port_device(port):
    """Return the device node that a /dev path names now, or None when it is absent.

    A by-id path follows a replugged adapter to its new ttyUSB node. Other paths
    (simulators) return themselves.
    """
    if not isinstance(port, str) or not port.startswith("/dev/"):
        return port
    try:
        return os.path.realpath(port, strict=True)
    except OSError:
        return None


def _controlled(method):
    @wraps(method)
    def call(self, *args, client=None, **kwargs):
        if client is None:
            raise ServiceError(409, "Acquire the control lease before sending a command.")
        stops = self._stop_requests
        with self.lease.control(client):
            with self._operation_lock:
                # A stop that arrived while this command waited must not be undone by it.
                if self._stop_requests != stops:
                    raise ServiceError(409, "A stop arrived before this command ran. Send again.")
                if self._locked and method.__name__ != "connect":
                    raise ServiceError(409, "Acknowledge the furnace fault before control.")
                if self._closed:
                    raise ServiceError(409, "The service is closed.")
                if not self._initialized and method.__name__ != "connect":
                    raise ServiceError(409, "Start or connect the service before sending commands.")
                result = method(self, *args, **kwargs)
        self._notify_pending()
        return self.status() if result is None else result

    return call


def _json_setting(value, name):
    if value is None:
        value = os.environ.get(name)
    if isinstance(value, str):

        def unique(pairs):
            result = {}
            for key, item in pairs:
                if key in result:
                    raise ValueError(f"Duplicate {name} key: {key}")
                result[key] = item
            return result

        value = json.loads(value, object_pairs_hook=unique)
    if value is not None and not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return value


class FurnaceService:
    """Serialize driver access and retain the source's ramp/HOLD timer rules."""

    def __init__(
        self,
        poll_interval=1.0,
        target_tolerance_c=1.0,
        port=None,
        slave_address=None,
        flow_port=None,
        *,
        config=None,
        gas_map=None,
        idle_gas=None,
        orphan_grace_min=None,
        state_store=None,
        furnace_factory=None,
        flow_factory=None,
        clock=time.monotonic,
        wall_clock=time.time,
        lease_seconds=3,
        port_probe=port_device,
    ):
        self.config = config or FurnaceConfig.from_env(
            port=port, slave_address=slave_address, flow_port=flow_port
        )
        self.port = self.config.port if port is None else serial_port(port, "MG400_FURNACE_SERIAL")
        self.slave_address = (
            self.config.slave_address
            if slave_address is None
            else protocol.resolve_slave_address(slave_address)
        )
        self.flow_port = (
            self.config.flow_port
            if flow_port is None
            else serial_port(flow_port, "MG400_MFC_SERIAL")
        )
        self.poll_interval = self._number(poll_interval, "Poll interval", exclusive_minimum=0)
        self.target_tolerance_c = self._number(target_tolerance_c, "Target tolerance", minimum=0)
        self.clock, self.wall_clock = clock, wall_clock
        self.orphan_grace_min = self._number(
            ORPHAN_GRACE_MIN if orphan_grace_min is None else orphan_grace_min,
            "Orphan grace",
            minimum=0,
        )
        self.gas_map = self._gas_map(_json_setting(gas_map, "MG400_FURNACE_GAS_MAP"))
        self.idle_gas = self._gas_plan(
            _json_setting(idle_gas, "MG400_FURNACE_IDLE_GAS") or {}, complete=True
        )
        self.store = state_store if state_store is not None else StateStore()
        self._furnace_factory = furnace_factory or (lambda **kw: Furnace.attach(**kw))
        self._flow_factory = flow_factory or MFCFlowController
        self._operation_lock = threading.RLock()
        self._stop_ticket_lock = threading.Lock()
        # Stop requests received, and per stop key the request count when a stop began.
        self._stop_requests = 0
        self._stops_begun = {}
        self._transports_closed = False
        self._state_lock = self._io_lock = self._flow_io_lock = self._operation_lock
        self._furnace = self._flow_controller = None
        self._stop_event = threading.Event()
        self._thread = None
        self._closed = False
        self._initialized = False
        self._locked = False
        self._fault = self._error = self._flow_error = self._persistence_error = None
        self._output_stopped = True
        self._steps = []
        self._sequence_running = False
        self._sequence_index = None
        self._sequence_phase = "idle"
        self._sequence_started_at = self._hold_started_at = self._hold_started_wall = None
        self._orphan_started_wall = None
        self._orphan_started_at = None
        self._active_target = self._active_ramp = None
        self._applied_signature = None
        self._end_gas = None
        self._end_gas_until_c = None
        self._cooling_started_wall = None
        self._step_started_at = self._step_reach_s = None
        self._warning = None
        self._gas_targets = {}
        # Summary of the last read_mfc_raw batch; the event log holds every raw reply.
        self._mfc_raw_read = None
        self._last_persist_at = self.clock()
        self._stop_retry_at = None
        self._read_failures = 0
        self._port_probe = port_probe
        # state: "disconnected" (not opened, or closed on request), "connected" or "lost".
        # device: the node the open handle uses; lost_at and restored_at: wall-clock times.
        self._link = dict(
            state="disconnected", device=None, lost_at=None, restored_at=None, error=None
        )
        self._link_retry_at = None
        # Monotonic time of the first failed read after the last good read.
        self._read_failing_since = None
        self._last_status = None
        self._notifications = []
        self.on_sequence_end = None
        self.events = EventLog(clock=wall_clock)
        self.lease = Lease(lease_seconds, clock, on_expire=self.on_lease_expired)
        self._snapshot = dict(
            sample_time=None,
            pv=None,
            sv=None,
            stored_sv=None,
            ramp=None,
            run_state_code=None,
            run_state="DISCONNECTED",
            auxiliary_output=None,
        )
        self._flow_channels = {
            ("gas", unit): dict(
                channel_index=channel,
                channel_number=channel + 1,
                unit_id=unit,
                gas_name=self.gas_map.get(channel, f"Gas {channel + 1}"),
                # The name the MFC reports (RGN), read once per connection; None until read.
                mfc_gas_name=None,
                actual_percent=None,
                # Reply status character of the last measured RFR ("N" normal).
                controller_status=None,
                # Wall-clock time of the last measured RFR reply.
                measured_at=None,
                target_percent=None,
                available=False,
                error=None,
                write_only=True,
                setpoint_verified=False,
                # None: not read yet; "measured": the MFC answered RFR;
                # "unverified": the MFC did not answer (or not read since a stop).
                readback=None,
                # Last read_mfc_identity result (RFK full scale, RSR, RGT); None until read.
                identity=None,
            )
            for channel, unit in enumerate(GAS_UNIT_IDS)
        }
        self._gas_valves = {
            channel: dict(
                channel_index=channel, channel_number=channel + 1, open=None, verified=False
            )
            for channel in range(3)
        }
        self._gas_box = self._gas_box_unknown()

    @property
    def connected(self):
        return self._furnace is not None and self._furnace.connected

    @property
    def furnace(self):
        return self._furnace

    @property
    def flow_connected(self):
        return bool(self._flow_controller is not None and self._flow_controller.connected)

    @property
    def flow_controller(self):
        return self._flow_controller

    def start(self, *, background=True):
        """Attach without output writes, recover, then start optional polling."""
        with self._operation_lock:
            if self._closed:
                raise RuntimeError("The service is closed")
            self._connect()
            if background and self._thread is None:
                self._thread = threading.Thread(
                    target=self._loop, name="furnace-monitor", daemon=True
                )
                self._thread.start()
        return self.status()

    def _connect(self):
        if self._initialized and self._link["state"] == "lost":
            # A closed lost link reopens at once, read-only, as the poll does. An open
            # handle with a lost link refuses commands until the poll settles it.
            error = self._reopen_link() if self._furnace is None else self._link["error"]
            if error is not None:
                raise ServiceError(409, f"Controller link lost: {error}")
            return
        if self._furnace is not None:
            if not self.connected:
                raise RuntimeError(
                    "Furnace connection was lost; restart and recover before control"
                )
            if self._initialized:
                return
        else:
            self._open_furnace()
        try:
            self._snapshot = self._read_snapshot(track=False)
            self._recover()
        except Exception as error:
            self._fail(error, idle=True)
        self._initialized = True

    @_controlled
    def connect(self, port=None):
        if port is not None and port != self.port:
            raise ValueError("Set the furnace port before starting the service")
        self._connect()

    @_controlled
    def disconnect(self, stop_output=True):
        if not stop_output and (self._sequence_running or not self._output_stopped):
            raise ValueError("Stop active output before disconnecting the furnace")
        self._sequence_running = False
        self._sequence_phase = "stopped"
        self._hold_started_at = self._hold_started_wall = None
        self._warning = None
        self._orphan_started_at = self._orphan_started_wall = None
        if not self._prepare_stop():
            return
        errors = self._stop_outputs()
        if errors:
            self._fail(RuntimeError("; ".join(str(error) for error in errors)))
            return
        self._persist_or_fail()
        if self._furnace is not None:
            self._furnace.close(stop_output=False)
            self._furnace = None
        self._link.update(state="disconnected", device=None)
        self._snapshot.update(sv=None, run_state_code=None, run_state="DISCONNECTED")

    # Controller link supervision. A lost link shows connected false with its time.
    # The reopen only reads: heat and gas commands come only from the stop paths.

    def _link_up(self):
        return self.connected and self._link["state"] == "connected"

    def _open_furnace(self):
        """Open the controller port. Attach reads registers only; success proves the link."""
        self._furnace = self._furnace_factory(
            port=self.port, slave_address=self.slave_address, config=self.config
        )
        self._link_read_ok(device=self._port_probe(self.port))
        return self._furnace

    def _link_read_failed(self, error):
        if self._read_failing_since is None:
            self._read_failing_since = self.clock()
        if _port_error(error):
            self._link_lost(error)

    def _link_read_ok(self, device=None):
        self._read_failing_since = None
        if device is not None:
            self._link["device"] = device
        if self._link["state"] == "connected":
            return
        restored = self._link["state"] == "lost"
        self._link.update(state="connected", error=None)
        if restored:
            self._link["restored_at"] = self.wall_clock()
            self.events.add(
                "info",
                "Controller link restored",
                device=self._link["device"],
                locked=self._locked,
            )

    def _link_lost(self, error):
        self._link["error"] = str(error)
        if self._link["state"] == "lost":
            return
        self._link.update(state="lost", lost_at=self.wall_clock(), restored_at=None)
        self._link_retry_at = None
        self.events.add("error", "Controller link lost", error=str(error))

    def _check_link(self):
        """Mark the link lost when the adapter is gone or replaced, or readings are stale."""
        if self._furnace is None or self._link["state"] != "connected":
            return
        device, opened = self._port_probe(self.port), self._link["device"]
        if device is None:
            self._link_lost(f"Controller adapter is absent: {self.port}")
        elif opened is not None and device != opened:
            self._link_lost(f"Controller adapter moved from {opened} to {device}")
        elif (
            self._read_failing_since is not None
            and self.clock() - self._read_failing_since >= LINK_STALE_S
        ):
            self._link_lost(f"Controller reads failed for {LINK_STALE_S:g} s")

    def _reopen_link(self):
        """Close the dead handle and open the port again. Return None or the error.

        Only reads: the lock, the fault and the outputs do not change.
        """
        self._furnace, dead = None, self._furnace
        self._close_quietly(dead)
        self._link_retry_at = self.clock() + LINK_RETRY_S
        if self._port_probe(self.port) is None:
            error = f"Controller adapter is absent: {self.port}"
            self._link["error"] = error
            return error
        try:
            self._open_furnace()
            self._snapshot = self._read_snapshot(track=False)
        except Exception as error:
            self._furnace, dead = None, self._furnace
            self._close_quietly(dead)
            self._link_lost(error)
            return str(error)
        return None

    def _supervise_link(self):
        """Poll step: detect a lost link; while locked, reopen it read-only."""
        self._check_link()
        # Unlocked, the failed reads count to the poll fault as before. A pending stop
        # retry reopens the port itself to send STOP.
        if self._link["state"] != "lost" or not self._locked or self._stop_retry_at is not None:
            return
        if self._link_retry_at is None or self.clock() >= self._link_retry_at:
            self._reopen_link()

    @staticmethod
    def _gas_box_unknown(message=None):
        # state: "unknown" (not checked), "answering" or "silent" (receives, sends no reply).
        return dict(state="unknown", source=None, checked_at=None, message=message)

    def _note_gas_box(self, answered, source):
        """Record whether the relay board answered a probe or a valve write."""
        before = self._gas_box["state"]
        self._gas_box = dict(
            state="answering" if answered else "silent",
            source=source,
            checked_at=self.wall_clock(),
            message=None if answered else GAS_BOX_SILENT,
        )
        if not answered and before != "silent":
            self.events.add("warning", GAS_BOX_SILENT, source=source)

    def _note_valve_echo(self, valve):
        """Record a valve write. A lost echo alone does not make the box silent.

        The driver already sent the coil write a second time. When that echo is lost too,
        the no-change FC01 probe (2 tries) decides: the box is silent only when it is silent
        as well. The valve itself stays unverified either way.
        """
        if valve.get("verified") is True or self._gas_box["state"] == "silent":
            self._note_gas_box(valve.get("verified") is True, "valve")
            return
        self._probe_gas_box()

    def _note_lost_reply(self, kind, command, tries, lost, answered):
        """Driver callback: an MFC or relay exchange lost at least 1 reply."""
        # A silent MFC read is not news (readback shows "unverified"); record a lost MFC
        # reply only when a resend got the answer. Record every lost relay reply.
        if kind == "mfc" and not answered:
            return
        self.events.add(
            "info",
            "Gas line reply lost",
            link=kind,
            command=command,
            tries=tries,
            lost=lost,
            answered=answered,
        )

    def _probe_gas_box(self):
        """Send the no-change relay probe. It never fails the service or locks it."""
        try:
            answered = self._flow_controller.probe_gas_relay()
        except Exception as error:
            self._gas_box = self._gas_box_unknown(f"Gas box probe failed: {error}")
            return
        self._note_gas_box(answered, "probe")

    @_controlled
    def probe_gas_box(self):
        self._ensure_flow_controller()
        self._probe_gas_box()
        return self.flow_status()

    def _forget_mfc_readings(self):
        """A new connection may reach other MFCs: drop names and flows read before it."""
        for channel, unit in enumerate(GAS_UNIT_IDS):
            self._flow_channels[("gas", unit)].update(
                gas_name=self.gas_map.get(channel, f"Gas {channel + 1}"),
                mfc_gas_name=None,
                actual_percent=None,
                controller_status=None,
                measured_at=None,
                available=False,
                readback=None,
                identity=None,
            )

    def _ensure_flow_controller(self):
        if self._flow_controller is None:
            self.flow_port = serial_port(self.flow_port, "MG400_MFC_SERIAL")
            self._flow_controller = self._flow_factory(port=self.flow_port)
            self._flow_controller.on_lost_reply = self._note_lost_reply
            self._gas_box = self._gas_box_unknown()
            self._forget_mfc_readings()
        if not self.flow_connected:
            raise RuntimeError("Flow controller connection was lost")
        return self._flow_controller

    @_controlled
    def connect_flow_controller(self, port=None):
        if port is not None:
            if self._flow_controller is not None and port != self.flow_port:
                raise ValueError("Disconnect the flow controller before changing ports")
            self.flow_port = serial_port(port, "MG400_MFC_SERIAL")
        self._ensure_flow_controller()
        self._persist_or_fail()
        self._probe_gas_box()
        self._read_full_scales()
        return self.flow_status()

    def _read_full_scales(self):
        """Read RFS of each MFC once per connection. Reads only; never fails the service.

        Skipped when the relay board did not answer. After the first MFC that gives no reply
        (2 s), the others wait for their first flow read: connect stays short.
        """
        if (self._gas_box or {}).get("state") != "answering":
            return
        for unit in GAS_UNIT_IDS:
            try:
                result = self._flow_controller.read_full_scale(unit)
            except Exception as error:
                self.events.add(
                    "warning", "MFC full scale read failed", unit_id=unit, error=str(error)
                )
                return
            if result["reply"] != "answered":
                return

    def disconnect_flow_controller(self, stop_output=True):
        if not stop_output:
            raise ValueError("Flow output must stop before disconnect")
        with self._operation_lock:
            if not self._prepare_stop():
                return self.flow_status()
            try:
                self._flow_off()
                self._persist()
            except Exception as error:
                self._fail(error)
            if self._flow_controller is not None:
                self._flow_controller.close(stop_output=False)
                self._flow_controller = None
                self._gas_box = self._gas_box_unknown()
        return self.flow_status()

    @staticmethod
    def _gas_map(value):
        result = {}
        for key, label in (value or {}).items():
            channel = MFCFlowController._gas_channel(key)
            if channel in result or not isinstance(label, str) or not label.strip():
                raise ValueError("Gas map needs distinct channels and nonempty labels")
            result[channel] = label.strip()
        return result

    def _full_scale(self, unit):
        """Full scale in sccm and its source ("RFS" read at connect, or "configured")."""
        controller = getattr(self, "_flow_controller", None)
        if controller is not None:
            return controller.full_scale(unit)
        return protocol.CONFIGURED_FULL_SCALE_SCCM.get(unit), "configured"

    def _check_setpoint(self, channel, percent):
        """Refuse a setpoint above 0 but below the MFC minimum (2 % of full scale, per CAP)."""
        minimum = protocol.MIN_SETPOINT_PERCENT
        if 0 < percent < minimum:
            scale, _ = self._full_scale(GAS_UNIT_IDS[channel])
            sccm = f" ({minimum * scale / 100:g} sccm)" if scale else ""
            raise ValueError(
                f"Gas {channel + 1} setpoint {percent:g} % is below the MFC minimum of "
                f"{minimum:g} % of full scale{sccm}. Send 0 to stop the gas."
            )
        return percent

    def _gas_plan(self, value, *, complete=False, check_minimum=True):
        if not isinstance(value, dict):
            raise ValueError("Gas plan must be a channel-to-percent object")
        result = {}
        for key, percent in value.items():
            channel = MFCFlowController._gas_channel(key)
            if channel in result:
                raise ValueError("Duplicate gas channel")
            result[channel] = self._number(percent, "Flow percentage", minimum=0, maximum=100)
            if check_minimum:
                self._check_setpoint(channel, result[channel])
        if complete:
            result = {channel: result.get(channel, 0.0) for channel in range(3)}
        return result

    def _read_flow(self, channel):
        unit = MFCFlowController.gas_unit_id(channel)
        snapshot = self._flow_channels[("gas", unit)]
        try:
            current = self._flow_controller.gas_channel_status(channel)
        except RuntimeError as error:
            if str(error) != f"MFC unit {unit} returned an empty response":
                raise
            snapshot.update(
                actual_percent=None,
                available=False,
                readback="unverified",
                measured_at=None,
                error=None,
                write_only=True,
            )
        else:
            # The first answered flow read of a connection also reads RFS (cached; reads only).
            try:
                self._flow_controller.read_full_scale(unit)
            except Exception as error:
                self.events.add(
                    "warning", "MFC full scale read failed", unit_id=unit, error=str(error)
                )
            # A closed MFC reads a small signed zero offset, and flow can overshoot above
            # 100 % for a moment: only refuse invalid numbers.
            self._number(current["actual_percent"], "Flow readback")
            snapshot.update(current)
            mfc_name = current.get("mfc_gas_name")
            snapshot.update(
                gas_name=mfc_name or self.gas_map.get(channel, f"Gas {channel + 1}"),
                readback="measured",
                measured_at=self.wall_clock(),
            )
        return snapshot

    def _zero_gas(self, channel):
        """Attempt zero and both closes without restoring a previous flow via SVN."""
        controller = self._ensure_flow_controller()
        unit = controller.gas_unit_id(channel)
        errors = []
        snapshot = self._flow_channels[("gas", unit)]
        silent = snapshot.get("readback") == "unverified"
        snapshot.update(
            actual_percent=None,
            available=False,
            setpoint_verified=False,
            readback="unverified",
            measured_at=None,
        )
        try:
            # At most 2 tries (1 on a silent MFC): the relay close below is the real shutoff.
            attempts = 1 if silent else protocol.FLOW_STOP_SETPOINT_ATTEMPTS
            confirmed = controller.send_setpoint(unit, "0", attempts)
            controller._controlled_unit_ids.add(unit)
        except Exception as error:
            errors.append(error)
        else:
            # Report a zero target only after the controller took it; gas may still flow.
            snapshot.update(target_percent=0.0, setpoint_verified=confirmed)
            self._gas_targets[channel] = 0.0
        try:
            self._gas_valves[channel] = controller.set_gas_valve(channel, False)
            self._note_valve_echo(self._gas_valves[channel])
        except Exception as error:
            self._gas_valves[channel].update(open=None, verified=False)
            errors.append(error)
        if errors:
            raise RuntimeError("; ".join(str(error) for error in errors))
        if not silent:
            self._read_flow(channel)

    def _set_gas_flow(self, channel, percent):
        if percent == 0:
            self._zero_gas(channel)
            return
        controller = self._ensure_flow_controller()
        unit = controller.gas_unit_id(channel)
        silent = self._flow_channels[("gas", unit)].get("readback") == "unverified"
        # Every stop sends SVC, and a restarted process does not remember it: always send SVN.
        # Prime the new target first so SVN cannot restore an older setpoint.
        attempts = 1 if silent else protocol.FLOW_SETPOINT_ATTEMPTS
        confirmed = controller.send_setpoint(unit, f"{round(percent * 100):X}", attempts)
        controller._controlled_unit_ids.add(unit)
        controller._send_without_response(unit, "SVN")
        controller._valve_override_units.discard(unit)
        self._gas_valves[channel] = controller.set_gas_solenoid(channel, True)
        self._note_valve_echo(self._gas_valves[channel])
        self._gas_targets[channel] = percent
        # setpoint_verified: the MFC answered "OK" to SFR.
        self._flow_channels[("gas", unit)].update(
            target_percent=percent, setpoint_verified=confirmed
        )
        # A silent MFC costs up to 8 read tries of 150 ms under the lock: skip it here.
        # inspect_gas_flow still reads a silent channel.
        if not silent:
            self._read_flow(channel)

    def _apply_gas(self, plan):
        if plan is None:
            return
        for channel, percent in plan.items():
            self._set_gas_flow(channel, percent)

    @_controlled
    def set_gas_flow(self, channel, flow_percent):
        channel = MFCFlowController._gas_channel(channel)
        percent = self._number(flow_percent, "Flow percentage", minimum=0, maximum=100)
        self._check_setpoint(channel, percent)
        self._transition(lambda: self._set_gas_flow(channel, percent))
        return self.flow_status()

    @_controlled
    def set_gas_valve(self, channel, opened):
        channel = MFCFlowController._gas_channel(channel)
        if not isinstance(opened, bool):
            raise ValueError("opened must be true or false")
        self._transition(lambda: self._set_gas_flow(channel, 100.0 if opened else 0.0))
        return self.flow_status()

    @_controlled
    def inspect_gas_flow(self, channel):
        channel = MFCFlowController._gas_channel(channel)
        self._ensure_flow_controller()
        try:
            self._read_flow(channel)
        except Exception as error:
            self._fail(error)
            raise
        return self.flow_status()

    def _identity_controller(self):
        with self._operation_lock:
            if self._closed:
                raise ServiceError(409, "The service is closed.")
            controller = self._flow_controller
            if controller is None or not controller.connected:
                raise ServiceError(409, "Connect the gas box first (connect_flow).")
            return controller

    def check_mfc_identity_read(self, channel=None):
        """Refuse an identity read before it starts: bad channel or no gas box connection."""
        if channel is not None:
            MFCFlowController._gas_channel(channel)
        self._identity_controller()

    def read_mfc_identity(self, channel=None, *, client=None):
        """Read MFC full scale (RFK), serial number (RSR) and gas table (RGT). Read only.

        Needs a connected gas box, but no lease, heating or gas state. The reads run outside
        the operation lock, so a stop never waits behind them; the bus lock holds each read
        for at most 1 s, and all reads of one request stop after 6 s. A silent or refused
        read does not mark the gas box silent: MFCW does not answer commands it lacks.
        """
        channels = range(3) if channel is None else [MFCFlowController._gas_channel(channel)]
        controller = self._identity_controller()
        deadline = self.clock() + protocol.IDENTITY_READ_TOTAL_SECONDS
        results = {}
        for item in channels:
            unit = GAS_UNIT_IDS[item]
            value = controller.read_identity(unit, deadline=deadline, clock=self.clock)
            value["read_at"] = self.wall_clock()
            results[unit] = value
        with self._operation_lock:
            # A reconnect during the reads may reach other MFCs: keep only this connection's.
            if self._flow_controller is controller:
                for unit, value in results.items():
                    self._flow_channels[("gas", unit)]["identity"] = value
        self.events.add(
            "info",
            "MFC identity read",
            client=client,
            replies={
                f"{unit:02d}": {name: read["reply"] for name, read in value["reads"].items()}
                for unit, value in results.items()
            },
        )
        return self.flow_status()

    def _raw_read_blocker(self):
        """Return why gas could be flowing now, or None. Call under the operation lock."""
        if self._sequence_running or self._sequence_phase == "cooling":
            return "a furnace sequence is running"
        for channel, percent in sorted(self._gas_targets.items()):
            if percent:
                return f"gas {channel + 1} has a target above 0 %"
        for channel, valve in sorted(self._gas_valves.items()):
            if valve.get("open") is True:
                return f"gas {channel + 1} valve is open"
        return None

    def check_mfc_raw_read(self, channel, commands, timeout=0.6, attempts=1, *, client=None):
        """Refuse a raw read batch before it starts; return the checked arguments."""
        channel = MFCFlowController._gas_channel(channel)
        if not isinstance(commands, list) or not commands:
            raise ValueError("commands must be a nonempty list")
        if len(commands) > MFC_RAW_READ_MAX_COMMANDS:
            raise ValueError(f"A raw read batch has at most {MFC_RAW_READ_MAX_COMMANDS} commands")
        for command in commands:
            MFCFlowController.check_raw_read(command, timeout, attempts)
        if client is None or self.lease.holder != client:
            raise ServiceError(409, "Acquire the control lease before sending a command.")
        controller = self._identity_controller()
        with self._operation_lock:
            if self._locked:
                raise ServiceError(409, "Acknowledge the furnace fault before control.")
            if (self._mfc_raw_read or {}).get("state") == "running":
                raise ServiceError(409, "A raw MFC read is running. Wait for its result.")
            blocker = self._raw_read_blocker()
            if blocker:
                raise ServiceError(409, f"Raw MFC reads need all gas off: {blocker}.")
        return controller, channel, list(commands), float(timeout), attempts

    def read_mfc_raw(self, channel, commands, timeout=0.6, attempts=1, *, client=None):
        """Send a batch of whitelisted raw reads (``^R[A-Z]{2}$``, no data) to 1 MFC.

        Needs the lease and all gas off, with no sequence. An RFR control read goes first,
        before every 20th command and after the last; the batch stops when a control read is
        not answered, on a stop, a lost lease, a new gas box connection, or gas that starts.
        Runs outside the operation lock, so a stop does not wait. Never sends data or a write.
        """
        controller, channel, commands, timeout, attempts = self.check_mfc_raw_read(
            channel, commands, timeout, attempts, client=client
        )
        unit = GAS_UNIT_IDS[channel]
        with self._operation_lock:
            stops = self._stop_requests
            summary = dict(
                state="running",
                unit_id=unit,
                channel_index=channel,
                client=client,
                requested=len(commands),
                sent=0,
                timeout_s=timeout,
                attempts=attempts,
                started_at=self.wall_clock(),
                finished_at=None,
                stop_reason=None,
                answered=[],
                control_reads=0,
            )
            self._mfc_raw_read = summary
        replies, controls = [], []

        def stopped():
            if self._stop_requests != stops:
                return "a stop arrived"
            if self.lease.holder != client:
                return "the control lease was lost"
            with self._operation_lock:
                if self._flow_controller is not controller:
                    return "the gas box connection changed"
                return self._raw_read_blocker()

        def control():
            read = controller.read_raw_command(unit, "RFR", timeout, attempts)
            controls.append(dict(read, after=len(replies)))
            return read["reply"] == "answered"

        reason = None
        try:
            if not control():
                reason = "the control read RFR was not answered"
            for index, command in enumerate(commands):
                if reason:
                    break
                reason = stopped()
                if reason:
                    break
                if index and index % MFC_RAW_READ_CONTROL_EVERY == 0 and not control():
                    reason = "the control read RFR was not answered"
                    break
                replies.append(controller.read_raw_command(unit, command, timeout, attempts))
            else:
                if not reason and not control():
                    reason = "the control read RFR after the last command was not answered"
        except Exception as error:
            reason = f"error: {error}"
        answered = [read for read in replies if read["reply"] != "silent"]
        with self._operation_lock:
            summary.update(
                state="stopped" if reason else "done",
                sent=len(replies),
                finished_at=self.wall_clock(),
                stop_reason=reason,
                answered=answered,
                control_reads=len(controls),
            )
        self.events.add(
            "warning" if reason else "info",
            "MFC raw read",
            client=client,
            unit_id=unit,
            requested=len(commands),
            sent=len(replies),
            stop_reason=reason,
            timeout_s=timeout,
            attempts=attempts,
            replies=[
                {key: read[key] for key in ("command", "reply", "raw", "error")} for read in replies
            ],
            control_reads=[
                {key: read[key] for key in ("after", "reply", "raw")} for read in controls
            ],
        )
        return self.flow_status()

    def stop_gas_flow(self, channel):
        channel = MFCFlowController._gas_channel(channel)
        ticket = self._stop_ticket()
        with self._operation_lock:
            if not self._stop_needed(ticket, f"gas{channel}"):
                return self.flow_status()
            if not self._prepare_stop():
                return self.flow_status()
            try:
                self._zero_gas(channel)
                self._drop_planned_gas([channel])
                self._persist()
            except Exception as error:
                self._fail(error)
        return self.flow_status()

    def _drop_planned_gas(self, channels):
        """A gas stop holds for the rest of the run: later steps and the end plan skip it.

        Idle gas still applies at the end of the run.
        """
        if not (self._sequence_running or self._sequence_phase == "cooling"):
            return
        for step in self._steps:
            for channel in channels:
                step.get("gas", {}).pop(channel, None)
        if self._end_gas is not None:
            self._end_gas.update({channel: 0.0 for channel in channels})

    def _assert_flow_channel_kind(self, kind, unit_id):
        unit_id = MFCFlowController._unit_id(unit_id)
        other = "water" if kind == "gas" else "gas"
        if (other, unit_id) in self._flow_channels:
            raise ValueError(f"MFC unit {unit_id} is already assigned as {other}")
        return unit_id

    @_controlled
    def set_water_flow(self, unit_id, flow_percent):
        unit = self._assert_flow_channel_kind("water", unit_id)
        percent = self._number(flow_percent, "Flow percentage", minimum=0, maximum=100)
        controller = self._ensure_flow_controller()

        # The source driver checks WATER/H2O identity before the first write.
        def apply():
            target = controller.set_water_flow(unit, percent)
            self._flow_channels[("water", unit)] = dict(
                unit_id=unit,
                target_percent=target,
                actual_percent=None,
                available=False,
                error=None,
                setpoint_verified=False,
            )

        self._transition(apply)
        return self.flow_status()

    def stop_water_flow(self, unit_id):
        unit = self._assert_flow_channel_kind("water", unit_id)
        self._stop_ticket()
        with self._operation_lock:
            if self._transports_closed:
                return self.flow_status()
            if not self._prepare_stop():
                return self.flow_status()
            try:
                self._ensure_flow_controller().send_setpoint(
                    unit, "0", protocol.FLOW_STOP_SETPOINT_ATTEMPTS
                )
                self._persist()
            except Exception as error:
                self._fail(error)
        return self.flow_status()

    def _flow_off(self):
        if self._flow_controller is None and self.flow_port is None:
            return
        errors = []
        for channel in range(3):
            try:
                self._zero_gas(channel)
            except Exception as error:
                errors.append(error)
        if self._flow_controller is not None:
            for kind, unit in list(self._flow_channels):
                if kind != "water":
                    continue
                try:
                    self._flow_controller.send_setpoint(
                        unit, "0", protocol.FLOW_STOP_SETPOINT_ATTEMPTS
                    )
                except Exception as error:
                    errors.append(error)
        if errors:
            raise RuntimeError("; ".join(str(error) for error in errors))

    def stop_all_flow(self):
        ticket = self._stop_ticket()
        with self._operation_lock:
            if not self._stop_needed(ticket, "gas0", "gas1", "gas2", "water"):
                return self.flow_status()
            if not self._prepare_stop():
                return self.flow_status()
            try:
                self._flow_off()
                self._drop_planned_gas(range(3))
                self._persist()
            except Exception as error:
                self._fail(error)
        return self.flow_status()

    def _gas_channel_view(self, unit):
        """One gas channel with its full scale and the flows in sccm (percent x scale / 100)."""
        value = copy.deepcopy(self._flow_channels[("gas", unit)])
        scale, source = self._full_scale(unit)

        def sccm(percent):
            if scale is None or not isinstance(percent, (int, float)) or isinstance(percent, bool):
                return None
            return round(percent * scale / 100, 3)

        value.update(
            full_scale_sccm=scale,
            full_scale_source=source,
            actual_sccm=sccm(value.get("actual_percent")),
            target_sccm=sccm(value.get("target_percent")),
            min_setpoint_percent=protocol.MIN_SETPOINT_PERCENT,
        )
        return value

    def flow_status(self):
        with self._operation_lock:
            return copy.deepcopy(
                dict(
                    connected=self.flow_connected,
                    port=self.flow_port,
                    error=str(self._flow_error or self._error)
                    if self._flow_error or self._error
                    else None,
                    locked=self._locked,
                    fault=self._fault,
                    gas_channels=[self._gas_channel_view(unit) for unit in GAS_UNIT_IDS],
                    water_channels=[
                        value for (kind, _), value in self._flow_channels.items() if kind == "water"
                    ],
                    gas_valves=list(self._gas_valves.values()),
                    gas_box=self._gas_box,
                    # Per link ("mfc", "relay"): exchanges, tries sent, tries without a reply.
                    link_counts=getattr(self._flow_controller, "link_counts", None),
                    mfc_raw_read=self._mfc_raw_read,
                )
            )

    def _validate_steps(self, steps):
        if not isinstance(steps, list) or not steps:
            raise ValueError("Sequence must contain at least one step")
        result = []
        for index, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                raise ValueError(f"Step {index} must be an object")
            item = dict(
                temperature_c=self._number(
                    step.get("temperature_c"),
                    f"step {index} temperature",
                    minimum=0,
                    maximum=self.config.max_c,
                ),
                ramp_rate_c_per_min=self._number(
                    step.get("ramp_rate_c_per_min"),
                    f"step {index} ramp rate",
                    exclusive_minimum=0,
                    maximum=self.config.max_ramp,
                ),
                hold_minutes=self._number(
                    step.get("hold_minutes", 0),
                    f"step {index} hold time",
                    minimum=0,
                    maximum=MAX_HOLD_MIN,
                ),
            )
            if "gas" in step:
                item["gas"] = self._gas_plan(step["gas"])
            result.append(item)
        return result

    def _validate_recipe(self, steps, end_gas, end_gas_until_c):
        steps = self._validate_steps(steps)
        for before, step in zip(steps, steps[1:]):
            check_program_minutes(
                abs(step["temperature_c"] - before["temperature_c"]) / step["ramp_rate_c_per_min"]
            )
        if any("gas" in step for step in steps) and (end_gas is None or end_gas_until_c is None):
            raise ValueError("A sequence with gas requires end_gas and end_gas_until_c")
        if (end_gas is None) != (end_gas_until_c is None):
            raise ValueError("Supply both end_gas and end_gas_until_c")
        if end_gas is not None:
            end_gas = self._gas_plan(end_gas, complete=True)
            end_gas_until_c = self._number(
                end_gas_until_c, "End gas temperature", minimum=0, maximum=self.config.max_c
            )
        return steps, end_gas, end_gas_until_c

    @_controlled
    def set_sequence(self, steps, *, end_gas=None, end_gas_until_c=None):
        if self._sequence_running and end_gas is None and end_gas_until_c is None:
            # An edit without an end plan must not drop the plan that stops the run's gas.
            end_gas, end_gas_until_c = self._end_gas, self._end_gas_until_c
        validated, gas, until = self._validate_recipe(steps, end_gas, end_gas_until_c)
        if self._sequence_phase == "cooling":
            raise ValueError("Stop the cooling gas plan before replacing the sequence")
        if self._sequence_running:
            self._check_step_ramp(validated[min(self._sequence_index, len(validated) - 1)])
        self._check_later_ramps(validated)
        self._steps, self._end_gas, self._end_gas_until_c = validated, gas, until
        if self._sequence_running and self._sequence_index >= len(validated):
            self._sequence_index = len(validated) - 1
        if self._sequence_running:
            self._apply_current_step()
        # Future steps and hold duration can change without a current setter.
        self._persist_or_fail()

    @_controlled
    def start_sequence(self, steps=None, *, end_gas=None, end_gas_until_c=None):
        if self._sequence_running or self._sequence_phase == "cooling":
            raise RuntimeError("A sequence is already running")
        recipe = self._validate_recipe(
            self._steps if steps is None else steps,
            self._end_gas if steps is None and end_gas is None else end_gas,
            self._end_gas_until_c if steps is None and end_gas_until_c is None else end_gas_until_c,
        )
        self._connect()
        self._check_unlocked()
        self._check_step_ramp(recipe[0][0])
        self._check_later_ramps(recipe[0])
        self._steps, self._end_gas, self._end_gas_until_c = recipe
        self._sequence_running = True
        self._sequence_index = 0
        self._sequence_phase = "ramping"
        self._hold_started_at = self._hold_started_wall = None
        self._orphan_started_at = self._orphan_started_wall = None
        self._sequence_started_at = self.wall_clock()
        self._applied_signature = None
        self._apply_current_step()

    @_controlled
    def apply_setpoint(self, temperature_c, ramp_rate_c_per_min):
        target = self._number(temperature_c, "Temperature", minimum=0, maximum=self.config.max_c)
        ramp = self._number(
            ramp_rate_c_per_min, "Ramp rate", exclusive_minimum=0, maximum=self.config.max_ramp
        )
        self._connect()
        self._check_unlocked()
        self._furnace.check_ramp_time(target, ramp)
        self._sequence_running = False
        self._sequence_phase = "manual"
        self._hold_started_at = self._hold_started_wall = None
        self._warning = None
        self._orphan_started_at = self._orphan_started_wall = None
        self._active_target, self._active_ramp = target, ramp

        def apply():
            self._furnace.set_ramp_rate(ramp)
            self._furnace.set_temperature(target)
            self._output_stopped = False

        self._transition(apply)
        self._snapshot = self._read_snapshot(track=False)

    def _check_step_ramp(self, step):
        # Refuse before any write: a refused ramp must not lock the furnace.
        self._furnace.check_ramp_time(step["temperature_c"], step["ramp_rate_c_per_min"])

    def _check_later_ramps(self, steps):
        """Check later steps with the ramp that the controller will use after rounding.

        Otherwise an accepted step can fail its check at the step change and lock the run.
        """
        if not self.connected:
            return
        _, _, scale = self._furnace.get_temperature_format()
        for before, step in zip(steps, steps[1:]):
            rate = self._furnace._raw_ramp_rate(step["ramp_rate_c_per_min"], scale) / scale
            check_program_minutes(abs(step["temperature_c"] - before["temperature_c"]) / rate)

    def _signature(self):
        step = self._steps[self._sequence_index]
        return (
            self._sequence_index,
            step["temperature_c"],
            step["ramp_rate_c_per_min"],
            step.get("gas"),
        )

    def _apply_current_step(self):
        if not self._sequence_running:
            return
        signature = self._signature()
        if signature == self._applied_signature:
            return
        step = self._steps[self._sequence_index]
        thermal_changed = (
            self._applied_signature is None or signature[:3] != self._applied_signature[:3]
        )
        if thermal_changed:
            self._check_step_ramp(step)
        self._active_target = step["temperature_c"]
        self._active_ramp = step["ramp_rate_c_per_min"]
        if thermal_changed:
            self._sequence_phase = "ramping"
            self._hold_started_at = self._hold_started_wall = None
            self._start_reach_timer()

        def apply():
            self._apply_gas(step.get("gas"))
            if thermal_changed:
                self._furnace.set_ramp_rate(self._active_ramp)
                self._furnace.set_temperature(self._active_target)
            self._output_stopped = False
            self._applied_signature = copy.deepcopy(signature)

        self._transition(apply)
        self._snapshot = self._read_snapshot(track=False)

    def _advance_sequence(self, snapshot):
        if not self._sequence_running:
            return
        self._apply_current_step()
        step = self._steps[self._sequence_index]
        if self._sequence_phase == "holding":
            if self.clock() - self._hold_started_at < step["hold_minutes"] * 60:
                return
            if self._sequence_index + 1 < len(self._steps):
                self._sequence_index += 1
                self._apply_current_step()
            else:
                self._sequence_running = False
                self._sequence_phase = "cooling" if self._end_gas is not None else "complete"
                self._hold_started_at = self._hold_started_wall = None

                def finish():
                    self._furnace.set_stop()
                    self._mark_stopped()
                    self._apply_gas(self._end_gas)

                self._cooling_started_wall = self.wall_clock()
                self._transition(finish)
                self._notifications.append("complete")
        elif (
            abs(snapshot["pv"] - step["temperature_c"]) <= self.target_tolerance_c
            and snapshot["run_state_code"] == 2
        ):
            self._hold_started_at, self._hold_started_wall = self.clock(), self.wall_clock()
            self._sequence_phase = "holding"
            self._persist_or_fail()

    def _start_reach_timer(self):
        pv = self._snapshot["pv"]
        ramp_s = 0 if pv is None else abs(self._active_target - pv) / self._active_ramp * 60
        self._step_started_at = self.clock()
        self._step_reach_s = max(STEP_REACH_FACTOR * ramp_s, STEP_REACH_MIN_S)
        self._warning = None

    def _check_reach(self):
        """Warn when a step or the end-gas plan takes too long. Never stop the run."""
        if self._sequence_running and self._sequence_phase == "ramping":
            if self._step_started_at is None:
                # A recovered run restarts the timer from the current PV.
                self._start_reach_timer()
            if self._warning is None and (
                self.clock() - self._step_started_at >= self._step_reach_s
            ):
                step = self._sequence_index + 1
                minutes = round(self._step_reach_s / 60)
                self._warn(
                    "step_slow",
                    f"Step {step} has not reached {self._active_target:g} °C after {minutes} min",
                    step_index=self._sequence_index,
                    target_c=self._active_target,
                    minutes=minutes,
                )
            return
        self._step_started_at = self._step_reach_s = None
        if self._sequence_phase == "cooling":
            if self._warning is None and (
                self.wall_clock() - self._cooling_started_wall >= COOLING_WARN_S
            ):
                hours = round(COOLING_WARN_S / 3600)
                self._warn(
                    "end_gas_slow",
                    f"End gas: PV is still above {self._end_gas_until_c:g} °C after {hours} h",
                    end_gas_until_c=self._end_gas_until_c,
                    hours=hours,
                )
            return
        self._warning = None

    def _warn(self, code, message, **fields):
        self._warning = dict(code=code, message=message, at=self.wall_clock(), **fields)
        self.events.add("warning", message, code=code, **fields)

    def _transition(self, operation):
        phase = self._sequence_phase
        try:
            # A crash between intent and completion must never replay outputs.
            self._persist(phase="applying")
            operation()
            self._sequence_phase = phase
            self._persist()
        except Exception as error:
            self._fail(error)
            raise

    def _persist_or_fail(self):
        try:
            self._persist()
        except Exception as error:
            self._fail(error)
            raise

    def _identity(self):
        return dict(
            port=self.port,
            slave_address=self.slave_address,
            flow_port=self.flow_port,
            gas_map={str(key): value for key, value in self.gas_map.items()},
        )

    def _persist(self, *, phase=None):
        elapsed = (
            0 if self._hold_started_at is None else max(0, self.clock() - self._hold_started_at)
        )
        value = dict(
            version=1,
            identity=self._identity(),
            saved_at=self.wall_clock(),
            steps=self._steps,
            index=self._sequence_index,
            phase=phase or self._sequence_phase,
            running=self._sequence_running,
            sequence_started_at=self._sequence_started_at,
            hold_started_at=self._hold_started_wall,
            elapsed_s=elapsed,
            target_c=self._active_target,
            ramp_c_per_min=self._active_ramp,
            gas_plan=self._gas_targets,
            end_gas=self._end_gas,
            end_gas_until_c=self._end_gas_until_c,
            cooling_started_at=self._cooling_started_wall,
            orphan_time=self._orphan_started_wall,
            locked=self._locked,
            fault=self._fault,
        )
        self.store.save(value)
        self._last_persist_at = self.clock()
        self._persistence_error = None

    def _recover(self):
        saved = self.store.load()
        state = self._snapshot["run_state_code"]
        if saved is not None and (
            saved.get("locked") or saved.get("phase") in ("fault", "applying")
        ):
            raise StateError("Saved state requires acknowledgement")
        if state == 1:
            # STOP resumes only a saved end-gas plan. It sends no gas command: the poll
            # applies idle gas when PV falls below the threshold or the plan times out.
            self._sequence_phase = "idle"
            if isinstance(saved, dict) and saved.get("phase") == "cooling":
                self._recover_cooling(saved)
            self._persist()
            return
        if state not in (0, 2) or not isinstance(saved, dict):
            raise StateError("Running furnace has no matching recovery state")
        required = {
            "version",
            "identity",
            "saved_at",
            "steps",
            "index",
            "phase",
            "running",
            "sequence_started_at",
            "hold_started_at",
            "elapsed_s",
            "target_c",
            "ramp_c_per_min",
            "gas_plan",
            "end_gas",
            "end_gas_until_c",
            "orphan_time",
            "locked",
            "fault",
        }
        if (
            not required <= saved.keys()
            or saved["version"] != 1
            or saved["identity"] != self._identity()
        ):
            raise StateError("Recovery state is incomplete or belongs to another configuration")
        if saved["locked"] is not False or saved["fault"] is not None:
            raise StateError("Saved fault requires acknowledgement")
        phase = saved["phase"]
        if phase not in ("ramping", "holding", "manual"):
            raise StateError("Saved state does not describe active heating")
        target = self._number(
            saved["target_c"], "Saved target", minimum=0, maximum=self.config.max_c
        )
        ramp = self._number(
            saved["ramp_c_per_min"], "Saved ramp", exclusive_minimum=0, maximum=self.config.max_ramp
        )
        if abs(self._snapshot["stored_sv"] - target) > 2:
            raise StateError("Controller target differs from saved target")
        self._furnace._check_run_limits()
        # The source program writes both targets identically. Check the active
        # bank without guessing register semantics for unsupported models.
        if self._furnace._program_bank_supported:
            _, _, scale = self._furnace.get_temperature_format()
            count = protocol.read_register(self._furnace.controller, protocol.PNO_REGISTER)
            for index in range(count):
                actual = (
                    protocol.read_register(
                        self._furnace.controller, protocol.PROGRAM_DATA_FIRST_REGISTER + 2 * index
                    )
                    / scale
                )
                if abs(actual - target) > 2:
                    raise StateError("Active program target differs from saved target")
        now = self.wall_clock()
        saved_at = self._number(saved["saved_at"], "Saved time", minimum=0)
        if saved_at > now:
            raise StateError("Recovery state has a future timestamp")
        elapsed = self._number(saved["elapsed_s"], "Saved elapsed time", minimum=0)
        hold_wall = saved["hold_started_at"]
        orphan_wall = saved["orphan_time"]
        for name, value in (
            ("Hold", hold_wall),
            ("Orphan", orphan_wall),
            ("Sequence", saved["sequence_started_at"]),
        ):
            if value is not None and self._number(value, name + " time", minimum=0) > saved_at:
                raise StateError(f"{name} time is after the state timestamp")
        if phase != "holding" and (hold_wall is not None or elapsed != 0):
            raise StateError("Only a holding phase can have a hold timer")
        if phase == "holding" and hold_wall is not None and elapsed > saved_at - hold_wall + 1:
            raise StateError("Saved hold duration exceeds its wall-clock interval")
        if phase != "manual" and orphan_wall is not None:
            raise StateError("A bounded sequence cannot have a manual orphan timer")
        if phase == "manual":
            if saved["running"] is not False or hold_wall is not None:
                raise StateError("Invalid manual recovery state")
            steps = self._validate_steps(saved["steps"]) if saved["steps"] else []
            end_gas, until = None, None
            index = saved["index"]
        else:
            if saved["running"] is not True:
                raise StateError("Invalid sequence recovery state")
            steps, end_gas, until = self._validate_recipe(
                saved["steps"], saved["end_gas"], saved["end_gas_until_c"]
            )
            index = saved["index"]
            if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(steps):
                raise StateError("Invalid saved sequence index")
            if (
                steps[index]["temperature_c"] != target
                or steps[index]["ramp_rate_c_per_min"] != ramp
            ):
                raise StateError("Saved active step differs from its target")
            if phase == "holding" and (hold_wall is None or state != 2):
                raise StateError("Saved hold does not match controller HOLD")
        # A saved plan is restored as it was accepted, even below today's minimum.
        gas = self._gas_plan(saved["gas_plan"], check_minimum=False)
        self._steps, self._end_gas, self._end_gas_until_c = steps, end_gas, until
        self._sequence_index, self._sequence_phase = index, phase
        self._sequence_running = phase != "manual"
        self._sequence_started_at = saved["sequence_started_at"]
        self._active_target, self._active_ramp = target, ramp
        self._gas_targets = gas
        for channel, percent in gas.items():
            self._flow_channels[("gas", GAS_UNIT_IDS[channel])]["target_percent"] = percent
        if phase == "holding":
            self._hold_started_wall = hold_wall
            self._hold_started_at = self.clock() - max(elapsed + now - saved_at, now - hold_wall)
        if phase == "manual":
            self._orphan_started_wall = now if orphan_wall is None else orphan_wall
            self._orphan_started_at = self.clock() - (now - self._orphan_started_wall)
        if self._sequence_running:
            self._applied_signature = copy.deepcopy(self._signature())
        if state == 0:
            self._furnace.pending_hold_target = target
        self._output_stopped = False
        self.events.add("info", "Resumed furnace state", phase=phase, target_c=target)
        self._persist()

    def _recover_cooling(self, saved):
        if (
            saved.get("version") != 1
            or saved.get("identity") != self._identity()
            or saved.get("running") is not False
        ):
            raise StateError("Saved end-gas plan is incomplete or belongs to another configuration")
        steps, end_gas, until = self._validate_recipe(
            saved.get("steps"), saved.get("end_gas"), saved.get("end_gas_until_c")
        )
        if end_gas is None:
            raise StateError("Saved cooling phase has no end-gas plan")
        gas = self._gas_plan(saved.get("gas_plan"), check_minimum=False)
        started = saved.get("cooling_started_at")
        now = self.wall_clock()
        if started is None or self._number(started, "Cooling start", minimum=0) > now:
            started = now
        self._steps, self._end_gas, self._end_gas_until_c = steps, end_gas, until
        self._sequence_started_at = saved.get("sequence_started_at")
        index = saved.get("index")
        valid = type(index) is int and 0 <= index < len(steps)
        self._sequence_index = index if valid else None
        self._cooling_started_wall = started
        self._gas_targets = gas
        for channel, percent in gas.items():
            self._flow_channels[("gas", GAS_UNIT_IDS[channel])]["target_percent"] = percent
        self._sequence_phase = "cooling"
        self.events.add("info", "Resumed end-gas plan", end_gas_until_c=until)

    def _check_unlocked(self):
        if self._locked:
            raise ServiceError(409, "Furnace recovery requires acknowledgement")

    def _fail(self, error, *, idle=False):
        self._locked = True
        self._error = error
        self._fault = dict(code="unknown_outcome", message=str(error))
        self._sequence_running = False
        self._sequence_phase = "fault"
        self._hold_started_at = self._hold_started_wall = None
        self._warning = None
        self.events.add("error", "Furnace locked; acknowledgement required", error=str(error))
        try:
            self._persist()
        except Exception as persistence_error:
            self._persistence_error = str(persistence_error)
            self.events.add("error", "Cannot persist furnace fault", error=str(persistence_error))
            try:
                self.store.invalidate_resumable()
            except Exception as invalidation_error:
                self.events.add(
                    "error", "Cannot invalidate stale recovery state", error=str(invalidation_error)
                )
        # Never remove a durable fault automatically. A failed stop retries until it succeeds.
        errors = self._stop_outputs(idle=idle)
        if errors:
            self._fault["message"] += "; stop: " + "; ".join(str(item) for item in errors)
        try:
            self._persist()
        except Exception as persistence_error:
            self._persistence_error = str(persistence_error)

    def _stop_outputs(self, *, gas=True, idle=False):
        errors = self._stop_heat()
        if gas:
            gas_stopped = False
            gas_errors = []
            # A handle that failed may be a replugged port: close it and retry once on a new open.
            retry = self._flow_controller is not None
            while True:
                try:
                    self._flow_off()
                    gas_stopped = True
                except Exception as error:
                    gas_errors.append(error)
                    self._flow_controller, dead = None, self._flow_controller
                    self._close_quietly(dead)
                    if retry:
                        retry = False
                        continue
                break
            if gas_stopped and gas_errors:
                self.events.add(
                    "warning", "Gas stopped after reopening the flow port", error=str(gas_errors[0])
                )
            else:
                errors.extend(gas_errors)
            if idle and gas_stopped and any(self.idle_gas.values()):
                try:
                    self._apply_gas(self.idle_gas)
                except Exception as error:
                    errors.append(error)
                    # A partial idle plan must not leave its earlier channels on.
                    try:
                        self._flow_off()
                    except Exception as cleanup_error:
                        errors.append(cleanup_error)
        self._stop_retry_at = self.clock() + STOP_RETRY_S if errors else None
        return errors

    def _retry_stop(self):
        """Repeat a failed stop while locked, for example until a reset USB port returns."""
        if self._stop_outputs():
            return
        self.events.add("info", "Heat and gas stopped on a stop retry")
        self._fault["message"] += "; stop retry succeeded"
        try:
            self._persist()
        except Exception as error:
            self._persistence_error = str(error)

    def _stop_heat(self):
        """Send STOP. After a failure on an existing handle, reopen the port and send it once more.

        A replugged USB port stays "open" but every write on the old handle fails.
        """
        errors = []
        retry = self._furnace is not None
        while True:
            if self._furnace is None:
                if self.port is None:
                    return errors
                try:
                    self._open_furnace()
                except Exception as error:
                    errors.append(error)
                    self._link_lost(error)
                    return errors
            try:
                self._furnace.set_stop()
            except Exception as error:
                errors.append(error)
                self._furnace, dead = None, self._furnace
                self._close_quietly(dead)
                self._link_lost(error)
                if retry:
                    retry = False
                    continue
                return errors
            self._mark_stopped()
            if errors:
                self.events.add(
                    "warning", "Heat stopped after reopening the furnace port", error=str(errors[0])
                )
            return []

    def _stop_ticket(self):
        with self._stop_ticket_lock:
            self._stop_requests += 1
            return self._stop_requests

    def _stop_needed(self, ticket, *keys):
        """Call under the operation lock. Return False when an equal stop ran after this request.

        Parallel stops (labctl sends up to 6) then run their I/O 1 time, not 1 time each.
        Key "all" (heat and gas) covers every key. A stop after close() sends nothing.
        """
        if self._transports_closed:
            return False
        if any(self._stops_begun.get(key, 0) >= ticket for key in ("all", *keys)):
            return False
        for key in keys:
            self._stops_begun[key] = self._stop_requests
        return True

    @staticmethod
    def _close_quietly(handle):
        try:
            if handle is not None:
                handle.close(stop_output=False)
        except Exception:
            pass

    def stop_furnace(self):
        return self.stop_sequence()

    def _prepare_stop(self):
        """Persist intent before stop; storage failure still stops every output.

        Return False when the fault path has already attempted the independent
        stops. A process loss during an unconfirmed stop then leaves either an
        incomplete intent or a fault, not a stale resumable RUN record.
        """
        try:
            if not self._initialized:
                saved = self.store.load()
                if saved is not None and (
                    saved.get("locked") or saved.get("phase") in ("fault", "applying")
                ):
                    self._locked = True
                    self._error = StateError("Saved state requires acknowledgement")
                    self._fault = dict(code="unknown_outcome", message=str(self._error))
                    self._sequence_phase = "fault"
            self._persist(phase="applying")
            return True
        except Exception as error:
            self._fail(error)
            return False

    def stop_sequence(self, stop_furnace=True):
        if not stop_furnace:
            raise ValueError("Stopping sequence tracking must also stop output")
        ticket = self._stop_ticket()
        with self._operation_lock:
            if self._stop_needed(ticket, "all"):
                self._stop_all()
        self._notify_pending()
        return self.status()

    def _stop_all(self):
        was_running = self._sequence_running
        self._sequence_running = False
        self._sequence_phase = "fault" if self._locked else "stopped"
        self._hold_started_at = self._hold_started_wall = None
        self._warning = None
        self._orphan_started_at = self._orphan_started_wall = None
        if self._prepare_stop():
            errors = self._stop_outputs()
            if errors:
                self._fail(RuntimeError("; ".join(str(error) for error in errors)))
            else:
                try:
                    self._persist()
                except Exception as error:
                    self._fail(error)
        if was_running:
            self._notifications.append("stopped")

    def acknowledge(self, *, client):
        with self.lease.control(client):
            with self._operation_lock:
                if not self._initialized:
                    raise ServiceError(409, "Start or connect the service before acknowledgement.")
                if not self._link_up():
                    raise ServiceError(409, "Controller link lost: wait for the reconnect")
                if self._furnace.get_run_state()[0] != 1:
                    raise ServiceError(409, "Verify controller STOP before acknowledgement")
                self._locked = False
                self._fault = self._error = None
                self._stop_retry_at = None
                self._read_failures = 0
                self._sequence_phase = "idle"
                self._sequence_running = False
                try:
                    self._persist()
                except Exception as error:
                    self._fail(error)
                    raise
                self.events.add("info", "Furnace fault acknowledged", client=client)
        return self.status()

    def on_lease_expired(self):
        with self._operation_lock:
            if (
                self._sequence_phase == "manual"
                and not self._output_stopped
                and self._orphan_started_at is None
            ):
                self._orphan_started_at, self._orphan_started_wall = self.clock(), self.wall_clock()
                try:
                    self._persist()
                except Exception as error:
                    # Keep lease acquisition available for explicit fault acknowledgement.
                    self._fail(error)
                self.events.add("warning", "Open-ended furnace setpoint lost its client")

    def poll_once(self):
        try:
            self.lease.poll()
        except Exception as error:
            with self._operation_lock:
                self._fail(error)
            return self.status()
        lease = self.lease.snapshot()
        with self._operation_lock:
            if (
                not self._closed
                and self._locked
                and self._stop_retry_at is not None
                and self.clock() >= self._stop_retry_at
            ):
                self._retry_stop()
            if not self._closed:
                self._supervise_link()
            if self._closed or not self.connected:
                return self._status_locked(lease)
            if self._locked:
                # Keep PV, SV and run state current while locked. Read only; a port
                # error marks the link lost, and the next poll reopens the port.
                try:
                    self._snapshot = self._read_snapshot(track=False)
                    self._link_read_ok()
                except Exception as error:
                    self._link_read_failed(error)
                return self._status_locked(lease)
            try:
                if self._sequence_phase == "manual" and not self._output_stopped:
                    if lease["holder"] is None and self._orphan_started_at is None:
                        self._orphan_started_at, self._orphan_started_wall = (
                            self.clock(),
                            self.wall_clock(),
                        )
                        self._persist()
                    elif lease["holder"] is not None and self._orphan_started_at is not None:
                        self._orphan_started_at = self._orphan_started_wall = None
                        self._persist()
                    if (
                        self._orphan_started_at is not None
                        and self.clock() - self._orphan_started_at >= self.orphan_grace_min * 60
                    ):
                        self._sequence_phase = "stopped"

                        def grace_stop():
                            errors = self._stop_outputs(idle=True)
                            if errors:
                                raise RuntimeError("; ".join(str(error) for error in errors))

                        self._transition(grace_stop)
                try:
                    snapshot = self._read_snapshot(track=True)
                except Exception as error:
                    # A failed write in the read has already faulted. A read can fail once
                    # on line noise: fault only after several polls in a row fail.
                    self._link_read_failed(error)
                    self._read_failures += 1
                    if self._locked or self._read_failures >= POLL_READ_FAILURES:
                        raise
                    self.events.add("warning", "Furnace poll read failed", error=str(error))
                    return self._status_locked(lease)
                self._read_failures = 0
                self._link_read_ok()
                self._snapshot = snapshot
                if self._sequence_running and self._snapshot["run_state_code"] == 1:
                    raise RuntimeError("Controller stopped before the planned sequence end")
                self._advance_sequence(self._snapshot)
                if self._sequence_phase == "cooling" and (
                    self._snapshot["pv"] < self._end_gas_until_c
                    or self.wall_clock() - self._cooling_started_wall >= COOLING_MAX_S
                ):
                    if self._snapshot["pv"] >= self._end_gas_until_c:
                        self.events.add("warning", "End-gas plan timed out above its threshold")
                    self._sequence_phase = "complete"
                    self._transition(lambda: self._apply_gas(self.idle_gas))
                self._check_reach()
                if self._sequence_phase == "holding" and self.clock() - self._last_persist_at >= 60:
                    self._persist()
            except Exception as error:
                if not self._locked:
                    self._fail(error)
        self._notify_pending()
        return self.status()

    def _loop(self):
        while not self._stop_event.wait(self.poll_interval):
            self.poll_once()

    def close(self):
        """SIGTERM policy: stop heat and gas independently, then close transports."""
        self._stop_event.set()
        lease = self.lease.snapshot()
        # Publish the terminal gate before stop releases its lock or callbacks.
        with self._operation_lock:
            if self._closed:
                return self._status_locked(lease)
            self._closed = True
        self.stop_sequence()
        with self._operation_lock:
            for device in (self._furnace, self._flow_controller):
                if device is not None:
                    try:
                        device.close(stop_output=False)
                    except Exception as error:
                        self._error = error
            # A stop that a server thread serves after this point must not reopen the ports.
            self._transports_closed = True
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=max(2, self.poll_interval + 1))
        return self.status()

    def _read_snapshot(self, *, track=True):
        values = self._furnace.get_current_values()
        pv = self._number(values["PV"], "Controller PV")
        state, name = self._furnace.get_run_state()
        # Enter HOLD only from RUN: after a front-panel STOP, writing HOLD would restart heat.
        if track and state == 0 and self._furnace.pending_hold_target is not None:
            if self._furnace.get_program_step() == 2:
                self._transition(
                    lambda: self._furnace.update_temperature_change(
                        current_pv=pv, tolerance_c=self.target_tolerance_c
                    )
                )
                state, name = self._furnace.get_run_state()
            else:
                # Shows a step-1 timer that the ready function holds at zero.
                self._furnace.read_step_elapsed()
        output_mode, output_name = self._furnace.get_output_mode()
        try:
            auxiliary = self._furnace.get_auxiliary_output_status()
        except Exception as error:
            auxiliary = {"error": str(error)}
        self._output_stopped = state == 1
        stored_sv = self._number(values["SV"], "Controller SV")
        return dict(
            sample_time=self.wall_clock(),
            pv=pv,
            sv=None if state == 1 else stored_sv,
            stored_sv=stored_sv,
            ramp=self._number(values["Ramp"], "Controller ramp"),
            run_state_code=state,
            run_state=name,
            output_mode_code=output_mode,
            output_mode=output_name,
            auxiliary_output=auxiliary,
        )

    def _mark_stopped(self):
        self._output_stopped = True
        self._snapshot.update(sv=None, run_state_code=1, run_state="STOP/COOLING")

    def _notify_pending(self):
        with self._operation_lock:
            notifications, self._notifications = self._notifications, []
        if self.on_sequence_end is not None:
            for reason in notifications:
                try:
                    self.on_sequence_end(reason)
                except Exception as error:
                    self.events.add("error", "Sequence callback failed", error=str(error))

    def status(self, *, wait=None):
        """Return the state. With wait (s), return the last state if an operation holds the lock.

        Reads then do not queue behind a stop or a gas write that holds the lock for seconds.
        """
        lease = self.lease.snapshot()
        if not self._operation_lock.acquire(timeout=-1 if wait is None else wait):
            if self._last_status is not None:
                return copy.deepcopy(dict(self._last_status, lease=lease))
            self._operation_lock.acquire()
        try:
            return self._status_locked(lease)
        finally:
            self._operation_lock.release()

    def _status_locked(self, lease):
        remaining = None
        if self._sequence_phase == "holding" and self._hold_started_at is not None:
            remaining = max(
                0,
                self._steps[self._sequence_index]["hold_minutes"] * 60
                - (self.clock() - self._hold_started_at),
            )
        value = copy.deepcopy(
            dict(
                instance=self.events.instance,
                connected=self._link_up(),
                controller_link=dict(self._link),
                locked=self._locked,
                fault=self._fault,
                error=str(self._error) if self._error else None,
                persistence_error=self._persistence_error,
                lease=lease,
                orphan_time=self._orphan_started_wall,
                instrument_model=getattr(self._furnace, "instrument_model", None),
                internal_program_steps=getattr(self._furnace, "program_steps_before_disable", None),
                program_mode_disabled=getattr(self._furnace, "program_mode_disabled", False),
                program_steps_before_disable=getattr(
                    self._furnace, "program_steps_before_disable", None
                ),
                program_setpoint_count=len(
                    getattr(self._furnace, "program_setpoint_registers", ())
                ),
                controller_program_step=getattr(self._furnace, "controller_program_step", None),
                controller_step_elapsed_min=getattr(self._furnace, "step_elapsed_min", None),
                controller_program_settings=getattr(self._furnace, "program_settings", None),
                waiting_for_program_step_2=getattr(self._furnace, "pending_hold_target", None)
                is not None,
                control_mode=self._control_mode(),
                flow=self.flow_status(),
                **self._snapshot,
                sequence=dict(
                    running=self._sequence_running,
                    steps=self._steps,
                    current_index=self._sequence_index,
                    phase=self._sequence_phase,
                    hold_remaining_seconds=remaining,
                    started_at=self._sequence_started_at,
                    end_gas=self._end_gas,
                    end_gas_until_c=self._end_gas_until_c,
                    warning=self._warning,
                ),
            )
        )
        self._last_status = value
        return copy.deepcopy(value)

    def _control_mode(self):
        if not self._link_up():
            return "DISCONNECTED"
        return {0: "RUN", 1: "STOPPED", 2: "HOLD"}.get(self._snapshot["run_state_code"], "UNKNOWN")

    def frame_metadata(self):
        """Return the source recording metadata keys and commanded percentages."""
        status = self.status()
        sequence = status["sequence"]
        targets = {f"gas_{channel + 1}_target_percent": None for channel in range(3)}
        for channel in status["flow"]["gas_channels"]:
            targets[f"gas_{channel['channel_index'] + 1}_target_percent"] = channel.get(
                "target_percent"
            )
        return dict(
            temperature_sample_time=status["sample_time"],
            temperature_c=status["pv"],
            target_c=status["sv"],
            ramp_rate_c_per_min=status["ramp"],
            furnace_state=status["run_state"],
            sequence_running=sequence["running"],
            sequence_step=None
            if sequence["current_index"] is None
            else sequence["current_index"] + 1,
            sequence_phase=sequence["phase"],
            **targets,
        )

    @staticmethod
    def _number(value, name, minimum=None, exclusive_minimum=None, maximum=None):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"{name} must be a number") from error
        if isinstance(value, bool) or not math.isfinite(number):
            raise ValueError(f"{name} must be finite")
        if minimum is not None and number < minimum:
            raise ValueError(f"{name} must be at least {minimum}")
        if exclusive_minimum is not None and number <= exclusive_minimum:
            raise ValueError(f"{name} must be greater than {exclusive_minimum}")
        if maximum is not None and number > maximum:
            raise ValueError(f"{name} must be at most {maximum}")
        return number
