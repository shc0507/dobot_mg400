"""Furnace contract, stop routes and the operator fault acknowledgement.

Import opens no device or file.

The adapter uses only public lifecycle and Lease methods. Manual requests and
contract acquisition share the same lease lock. Contract acquisition/renewal
marks automation ownership, including when a client reuses a manual client ID.
Stop does not acquire a lease. Camera and recording routes are not installed.
"""

import copy
import math
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import minimalmodbus
from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from labkit.describe import command, describe, parameter
from labkit.errors import ServiceError
from labkit.flask import contract_blueprint
from labkit.lease import validate_client

from .config import FurnaceConfig
from .controller import Furnace, MFCFlowController
from .service import MFC_RAW_READ_MAX_COMMANDS, FurnaceService
from .sim import FurnaceSerial, MFCSerial
from .state import StateStore

STOP_RETRY_S = 0.25
# A stop accepts a measured MFC flow within +/- this percent as zero: closed MFCs read a
# small signed zero offset (bench box: -1.10, 0.39 and 0.48 % with the cylinders closed).
GAS_STOP_ZERO_BAND_PERCENT = 2.0
# A state read waits at most this long for the operation lock, then returns the last state.
STATE_WAIT_S = 0.5
# The problem that a locked service adds to a stop check. The stop message names it as the reason.
SERVICE_LOCKED = "service locked"
# Read-only commands that any client may send without the control lease.
ANY_CLIENT_COMMANDS = frozenset({"read_mfc_identity"})


class FurnaceWebService:
    """Add contract metadata without bypassing the lifecycle's output guards."""

    # api/stop {"gas_channel": N} stops 1 gas channel and leaves the furnace running.
    stop_params = ("gas_channel",)

    def __init__(self, lifecycle, *, demo=False, temporary=None, wall_clock=time.time):
        self.lifecycle = lifecycle
        self.demo = bool(demo)
        self.events = lifecycle.events
        self.lease = lifecycle.lease
        self._temporary = temporary
        self._wall_clock = wall_clock
        self._metadata_lock = threading.Lock()
        self._serial = self._seq = 0
        self._last_command = None
        self._startup_error = None
        self._background = True
        self._started = False
        self._start_attempted = False
        self._read_lock = threading.Lock()
        self._read_thread = None

    def start(self, *, background=True):
        self._background = background
        # Bad port settings are configuration errors, detected before serving.
        if not self.lifecycle.port:
            raise ValueError("Set MG400_FURNACE_SERIAL before starting the service")
        self._start_attempted = True
        try:
            self.lifecycle.start(background=background)
            self._started = True
            self._startup_error = None
        except (OSError, RuntimeError) as error:
            # The page can report a known disconnected link and accept an
            # explicit Connect request. There is no automatic connection retry.
            self._startup_error = str(error)
            self.events.add("error", "Furnace connection failed", error=str(error))

    def close(self):
        try:
            if self._start_attempted or self.lifecycle.connected or self.lifecycle.flow_connected:
                return self.lifecycle.close()
        finally:
            if self._temporary is not None:
                self._temporary.cleanup()
                self._temporary = None

    def on_lease_expired(self):
        return self.lifecycle.on_lease_expired()

    def describe(self):
        def number(**kw):
            return parameter("number", **kw)

        steps = parameter("array", minItems=1, items=parameter("object"))
        schema = {
            "connect": {},
            "connect_flow": {},
            "apply_setpoint": {
                "temperature_c": number(minimum=0, maximum=self.lifecycle.config.max_c),
                "ramp_rate_c_per_min": number(
                    exclusiveMinimum=0, maximum=self.lifecycle.config.max_ramp
                ),
            },
            "set_sequence": {
                "steps": steps,
                "end_gas": parameter("object"),
                "end_gas_until_c": number(minimum=0),
            },
            "start_sequence": {
                "steps": steps,
                "end_gas": parameter("object"),
                "end_gas_until_c": number(minimum=0),
            },
            "set_gas_flow": {
                "channel_index": parameter("integer", minimum=0, maximum=2),
                "flow_percent": number(minimum=0, maximum=100),
            },
            "set_gas_valve": {
                "channel_index": parameter("integer", minimum=0, maximum=2),
                "open": parameter("boolean"),
            },
            "inspect_gas_flow": {"channel_index": parameter("integer", minimum=0, maximum=2)},
            "probe_gas_box": {},
            "read_mfc_identity": {"channel_index": parameter("integer", minimum=0, maximum=2)},
            "read_mfc_raw": {
                "channel_index": parameter("integer", minimum=0, maximum=2),
                "commands": parameter(
                    "array",
                    minItems=1,
                    maxItems=MFC_RAW_READ_MAX_COMMANDS,
                    items=parameter("string", pattern="^R[A-Z]{2}$"),
                ),
                "timeout": number(minimum=0.3, maximum=2),
                "attempts": parameter("integer", minimum=1, maximum=2),
            },
            "acknowledge": {},
        }
        required = {
            "apply_setpoint": ["temperature_c", "ramp_rate_c_per_min"],
            "set_sequence": ["steps"],
            "set_gas_flow": ["channel_index", "flow_percent"],
            "set_gas_valve": ["channel_index", "open"],
            "inspect_gas_flow": ["channel_index"],
            "read_mfc_raw": ["channel_index", "commands"],
        }
        return describe(
            service="furnace",
            version="1",
            demo=self.demo,
            zones=["furnace-tube"],
            lease_seconds=self.lifecycle.lease.seconds,
            on_lease_expiry=(
                "Continue bounded sequences and cooling gas. "
                "Start orphan grace for an open-ended setpoint."
            ),
            commands={
                name: command(
                    parameter(
                        "object",
                        properties=properties,
                        required=required.get(name, []),
                        additionalProperties=False,
                    ),
                    any_client=name in ANY_CLIENT_COMMANDS,
                    recovery=name == "acknowledge",
                )
                for name, properties in schema.items()
            },
        )

    def status(self):
        # A state read must not wait seconds behind a stop: return the last state then.
        value = self.lifecycle.status(wait=STATE_WAIT_S)
        value["demo"] = self.demo
        if self._startup_error and not value["connected"]:
            value["error"] = self._startup_error
        return value

    def snapshot(self):
        status = self.status()
        with self._metadata_lock:
            self._seq += 1
            metadata = dict(seq=self._seq, last_command=copy.deepcopy(self._last_command))
        return dict(
            service="furnace",
            ts_unix=self._wall_clock(),
            busy=status["sequence"]["running"] or status["sequence"]["phase"] == "cooling",
            pv_c=status["pv"],
            target_c=status["sv"],
            ramp_c_per_min=status["ramp"],
            flow_pct=[item["actual_percent"] for item in status["flow"]["gas_channels"]],
            **status,
            **metadata,
        )

    def _begin(self):
        with self._metadata_lock:
            self._serial += 1
            return self._serial

    def _finish(self, serial, action, client, result, message="", params=None):
        value = dict(
            id=str(serial),
            action=action,
            client=client,
            result=result,
            message=message,
            finished_at=self._wall_clock(),
        )
        with self._metadata_lock:
            if serial == self._serial:
                self._last_command = value
        self.events.add(
            "info" if result in ("ok", "stopped") else "warning",
            "Furnace command finished",
            command_id=value["id"],
            action=action,
            params=params or {},
            client=client,
            result=result,
            message_detail=message,
        )

    def _execute(self, action, args, client):
        if not isinstance(args, dict):
            raise ValueError("Command parameters must be an object")
        properties = self.describe()["commands"].get(action, {}).get("params", {}).get("properties")
        if properties is None or set(args) - set(properties):
            raise ValueError("Unknown command or parameters")
        required = self.describe()["commands"][action]["params"]["required"]
        if any(name not in args for name in required):
            raise ValueError("Missing command parameters")
        serial = self._begin()
        try:
            if action == "connect":
                self._start_attempted = True
                self.lifecycle.connect(client=client)
                self.lifecycle.start(background=self._background)
                self._started = True
                self._startup_error = None
            elif action == "connect_flow":
                self.lifecycle.connect_flow_controller(client=client)
            elif action == "apply_setpoint":
                self.lifecycle.apply_setpoint(
                    args["temperature_c"], args["ramp_rate_c_per_min"], client=client
                )
            elif action in ("set_sequence", "start_sequence"):
                getattr(self.lifecycle, action)(
                    args.get("steps"),
                    end_gas=args.get("end_gas"),
                    end_gas_until_c=args.get("end_gas_until_c"),
                    client=client,
                )
            elif action == "set_gas_flow":
                self.lifecycle.set_gas_flow(
                    args["channel_index"], args["flow_percent"], client=client
                )
            elif action == "acknowledge":
                self.lifecycle.acknowledge(client=client)
            elif action == "set_gas_valve":
                self.lifecycle.set_gas_valve(args["channel_index"], args["open"], client=client)
            elif action == "probe_gas_box":
                self.lifecycle.probe_gas_box(client=client)
            elif action == "read_mfc_identity":
                self._start_identity_read(serial, args, client)
                return str(serial)
            elif action == "read_mfc_raw":
                self._start_raw_read(serial, args, client)
                return str(serial)
            else:
                self.lifecycle.inspect_gas_flow(args["channel_index"], client=client)
        except (ValueError, ServiceError) as error:
            self._finish(serial, action, client, "rejected", str(error), args)
            raise
        except Exception as error:
            self._finish(serial, action, client, "failed", str(error), args)
            raise ServiceError(503, str(error)) from error
        state = self.lifecycle.status()
        if state["locked"]:
            self._finish(serial, action, client, "failed", state["fault"]["message"], args)
            raise ServiceError(409, state["fault"]["message"])
        self._finish(serial, action, client, "ok", "", args)
        return str(serial)

    def command(self, action, args, client):
        # A read-only command needs no lease; a pending lease expiry still blocks it.
        holder = action not in ANY_CLIENT_COMMANDS
        with self.lifecycle.lease.control(client, require_holder=holder):
            return self._execute(action, args, client)

    def _start_background_read(self, serial, action, args, client, check, read, message):
        """Check now, then read in the background: the route holds the lease lock meanwhile.

        Identity reads last up to 6 s and raw read batches several minutes; holding the
        lease lock that long would delay the holder's renewals past the lease time.
        Only 1 MFC read runs at a time.
        """
        with self._read_lock:
            if self._read_thread is not None and self._read_thread.is_alive():
                raise ServiceError(409, "An MFC read is running. Wait for its result.")
            check()

            def run():
                try:
                    flow = read()
                except Exception as error:
                    self._finish(serial, action, client, "failed", str(error), args)
                    return
                text = message(flow)
                result, text = text if isinstance(text, tuple) else ("ok", text)
                self._finish(serial, action, client, result, text, args)

            if self._background:
                self._read_thread = threading.Thread(
                    target=run, name="furnace-mfc-read", daemon=True
                )
                self._read_thread.start()
                return
        run()

    def _start_identity_read(self, serial, args, client):
        channel = args.get("channel_index")
        self._start_background_read(
            serial,
            "read_mfc_identity",
            args,
            client,
            lambda: self.lifecycle.check_mfc_identity_read(channel),
            lambda: self.lifecycle.read_mfc_identity(channel, client=client),
            lambda flow: self._identity_message(flow, channel),
        )

    def _start_raw_read(self, serial, args, client):
        params = dict(
            channel=args["channel_index"],
            commands=args["commands"],
            timeout=args.get("timeout", 0.6),
            attempts=args.get("attempts", 1),
            client=client,
        )
        self._start_background_read(
            serial,
            "read_mfc_raw",
            args,
            client,
            lambda: self.lifecycle.check_mfc_raw_read(**params),
            lambda: self.lifecycle.read_mfc_raw(**params),
            self._raw_message,
        )

    @staticmethod
    def _raw_message(flow):
        summary = flow.get("mfc_raw_read") or {}
        answered = ", ".join(f"{read['command']} {read['raw']}" for read in summary["answered"])
        text = (
            f"MFC {summary['unit_id']:02d} raw read: {summary['sent']} of "
            f"{summary['requested']} sent, answered: {answered or 'none'}"
        )
        if summary.get("stop_reason"):
            return "failed", f"{text}; stopped: {summary['stop_reason']}"
        return "ok", text

    @staticmethod
    def _identity_message(flow, channel=None):
        parts = []
        for item in flow["gas_channels"]:
            identity = item.get("identity")
            if not identity or channel not in (None, item["channel_index"]):
                continue
            scale = identity.get("full_scale_sccm")
            replies = ", ".join(
                f"{name} {read['reply']}" for name, read in identity["reads"].items()
            )
            parts.append(
                f"MFC {item['unit_id']:02d} full scale "
                + (f"{scale:g} sccm" if scale is not None else "unknown")
                + f" ({replies})"
            )
        return "; ".join(parts)

    @staticmethod
    def _gas_stop_evidence(flow, channels):
        """Check a gas stop by what the gas box can verify.

        Confirmation needs the relay echo of the closed coil (``verified``) and an accepted
        zero write (``target_percent`` 0). When the MFC answers RFR after the stop
        (``readback`` "measured"), the measured flow must be inside the zero band
        (``GAS_STOP_ZERO_BAND_PERCENT``, for the MFC zero offset). A flow that the MFC does
        not report stays unverified and does not fail the stop. Return the problems, the
        channels with unverified flow, and (channel, percent) for each measured flow.
        """
        problems, unread, readings = [], [], []
        if flow.get("connected") is not True:
            problems.append("gas box not connected")
        locked = flow.get("locked") is not False or flow.get("fault") is not None
        if locked:
            problems.append(SERVICE_LOCKED)
        fault = str((flow.get("fault") or {}).get("message") or "")
        # While locked, the error is the fault's own cause, which the lock reason names.
        if flow.get("error") is not None and not (locked and fault.startswith(str(flow["error"]))):
            problems.append(str(flow["error"]))
        gas_rows, valve_rows = flow.get("gas_channels", ()), flow.get("gas_valves", ())
        for channel in channels:
            name = f"gas {channel + 1}"
            gas = [row for row in gas_rows if row.get("channel_index") == channel]
            valve = [row for row in valve_rows if row.get("channel_index") == channel]
            if len(gas) != 1 or len(valve) != 1:
                problems.append(f"{name} state missing")
                continue
            gas, valve = gas[0], valve[0]
            if valve.get("open") is not False:
                problems.append(f"{name} valve not closed")
            elif valve.get("verified") is not True:
                problems.append(f"{name} relay did not echo the close")
            if gas.get("error") is not None:
                problems.append(f"{name}: {gas['error']}")
            if gas.get("target_percent") != 0:
                problems.append(f"{name} zero setpoint not accepted")
            actual = gas.get("actual_percent")
            measured = (
                gas.get("available") is True
                and gas.get("readback") == "measured"
                and isinstance(actual, (int, float))
                and not isinstance(actual, bool)
            )
            if not measured:
                unread.append(channel)
            elif abs(actual) > GAS_STOP_ZERO_BAND_PERCENT:
                problems.append(f"{name} measured flow {actual:.2f} %")
            else:
                readings.append((channel, actual))
        return problems, unread, readings

    @staticmethod
    def _flow_message(unread, readings):
        parts = [
            f"MFC flow measured on gas {channel + 1}: {actual:.2f} %"
            for channel, actual in readings
        ]
        if unread:
            names = ", ".join(str(channel + 1) for channel in unread)
            parts.append(f"MFC flow not readable on gas {names} (unverified)")
        return "; ".join(parts)

    @staticmethod
    def _unconfirmed(subject, problems, fault):
        """Return the message of an unconfirmed stop. A lock is the first reason."""
        problems = list(dict.fromkeys(problems))
        if SERVICE_LOCKED not in problems:
            return f"{subject} is unconfirmed: " + "; ".join(problems)
        message = f"{subject} is unconfirmed because the service is locked after a fault"
        cause = (fault or {}).get("message")
        if cause:
            message += f" ({cause})"
        message += ". Make sure the controller shows STOP, then acknowledge the fault"
        others = [problem for problem in problems if problem != SERVICE_LOCKED]
        if others:
            message += ". Also: " + "; ".join(others)
        return message

    @classmethod
    def _stop_confirmed(cls, status):
        """Return (confirmed, message) for a full stop."""
        problems, unread, readings = cls._gas_stop_evidence(status["flow"], range(3))
        if status["run_state_code"] != 1:
            problems.insert(0, "controller not in STOP")
        if (status.get("controller_link") or {}).get("state") == "lost":
            problems.insert(0, "controller link lost")
        if status["locked"]:
            problems.insert(0, SERVICE_LOCKED)
        if problems:
            return False, cls._unconfirmed("Output stop", problems, status.get("fault"))
        return True, cls._flow_message(unread, readings)

    def _gas_stop(self, client, channel):
        serial = self._begin()
        try:
            flow = self.lifecycle.stop_gas_flow(channel)
        except ValueError:
            raise
        except Exception as error:
            self._finish(serial, "gas_stop", client, "failed", str(error))
            return "unconfirmed"
        # HTTP success alone does not confirm a physical stop: check relay echo and zero write.
        problems, unread, readings = self._gas_stop_evidence(flow, [channel])
        confirmed = not problems
        if confirmed:
            result, message = "stopped", self._flow_message(unread, readings)
        else:
            result, message = "failed", self._unconfirmed("Gas stop", problems, flow.get("fault"))
        self._finish(serial, "gas_stop", client, result, message)
        return "confirmed" if confirmed else "unconfirmed"

    def stop(self, client, wait_s=0, gas_channel=None):
        validate_client(client)
        if gas_channel is not None:
            if type(gas_channel) is not int or not 0 <= gas_channel <= 2:
                raise ValueError("gas_channel must be 0, 1 or 2")
            return self._gas_stop(client, gas_channel)
        if (
            isinstance(wait_s, bool)
            or not isinstance(wait_s, (int, float))
            or not 0 <= wait_s <= 15
            or not math.isfinite(wait_s)
        ):
            raise ValueError("wait_s must be a finite number from 0 to 15")
        deadline = time.monotonic() + wait_s
        serial = self._begin()
        while True:
            try:
                status = self.lifecycle.stop_sequence()
            except Exception as error:
                self._finish(serial, "stop", client, "failed", str(error))
                return "unconfirmed"
            confirmed, message = self._stop_confirmed(status)
            # Repeat the stop, which is safe, until it is confirmed or wait_s ends.
            if confirmed or status["locked"] or time.monotonic() >= deadline:
                break
            time.sleep(min(STOP_RETRY_S, max(0, deadline - time.monotonic())))
        self._finish(
            serial,
            "stop",
            client,
            "stopped" if confirmed else "failed",
            message,
        )
        return "confirmed" if confirmed else "unconfirmed"


def make_service(
    *,
    demo=False,
    config=None,
    gas_map=None,
    idle_gas=None,
    orphan_grace_min=None,
    clock=time.monotonic,
    wall_clock=time.time,
):
    """Construct live settings or isolated demo transports without connecting."""
    if not demo:
        lifecycle = FurnaceService(
            config=config,
            gas_map=gas_map,
            idle_gas=idle_gas,
            orphan_grace_min=orphan_grace_min,
            clock=clock,
            wall_clock=wall_clock,
        )
        return FurnaceWebService(lifecycle, wall_clock=wall_clock)
    temporary = TemporaryDirectory(prefix="mg400-furnace-demo-")
    furnace_serial = FurnaceSerial(clock=clock)
    flow_serial = MFCSerial()

    def furnace_factory(**settings):
        furnace_serial.open()
        instrument = minimalmodbus.Instrument(furnace_serial, settings["slave_address"])
        return Furnace.attach(instrument=instrument, **settings)

    def flow_factory(**settings):
        flow_serial.open()
        return MFCFlowController(serial_connection=flow_serial, **settings)

    try:
        lifecycle = FurnaceService(
            config=FurnaceConfig(port="sim://furnace", flow_port="sim://mfc"),
            gas_map={0: "Demo gas 1", 1: "Demo gas 2", 2: "Demo gas 3"},
            idle_gas={},
            orphan_grace_min=15,
            state_store=StateStore(Path(temporary.name) / "furnace/state.json"),
            furnace_factory=furnace_factory,
            flow_factory=flow_factory,
            clock=clock,
            wall_clock=wall_clock,
        )
        return FurnaceWebService(lifecycle, demo=True, temporary=temporary, wall_clock=wall_clock)
    except BaseException:
        temporary.cleanup()
        raise


def create_app(service, *, base_path="/"):
    """Serve the contract at the base path."""
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    app.register_blueprint(contract_blueprint(service, base_path=base_path, lease=service.lease))

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    return app
