"""Microscope contract lifecycle with explicit reference and motion authority.

Construction is inert. Real devices open only in start(), after measured settings
have been validated. Demo transports use the MIC-01 simulator and generated images.
"""

import copy
import http.client
import json
import logging
import math
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from furnace.recordings import (
    FRAME_METADATA_FIELDS,
    create_run,
    finalize_run_recording,
    normalize_recording_settings,
)
from furnace.video import VideoToolsMissing
from labkit import ports
from labkit.client import ServiceClient
from labkit.describe import command, describe, parameter
from labkit.errors import ServiceError
from labkit.events import EventLog
from labkit.lease import Lease

from . import calibrate
from .aruco_locator import Locator
from .aruco_switch import (
    OBJECTIVE_ORDER,
    ArucoObjectiveSwitcher,
    SwitchSettings,
    SwitchVisionError,
    full_steps_to_pulses,
    select_objective,
)
from .autofocus import AutofocusCancelled, AutoFocuser, NoFocusPeak, validate_focus_roi
from .focus_travel import (
    DEFAULT_AUTOFOCUS_RANGES,
    DEFAULT_FOCUS_TRAVEL,
    FocusTravelMixin,
)
from .motors import CommandRejected, MotorController
from .paths import private_open, run_path
from .side_capture import SideCaptureCancelled
from .sim import MicroscopeSimulator
from .turret_session import TurretCalibrationMixin
from .visual_focus import VISUAL_ACTIONS, VisualFocusMixin

LOGGER = logging.getLogger(__name__)

# Turret nudges in full steps, and their speed in MICRO 4 pulses/s.
# These are the turret keys and speed of `python -m microscope.calibrate setup`.
NUDGE_STEPS = (-10, -1, 1, 10)
# The objective on each turret position, by side-camera marker ID (ISO 8578 colour ring).
OBJECTIVE_NAMES = {0: "5x", 1: "10x", 2: "20x", 3: "50x"}
NUDGE_SPEED = 40
# A learned turn between 2 objectives stays within this many full steps of the default.
PAIR_STEPS_RANGE = 25
# Legacy previews are reduced. Native microscope previews retain every pixel.
# The shared microscope encode budget does not change acquisition or recording.
PREVIEW_SIZE = (1296, 972)
MICROSCOPE_PREVIEW_INTERVAL = 1 / 15
# A crash before VideoWriter.release() loses the open segment: keep segments short.
RECORDING_SEGMENT_MINUTES = 10
MAX_RECORDING_SEGMENTS = 1024
# Camera-only commands. Motor faults and motor stops do not cancel them.
RECORDING_ACTIONS = (
    "start_recording",
    "stop_recording",
    "record_with_sequence",
    "set_stabilization",
)
# Commands that use only the microscope camera. Their failures do not stop motors.
CAMERA_SETTINGS_ACTIONS = ("set_camera_settings", "auto_white_balance")
CAMERA_ACTIONS = (*RECORDING_ACTIONS, *CAMERA_SETTINGS_ACTIONS, "snapshot")


@dataclass(frozen=True)
class MicroscopeConfig:
    serial: str = ""
    side_stream: str = ""
    # Width, height and frame rate of the side stream from MG400_CAMERA_MODES.
    side_mode: tuple[int, int, int] | None = None
    focus_limits: tuple[int, int] | None = None
    switch_focus: int | None = None
    home_switch: bool | None = None
    # Measured turret window for nudges, in full steps from the selected objective.
    nudge_steps: int = 0
    lease_seconds: float = 3.0
    focus_speed: int = 800
    furnace_url: str = ports.url("furnace")

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        side_stream = env.get("MG400_MICROSCOPE_SIDE_STREAM", "")
        side_mode = None
        if side_stream:
            from cameras.config import camera_configuration

            # The side reader must expect the mode that go2rtc captures for this stream.
            cameras = camera_configuration(env)
            if side_stream in cameras.streams:
                side_mode = cameras.modes[cameras.streams.index(side_stream)]
        return cls(
            serial=env.get("MG400_MICROSCOPE_SERIAL", ""),
            side_stream=side_stream,
            side_mode=side_mode,
            # The focus limits, clearance and turret window are fixed in code.
            focus_limits=tuple(calibrate.FOCUS_LIMITS),
            switch_focus=calibrate.SWITCH_FOCUS,
            home_switch=calibrate.HOME_SWITCH,
            nudge_steps=calibrate.nudge_steps(),
        ).validate()

    def validate(self):
        if (
            self.focus_limits is None
            or len(self.focus_limits) != 2
            or any(
                type(value) is not int or not -(2**31) <= value < 2**31
                for value in self.focus_limits
            )
            or not self.focus_limits[0] <= 0 <= self.focus_limits[1]
            or self.focus_limits[0] == self.focus_limits[1]
        ):
            raise ValueError("Measured focus limits must include zero and have nonzero travel")
        if (
            type(self.switch_focus) is not int
            or not self.focus_limits[0] <= self.switch_focus <= self.focus_limits[1]
            or type(self.home_switch) is not bool
        ):
            raise ValueError("Set measured clearance and whether a focus home switch exists")
        if not self.home_switch and self.switch_focus != 0:
            raise ValueError("Manual focus zero is at clearance; SWITCH_FOCUS must be 0")
        if type(self.nudge_steps) is not int or not 0 <= self.nudge_steps <= 20:
            raise ValueError("The turret nudge window must be 0..20 full steps")
        if not math.isfinite(self.lease_seconds) or self.lease_seconds <= 0:
            raise ValueError("Invalid control lease duration")
        if type(self.focus_speed) is not int or not 1 <= self.focus_speed <= 10000:
            raise ValueError("Invalid focus speed")
        return self


class _NoMetadataRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class FurnaceReadingsClient(ServiceClient):
    """Read the contract and state with bounded bodies and no mutation methods.

    Connect and response headers retain the socket timeout. The separate body
    budget is checked between read1 calls; it is not a total request deadline.
    """

    def __init__(self, url, *, timeout=0.5):
        super().__init__(url, "microscope-readings", timeout=timeout)
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoMetadataRedirect()
        )

    def _body(self, response):
        limit, deadline = 256 * 1024, time.monotonic() + 1.0
        blocks, size = [], 0
        while True:
            if time.monotonic() >= deadline:
                raise ServiceError(504, "Furnace metadata body deadline exceeded")
            block = response.read1(min(65536, limit - size + 1))
            if time.monotonic() >= deadline:
                raise ServiceError(504, "Furnace metadata body deadline exceeded")
            if not block:
                return b"".join(blocks)
            size += len(block)
            if size > limit:
                raise ServiceError(502, "Furnace metadata body exceeds its size limit")
            blocks.append(block)

    def _request(self, path, data=None):
        if path not in ("api/describe", "api/state") or data is not None:
            raise ServiceError(403, "The furnace readings provider is read-only")
        headers = {"Accept": "application/json"}
        request = urllib.request.Request(self.base_url + path, headers=headers)
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                payload = self._body(response)
        except urllib.error.HTTPError as error:
            error.close()
            raise ServiceError(error.code, "Furnace metadata request was refused") from error
        except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
            raise ServiceError(503, "Furnace metadata is unavailable") from error
        try:
            value = json.loads(payload)
        except (ValueError, UnicodeError) as error:
            raise ServiceError(502, "Furnace metadata is not valid JSON") from error
        if not isinstance(value, dict):
            raise ServiceError(502, "Furnace metadata must be an object")
        return value


class FurnaceReadings:
    """One explicit polling worker; frame callbacks only read its short-lived cache."""

    def __init__(self, client, events, *, clock=time.monotonic):
        self.client, self.events, self.clock = client, events, clock
        self._lock = threading.Lock()
        self._quit = threading.Event()
        self._thread = None
        self._closed = False
        self._sample = None
        self._received = None
        self._error = "Furnace readings have not arrived"
        self._missed = False

    @staticmethod
    def _number(value):
        return type(value) in (int, float) and math.isfinite(value)

    @classmethod
    def _validate(cls, state):
        if not isinstance(state, dict) or state.get("service") != "furnace":
            raise ValueError("Unexpected furnace readings service")
        sequence = state.get("sequence")
        if (
            state.get("connected") is not True
            or not isinstance(sequence, dict)
            or type(sequence.get("running")) is not bool
            or not isinstance(sequence.get("phase"), str)
            or len(sequence["phase"]) > 64
        ):
            raise ValueError("Furnace readings are incomplete")
        index, started = sequence.get("current_index"), sequence.get("started_at")
        if index is not None and (type(index) is not int or not 0 <= index < 10000):
            raise ValueError("Invalid furnace sequence index")
        if started is not None and (not cls._number(started) or started <= 0):
            raise ValueError("Invalid furnace sequence identity")
        if sequence["running"] and started is None:
            raise ValueError("Running furnace sequence has no identity")
        names = ("sample_time", "pv", "sv", "ramp")
        values = {key: state.get(key) for key in names}
        if any(value is not None and not cls._number(value) for value in values.values()):
            raise ValueError("Furnace numeric readings are invalid")
        if not isinstance(state.get("run_state"), str) or len(state["run_state"]) > 64:
            raise ValueError("Furnace run state is invalid")
        targets = {f"gas_{index + 1}_target_percent": None for index in range(3)}
        flow = state.get("flow")
        if not isinstance(flow, dict):
            raise ValueError("Furnace gas readings are invalid")
        channels = flow.get("gas_channels", [])
        if not isinstance(channels, list) or len(channels) > 3:
            raise ValueError("Furnace gas readings are invalid")
        seen = set()
        for channel in channels:
            if not isinstance(channel, dict):
                raise ValueError("Furnace gas channel is invalid")
            index, value = channel.get("channel_index"), channel.get("target_percent")
            if (
                type(index) is not int
                or index not in range(3)
                or index in seen
                or (value is not None and (not cls._number(value) or not 0 <= value <= 100))
            ):
                raise ValueError("Furnace gas channel is invalid")
            seen.add(index)
            targets[f"gas_{index + 1}_target_percent"] = value
        if type(state.get("locked")) is not bool or "fault" not in state:
            raise ValueError("Furnace health state is incomplete")
        healthy = not state["locked"] and state["fault"] is None
        metadata = dict(
            temperature_sample_time=values["sample_time"],
            temperature_c=values["pv"],
            target_c=values["sv"],
            ramp_rate_c_per_min=values["ramp"],
            furnace_state=state["run_state"],
            sequence_running=sequence["running"],
            sequence_step=None
            if sequence.get("current_index") is None
            else sequence["current_index"] + 1,
            sequence_phase=sequence["phase"],
            **targets,
        )
        return {
            "metadata": metadata if healthy else dict.fromkeys(FRAME_METADATA_FIELDS),
            "sequence": dict(
                running=sequence["running"],
                started_at=started,
                phase=sequence["phase"],
                healthy=healthy,
            ),
        }

    def poll_once(self):
        """One fake-testable request. Never called by the acquisition thread."""
        detail = {}
        try:
            value = self._validate(self.client.state())
            error = (
                None
                if value["sequence"]["healthy"]
                else "Furnace readings are faulted; recording metadata is blank"
            )
        except Exception as failure:
            value, error = None, "Furnace readings unavailable; recording metadata is blank"
            detail = {"error": str(failure) or type(failure).__name__}
        with self._lock:
            if self._closed:
                return
            # Keep a fresh healthy sample through one failed read. The snapshot
            # age limit still blanks it when the next read also fails.
            if (
                value is None
                and not self._missed
                and self._error is None
                and self._sample is not None
                and 0 <= self.clock() - self._received <= 2.5
            ):
                self._missed = True
                return
            self._missed = False
            changed = error != self._error
            self._sample, self._received, self._error = value, self.clock(), error
        if changed:
            self.events.add(
                "warning" if error else "info", error or "Furnace readings available", **detail
            )

    def start(self):
        with self._lock:
            if self._closed:
                raise RuntimeError("Furnace readings provider is closed")
            if self._thread is not None:
                return
            self._thread = threading.Thread(
                target=self._run, name="microscope-readings", daemon=True
            )
            try:
                self._thread.start()
            except BaseException:
                self._thread = None
                raise

    def _run(self):
        while not self._quit.is_set():
            started = time.monotonic()
            self.poll_once()
            self._quit.wait(max(0, 1.0 - (time.monotonic() - started)))

    def snapshot(self):
        with self._lock:
            fresh = (
                not self._closed
                and self._sample is not None
                and self._received is not None
                and 0 <= self.clock() - self._received <= 2.5
            )
            return {
                "available": fresh and self._error is None,
                "error": self._error if fresh else self._error or "Furnace readings are stale",
                "metadata": copy.deepcopy(self._sample["metadata"])
                if fresh
                else dict.fromkeys(FRAME_METADATA_FIELDS),
                "sequence": copy.deepcopy(self._sample["sequence"]) if fresh else None,
            }

    def close(self):
        with self._lock:
            self._closed = True
            self._quit.set()
            worker = self._thread
        if worker is not None and worker is not threading.current_thread():
            worker.join(2)
            if worker.is_alive():
                raise RuntimeError("Furnace metadata request is still stopping")


class _ContractLease:
    """Lease changes end the reference handoff under the same lease lock."""

    def __init__(self, service):
        self.service = service
        self.raw = service._lease

    @property
    def on_expire(self):
        return self.raw.on_expire

    @on_expire.setter
    def on_expire(self, value):
        self.raw.on_expire = value

    def acquire(self, client):
        with self.raw.control(client, require_holder=False):
            self.service._expire_handoff_locked()
            value = self.raw.acquire(client)
            self.service._expire_handoff_locked()
            self.service._renew_job_authority(client)
            with self.service._lock:
                self.service._handoff_deadline = None
            return value

    def renew(self, client):
        with self.raw.control(client):
            value = self.raw.renew(client)
            self.service._renew_job_authority(client)
            return value

    def release(self, client):
        with self.raw.control(client, require_holder=False):
            self.service._expire_handoff_locked()
            sampled_at = self.service._clock()
            lease_state = self.raw.snapshot()
            if lease_state["holder"] == client:
                self.service._prepare_idle_handoff(sampled_at + lease_state["remaining_s"])
            return self.raw.release(client)

    def control(self, client, *, require_holder=True):
        return self.raw.control(client, require_holder=require_holder)

    def poll(self):
        expired = self.raw.poll()
        with self.raw.control("reference-handoff", require_holder=False):
            return self.service._expire_handoff_locked() or expired

    def snapshot(self):
        return self.raw.snapshot()


class _AuthorityCancel:
    """An irreversible cancellation flag that also expires at the job lease deadline.

    Motor dispatch checks this token without acquiring service or lease locks.
    A heartbeat can extend a live token; an expired or stopped token stays revoked.
    """

    def __init__(self, clock, deadline):
        self._clock, self._deadline = clock, deadline
        self._event = threading.Event()
        self._lock = threading.Lock()

    def set(self):
        self._event.set()

    def is_set(self):
        with self._lock:
            if self._clock() >= self._deadline:
                self._event.set()
            return self._event.is_set()

    def renew(self, deadline):
        with self._lock:
            if self._clock() >= self._deadline:
                self._event.set()
            if not self._event.is_set():
                self._deadline = deadline

    def wait(self, timeout=None):
        end = None if timeout is None else time.monotonic() + timeout
        while not self.is_set():
            remaining = None if end is None else end - time.monotonic()
            if remaining is not None and remaining <= 0:
                return False
            self._event.wait(0.05 if remaining is None else min(0.05, remaining))
        return True


class _Unidentified(RuntimeError):
    """The side camera did not identify an objective.

    Before a turn, nothing moved. During a turn, the turret is stopped and disabled.
    Focus keeps its reference in both cases.
    """


@dataclass
class _Job:
    ident: str
    action: str
    client: str
    args: dict
    cancel: _AuthorityCancel
    done: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None


@dataclass
class _Recording:
    ident: str
    client: str
    command_id: str
    options: dict
    cancel: _AuthorityCancel
    sequence: bool = False
    sequence_started_at: float | None = None
    finish: threading.Event = field(default_factory=threading.Event)
    started: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    data: dict = field(default_factory=dict)
    failure: str | None = None


class _NoFurnace:
    def state(self):
        raise ServiceError(503, "Demo furnace readings require an injected provider")


class _DemoSerial:
    """In-memory firmware transport. Its reader advances only synthetic time."""

    def __init__(self, *, home_switch=False):
        self.sim = MicroscopeSimulator(
            home_switch=home_switch,
            home_direction=-1 if home_switch else 0,
            home_max_steps=100 if home_switch else 0,
        )
        self.is_open = True
        self.lock = threading.RLock()
        self.replies = queue.Queue()
        self.commands = []
        self.focus_origin = 0

    def emit(self, lines):
        for line in lines:
            self.replies.put((line + "\n").encode("ascii"))

    def write(self, payload):
        with self.lock:
            text = payload.decode("ascii").strip()
            self.commands.append(text)
            if text == "FOCUS ZERO":
                self.focus_origin += self.sim.focus.position
            self.emit(self.sim.command(text))
        return len(payload)

    def readline(self, size=513):
        try:
            return self.replies.get(timeout=0.002)
        except queue.Empty:
            with self.lock:
                if self.sim.homing:
                    self.sim.set_home_switch(True)
                self.emit(self.sim.advance(0.025))
            return b""

    def flush(self):
        pass

    def reset_input_buffer(self):
        pass

    def close(self):
        self.is_open = False
        self.replies.put(b"")


class _DemoCamera:
    def __init__(self, port, *, side=False):
        self.port, self.side = port, side
        self.is_open = False
        self.stabilization_enabled = False
        self._serial = 0
        self._texture = None
        self.sdk_camera = SimpleNamespace(get_AutoExpoEnable=lambda: False)

    def open(self):
        self._texture = np.random.default_rng(8).integers(0, 256, (200, 200), dtype=np.uint8)
        self.is_open = True
        return self

    def close(self):
        self.is_open = False

    def set_stabilization(self, value):
        self.stabilization_enabled = bool(value)

    def set_auto_exposure(self, _value):
        pass

    def get_frame_packet(self, after_id=None, wait=True, timeout=2.0, copy=True, raw=False):
        if not self.is_open:
            raise RuntimeError("Demo camera is closed")
        with self.port.lock:
            position = (
                self.port.sim.objective.position
                if self.side
                else self.port.focus_origin + self.port.sim.focus.position
            )
            focus_position = self.port.focus_origin + self.port.sim.focus.position
        if self.side:
            ident = round(position / 740) % 4
            offset = round((position - round(position / 740) * 740) / 8)
            frame = np.full((200, 200), 255, np.uint8)
            marker = cv2.aruco.generateImageMarker(
                cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), ident, 80
            )
            x = max(1, min(119, 60 - offset))
            y = max(1, min(119, 60 + round(focus_position / 10)))
            frame[y : y + 80, x : x + 80] = marker
            captured_at = time.monotonic()
        else:
            sigma = min(8.0, abs(position - 12) / 12)
            frame = (
                self._texture.copy()
                if sigma < 0.1
                else cv2.GaussianBlur(self._texture, (31, 31), sigma)
            )
            captured_at = time.time()
        self._serial += 1
        return self._serial, captured_at, cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)


class _DemoCapture:
    """Synthetic input to the same public camera/recording owner used on Linux."""

    def __init__(self, port):
        self._camera = _DemoCamera(port).open()
        self._closed = threading.Event()
        self._settings_lock = threading.Lock()
        self._settings = {"auto_exposure": 0, "exposure_us": 10000, "gain": 100}
        self.white_balance_requests = 0
        self.width = self.height = 200
        self.sdk_camera = SimpleNamespace(
            get_AutoExpoEnable=lambda: self._settings["auto_exposure"],
            put_AutoExpoEnable=lambda value: self._settings.update(auto_exposure=int(value)),
            get_ExpoTime=lambda: self._settings["exposure_us"],
            put_ExpoTime=lambda value: self._settings.update(exposure_us=value),
            get_ExpTimeRange=lambda: (100, 1000000, 10000),
            get_ExpoAGain=lambda: self._settings["gain"],
            put_ExpoAGain=lambda value: self._settings.update(gain=value),
            get_ExpoAGainRange=lambda: (100, 500, 100),
            get_TempTint=lambda: (6503, 1000),
            AwbOnce=self._request_white_balance,
        )

    def _request_white_balance(self):
        self.white_balance_requests += 1

    def get_camera_settings(self):
        from toupcam_camera.settings import read_settings

        with self._settings_lock:
            if self._closed.is_set():
                raise RuntimeError("Demo camera is closed")
            return read_settings(self.sdk_camera)

    def configure_camera(self, settings, *, cancel=None):
        from toupcam_camera.settings import configure

        with self._settings_lock:
            if self._closed.is_set():
                raise RuntimeError("Demo camera is closed")
            return configure(self.sdk_camera, settings, cancel=cancel)

    def auto_white_balance(self, *, cancel=None):
        from toupcam_camera.settings import white_balance_once

        with self._settings_lock:
            if self._closed.is_set():
                raise RuntimeError("Demo camera is closed")
            return white_balance_once(self.sdk_camera, cancel=cancel)

    def read(self, timeout=0.5):
        if self._closed.wait(min(0.04, timeout)):
            return False, None
        return True, self._camera.get_frame_packet()[2]

    def release(self):
        self._closed.set()
        self._camera.close()


# A lossless still of the largest accepted frame (16 MP, 4 channels) fits in this bound.
MAX_STILL = 80 * 1024 * 1024


@dataclass(frozen=True)
class PreviewFrame:
    """One encoded frame. ``jpeg`` holds PNG bytes when the read asked for ``png``."""

    frame_id: int
    captured_at: float
    jpeg: bytes


def _jpeg(pixels):
    ok, encoded = cv2.imencode(".jpg", pixels, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok or encoded.nbytes > 16_777_216:
        raise ServiceError(503, "Microscope preview exceeds the frame limit")
    return encoded.tobytes()


def _png(pixels):
    ok, encoded = cv2.imencode(".png", pixels, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not ok or encoded.nbytes > MAX_STILL:
        raise ServiceError(503, "Microscope still exceeds the frame limit")
    return encoded.tobytes()


def _reduced(pixels):
    """Shrink a frame by a whole factor to fit PREVIEW_SIZE. Cut each side to a multiple of 8.

    A whole factor keeps the area average cheap. go2rtc sends the JPEG to ffmpeg
    over RTP, which gives the size in units of 8 pixels.
    """
    height, width = pixels.shape[:2]
    factor = max(-(-width // PREVIEW_SIZE[0]), -(-height // PREVIEW_SIZE[1]))
    if factor > 1:
        size = (width // factor, height // factor)
        pixels = cv2.resize(pixels, size, interpolation=cv2.INTER_AREA)
        height, width = pixels.shape[:2]
    keep_height, keep_width = height // 8 * 8 or height, width // 8 * 8 or width
    top, left = (height - keep_height) // 2, (width - keep_width) // 2
    return pixels[top : top + keep_height, left : left + keep_width]


class MicroscopeService(TurretCalibrationMixin, VisualFocusMixin, FocusTravelMixin):
    def __init__(
        self,
        config=None,
        *,
        demo=False,
        motor=None,
        camera=None,
        side_camera=None,
        clock=time.monotonic,
        wall_clock=time.time,
        autofocus_factory=AutoFocuser,
        switcher_factory=ArucoObjectiveSwitcher,
        readings=None,
        recordings_root=None,
        recording_finalizer=finalize_run_recording,
        turret_store=None,
    ):
        config = config or MicroscopeConfig()
        self.demo = bool(demo)
        self.config = (
            replace(
                config,
                serial="/dev/serial/by-id/offline-microscope",
                side_stream="demo",
                focus_limits=(-200, 200),
                switch_focus=0,
                home_switch=bool(config.home_switch),
                nudge_steps=20,
            )
            if demo
            else config
        )
        self._motor, self._camera, self._side = motor, camera, side_camera
        self._demo_port = None
        self._autofocus_factory, self._switcher_factory = autofocus_factory, switcher_factory
        self._clock, self._wall_clock = clock, wall_clock
        self._lock = threading.RLock()
        self._lifecycle = threading.RLock()
        self._frame_condition = threading.Condition(self._lock)
        self._frame_reads = 0
        # The newest preview of each camera. Its viewers share 1 encode of each frame.
        self._preview_lock = threading.Lock()
        self._previews = {}
        self._microscope_preview_due = float("-inf")
        self._lease = Lease(self.config.lease_seconds, clock=clock, on_expire=self.on_lease_expired)
        self.lease = _ContractLease(self)
        self._handoff_deadline = None
        self.events = EventLog()
        self._camera_session = None
        self._stop_epoch = 0
        self._readings = readings or FurnaceReadings(
            _NoFurnace() if self.demo else FurnaceReadingsClient(self.config.furnace_url),
            self.events,
            clock=clock,
        )
        self._recordings_root = recordings_root
        self._recording_finalizer = recording_finalizer
        self._recording = None
        self._recording_stop_fault = False
        self._recording_data = self._empty_recording()
        self._recording_sequence = dict(armed=False, id=None, client=None, sequence_started_at=None)
        self._quit = threading.Event()
        self._started = self._closed = self._starting = False
        self._shutdown_complete = False
        self._owners_closing = False
        self._poller = None
        self._job = None
        self._stopping = False
        self._stop_done = threading.Event()
        self._stop_done.set()
        self._stop_outcome = "confirmed"
        self._stop_thread = None
        self._seq = 0
        self._fault = None
        self._reference = None
        self._status = None
        self._objective_id = None
        # Full steps that nudges turned the turret since select_objective aligned it.
        # None: unknown, at start and after a failed or stopped turn.
        self._objective_offset = None
        # Full steps that the last aligned turn needed, for each (source, target) pair.
        self._pair_steps = {}
        self._init_turret_calibration(turret_store)
        self._focus_travel_limit = DEFAULT_FOCUS_TRAVEL
        self._apply_autofocus_ranges(DEFAULT_AUTOFOCUS_RANGES)
        self._focus_verified = None
        self._autofocus_run = dict(
            phase="idle",
            objective_id=None,
            stage=None,
            score=None,
            position_pulses=None,
            verified=False,
            completed=[],
            error=None,
            sequence=False,
            search_half_range_pulses=None,
        )
        self._last_command = self._last_result = None
        self.expiry_count = 0

    @staticmethod
    def _empty_recording():
        return dict(
            id=None,
            status="idle",
            client=None,
            start_command_id=None,
            stop_command_id=None,
            run_name="",
            mode="time_lapse",
            capture_interval_seconds=30.0,
            output_fps=1.0,
            frame_count=0,
            started_at=None,
            finished_at=None,
            segments=[],
            timestamps=None,
            summary=None,
            archived=False,
            error=None,
        )

    @staticmethod
    def _recording_parameters():
        return {
            "recording_id": parameter("string", pattern="^[0-9a-f]{32}$"),
            "run_name": parameter("string", maxLength=80),
            "mode": parameter("string", enum=["time_lapse", "live"]),
            "capture_interval_seconds": parameter("number", minimum=0.1, maximum=3600),
            "output_fps": parameter("number", minimum=0.1, maximum=120),
        }

    def _recording_arguments(self, action, args):
        if action == "set_stabilization":
            if set(args) != {"enabled"} or type(args["enabled"]) is not bool:
                raise ValueError("Stabilization requires enabled: boolean")
            return
        allowed = set(self._recording_parameters())
        if action == "record_with_sequence":
            allowed.add("enabled")
            if type(args.get("enabled")) is not bool:
                raise ValueError("Record with sequence requires enabled: boolean")
        if action == "stop_recording":
            allowed = {"recording_id"}
        elif args.get("enabled") is False:
            allowed = {"recording_id", "enabled"}
        if (
            set(args) - allowed
            or not isinstance(args.get("recording_id"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", args.get("recording_id", ""))
        ):
            raise ValueError("Recording requires a new 32-character lowercase hexadecimal ID")
        name = args.get("run_name", "")
        if not isinstance(name, str) or len(name) > 80 or any(not c.isprintable() for c in name):
            raise ValueError("Recording name must contain at most 80 printable characters")
        if args.get("mode", "time_lapse") not in ("time_lapse", "live"):
            raise ValueError("Recording mode must be time_lapse or live")
        for key, maximum in (("capture_interval_seconds", 3600), ("output_fps", 120)):
            if key in args and (
                type(args[key]) not in (int, float) or not 0.1 <= args[key] <= maximum
            ):
                raise ValueError("Recording timing is outside its allowed range")
        if args.get("mode") == "live" and "capture_interval_seconds" in args:
            raise ValueError("Live recording does not use a capture interval")

    def _recording_draining(self):
        recording = self._recording
        return recording is not None and (
            recording.cancel.is_set()
            # A terminal status can precede camera cleanup and slot release.
            or recording.data["status"] in {"finalizing", "completed", "stopped", "failed"}
        )

    def _check_recording(self, recording):
        # The copied authority deadline is checked without a lease/service lock
        # inversion, including from the compiler/archive cancellation callback.
        with self._lock:
            # A motor stop or fault does not end the recording: only Stop, lease
            # loss and shutdown cancel it.
            if recording is not self._recording or recording.cancel.is_set() or self._closed:
                raise SideCaptureCancelled("Recording authority was revoked")

    def _recording_metadata(self, recording):
        readings = self._readings.snapshot()
        with self._lock:
            if recording is self._recording and not recording.cancel.is_set():
                recording.data["frame_count"] += 1
        return readings["metadata"]

    def _recording_command(self, job):
        self._check_job(job)
        if job.action == "set_stabilization":
            self._camera.set_stabilization(job.args["enabled"], cancel=job.cancel)
            self._check_job(job)
            return {"stabilization": bool(self._camera.stabilization_enabled)}
        if job.action == "stop_recording" or job.args.get("enabled") is False:
            with self._lock:
                recording = self._recording
                if (
                    recording is None
                    or recording.ident != job.args["recording_id"]
                    or recording.client != job.client
                ):
                    raise ValueError("The recording ID is not active for this client")
                if job.action == "record_with_sequence":
                    if not recording.sequence:
                        raise ValueError("This recording was not armed for a sequence")
                    recording.cancel.set()
                    recording.finish.set()
                    self._recording_sequence["armed"] = False
                    accepted = dict(self._recording_sequence, id=recording.ident, client=job.client)
                    return {"recording_sequence": copy.deepcopy(accepted)}
                if recording.data["status"] != "recording":
                    raise ValueError("Recording has not started or is already stopping")
                recording.data["stop_command_id"] = job.ident
                recording.finish.set()
            while not recording.done.wait(0.05):
                self._check_job(job)
            self._check_job(job)
            with self._lock:
                if recording.data["status"] != "completed":
                    raise RuntimeError(recording.data["error"] or "Recording did not finalize")
                return {"recording": copy.deepcopy(recording.data)}
        sequence = job.action == "record_with_sequence"
        self._readings.start()
        initial = self._readings.snapshot().get("sequence")
        if sequence and (initial is None or not initial["healthy"] or initial["running"]):
            raise ValueError("Arming requires fresh, healthy, idle furnace readings")
        options = normalize_recording_settings(job.args)
        options["run_name"] = job.args.get("run_name") or "Untitled run"
        deadline = self._lease_deadline()
        with self._lock:
            self._check_job_locked(job)
            if self._recording is not None:
                raise ValueError("A recording or sequence arm is already active")
            recording = _Recording(
                job.args["recording_id"],
                job.client,
                job.ident,
                options,
                _AuthorityCancel(self._clock, deadline),
                sequence,
            )
            recording.data = dict(
                self._empty_recording(),
                id=recording.ident,
                client=job.client,
                start_command_id=job.ident,
                status="starting",
                **{
                    key: options[key]
                    for key in ("run_name", "mode", "capture_interval_seconds", "output_fps")
                },
            )
            self._recording, self._recording_data = recording, recording.data
            if sequence:
                self._recording_sequence = dict(
                    armed=True, id=recording.ident, client=job.client, sequence_started_at=None
                )
            accepted = copy.deepcopy(self._recording_sequence)
            recording.thread = threading.Thread(
                target=self._run_recording,
                args=(recording, initial),
                name="microscope-recording",
                daemon=True,
            )
            try:
                recording.thread.start()
            except BaseException:
                recording.cancel.set()
                recording.data.update(status="failed", error="Recording worker could not start")
                self._recording_sequence["armed"] = False
                self._recording = None
                recording.done.set()
                raise
        # An arm also reserves its persistent ID before acknowledging acceptance.
        while not recording.started.wait(0.05):
            self._check_job(job)
        self._check_job(job)
        if recording.failure:
            raise RuntimeError(recording.failure)
        if sequence:
            return {"recording_sequence": accepted}
        with self._lock:
            self._check_recording(recording)
            return {"recording": copy.deepcopy(recording.data)}

    def _run_recording(self, recording, initial):
        camera_attempted = False
        try:
            self._check_recording(recording)
            video, directory = create_run(
                recording.options["run_name"],
                "microscope",
                recordings_root=self._recordings_root,
                recording_id=recording.ident,
            )
            self._check_recording(recording)
            if recording.sequence:
                recording.started.set()
                while True:
                    self._check_recording(recording)
                    sequence = self._readings.snapshot().get("sequence")
                    if sequence is not None:
                        if not sequence["healthy"]:
                            raise RuntimeError("Furnace sequence became unhealthy")
                        if sequence["running"]:
                            if sequence["started_at"] == initial["started_at"]:
                                raise RuntimeError("Furnace sequence identity did not change")
                            recording.sequence_started_at = sequence["started_at"]
                            with self._lock:
                                self._recording_sequence.update(
                                    armed=False, sequence_started_at=recording.sequence_started_at
                                )
                            break
                    recording.finish.wait(0.05)
            self._check_recording(recording)
            camera_attempted = True
            self._camera.start_recording(
                video,
                fps=recording.options["output_fps"],
                timestamps_path=video.with_suffix(".timestamps.csv"),
                segment_minutes=RECORDING_SEGMENT_MINUTES,
                minimum_free_gb=recording.options["minimum_free_gb"],
                metadata_provider=lambda: self._recording_metadata(recording),
                metadata_fields=FRAME_METADATA_FIELDS,
                mode=recording.options["mode"],
                capture_interval_seconds=recording.options["capture_interval_seconds"],
                output_fps=recording.options["output_fps"],
                private_output=True,
                cancel=recording.cancel,
            )
            self._check_recording(recording)
            with self._lock:
                recording.data.update(
                    status="recording",
                    started_at=self._wall_clock(),
                    timestamps="video.timestamps.csv",
                )
                self._seq += 1
            recording.started.set()
            while not recording.finish.wait(0.05):
                self._check_recording(recording)
                if (
                    self._camera.recording_error
                    or getattr(self._camera, "last_error", None)
                    or not self._camera.is_recording
                ):
                    raise RuntimeError("Camera recording stopped unexpectedly")
                if len(self._camera.recording_segments) > MAX_RECORDING_SEGMENTS:
                    raise RuntimeError("Recording segment limit reached")
                if recording.sequence:
                    sequence = self._readings.snapshot().get("sequence")
                    if sequence is not None:
                        if (
                            not sequence["healthy"]
                            or sequence["started_at"] != recording.sequence_started_at
                        ):
                            raise RuntimeError("Furnace sequence identity or health changed")
                        if not sequence["running"]:
                            if sequence["phase"] not in ("complete", "cooling"):
                                raise RuntimeError("Furnace sequence did not complete normally")
                            recording.finish.set()
            self._check_recording(recording)
            with self._lock:
                recording.data["status"] = "finalizing"
                self._seq += 1
            self._camera.stop_recording()
            camera_attempted = False
            self._check_recording(recording)
            segments = [Path(path).name for path in self._camera.recording_segments]
            if (
                self._camera.recording_error
                or getattr(self._camera, "last_error", None)
                or not recording.data["frame_count"]
                or not 1 <= len(segments) <= MAX_RECORDING_SEGMENTS
                or len(set(segments)) != len(segments)
                or any(not re.fullmatch(r"video_[0-9]{4}\.mp4", name) for name in segments)
            ):
                raise RuntimeError("Recording media is incomplete")
            with self._lock:
                recording.data["segments"] = segments
            archived, summary, _ = self._recording_finalizer(
                directory,
                recordings_root=self._recordings_root,
                check_cancel=lambda: self._check_recording(recording),
            )
            self._check_recording(recording)
            if Path(summary).name != f"{recording.ident}_shortened_3_min.mp4":
                raise RuntimeError("Recording summary identity does not match")
            with self._lock:
                self._check_recording(recording)
                recording.data.update(
                    status="completed",
                    summary=Path(summary).name,
                    archived=archived is not None,
                    finished_at=self._wall_clock(),
                )
        except BaseException as error:
            cancelled = recording.cancel.is_set() or isinstance(error, SideCaptureCancelled)
            if cancelled:
                failure = "Recording stopped; local files are retained"
                LOGGER.info("Recording %s stopped: %r", recording.ident, error)
            else:
                cause = f": {error}" if isinstance(error, VideoToolsMissing) else ""
                failure = f"Recording failed{cause}; local files are retained"
                LOGGER.error("Recording %s failed: %r", recording.ident, error, exc_info=error)
            with self._lock:
                recording.failure = failure
                recording.data.update(
                    status="stopped" if cancelled else "failed",
                    error=recording.failure,
                    finished_at=self._wall_clock(),
                )
            self.events.add("warning", recording.failure, recording_id=recording.ident)
        finally:
            if camera_attempted:
                try:
                    self._camera.stop_recording()
                except Exception:
                    with self._lock:
                        self._recording_stop_fault = True
                        recording.data.update(
                            status="failed", error="Camera recording shutdown is unconfirmed"
                        )
                    self._latch_fault("recording", "Camera recording shutdown is unconfirmed")
                    self.stop("recording-cleanup-failed", 0, keep_recording=True)
            with self._lock:
                if recording is self._recording:
                    self._recording = None
                    self._recording_sequence["armed"] = False
                    self._seq += 1
                recording.started.set()
                recording.done.set()

    def describe(self):
        specifications = {
            "select_objective": {
                "id": parameter(
                    "integer",
                    enum=list(OBJECTIVE_ORDER),
                    description="Objective ID: "
                    + ", ".join(f"{i} = {OBJECTIVE_NAMES[i]}" for i in OBJECTIVE_ORDER),
                    names={str(i): OBJECTIVE_NAMES[i] for i in OBJECTIVE_ORDER},
                )
            },
            "objective_nudge": {"steps": parameter("integer", enum=list(NUDGE_STEPS))},
            "autofocus": {
                "mode": parameter("string", enum=["full", "local"]),
                "current_height": parameter("boolean", default=True),
                "focus_roi": parameter(
                    "object",
                    properties={
                        key: parameter("number", minimum=0, maximum=1)
                        for key in ("x", "y", "width", "height")
                    },
                    required=["x", "y", "width", "height"],
                    additionalProperties=False,
                ),
            },
            "focus_move": {"steps": parameter("integer", minimum=-(2**31), maximum=2**31 - 1)},
            "autofocus_sequence": {},
            "snapshot": {
                "path": parameter("string", minLength=1),
                "raw": parameter("boolean", default=False),
                "after_id": parameter("integer", minimum=0),
                "expected_instance": parameter("string", minLength=1),
                "expected_camera_session": parameter("string", minLength=1),
            },
            "start_recording": self._recording_parameters(),
            "stop_recording": {"recording_id": parameter("string", pattern="^[0-9a-f]{32}$")},
            "record_with_sequence": dict(
                self._recording_parameters(), enabled=parameter("boolean")
            ),
            "set_stabilization": {"enabled": parameter("boolean")},
            "set_camera_settings": {
                "auto_exposure": parameter("boolean"),
                "exposure_us": parameter("integer", minimum=1),
                "gain": parameter("integer", minimum=1),
            },
            "auto_white_balance": {},
        }
        for name in ("select_objective", "autofocus", "snapshot"):
            specifications[name]["expected_instance"] = parameter("string", minLength=1)
            specifications[name]["expected_stop_epoch"] = parameter("integer", minimum=0)
        return describe(
            service="microscope",
            version="1",
            demo=self.demo,
            zones=["furnace-window"],
            lease_seconds=self.config.lease_seconds,
            on_lease_expiry=(
                "Cancel work, STOP ALL and disable both motors. "
                "Verify focus sharpness before a lens change."
            ),
            commands={
                name: command(
                    parameter(
                        "object",
                        properties=properties,
                        required=(
                            []
                            if name in ("snapshot", "set_camera_settings")
                            else ["id"]
                            if name == "select_objective"
                            else ["mode"]
                            if name == "autofocus"
                            else ["recording_id"]
                            if name == "start_recording"
                            else ["recording_id", "enabled"]
                            if name == "record_with_sequence"
                            else list(properties)
                        ),
                        additionalProperties=False,
                        **({"minProperties": 1} if name == "set_camera_settings" else {}),
                    )
                )
                for name, properties in specifications.items()
            },
        )

    def snapshot(self):
        self._sync_motor_fault()
        lease_state = self._lease.snapshot()
        with self._lock:
            status = self._status
            connected = bool(self._started and self._motor and self._motor.connected)
            power_status = (
                status
                if connected
                and status is not None
                and self._motor.fault is None
                and status.session == self._motor.session
                and status.reference_epoch == self._motor.reference_epoch
                else None
            )
            if (
                self._reference is not None
                and self._motor is not None
                and self._reference != (self._motor.session, self._motor.reference_epoch)
            ):
                self._reference = None
            known = self._reference is not None
            return dict(
                service="microscope",
                instance=self.events.instance,
                camera_session=self._camera_session,
                stop_epoch=self._stop_epoch,
                seq=self._seq,
                ts_unix=self._wall_clock(),
                demo=self.demo,
                connected=connected,
                busy=self._job is not None
                or self._turret_session is not None
                or self._stopping
                or self._recording_draining(),
                locked=self._fault is not None,
                fault=copy.deepcopy(self._fault),
                lease=lease_state,
                last_command=copy.deepcopy(self._last_command),
                objective_id=self._objective_id,
                objective_offset_steps=self._objective_offset,
                objective_offset_limit_steps=self.config.nudge_steps,
                focus_position_pulses=status.focus.position if known and status else None,
                focus_zero_known=known,
                focus_reference="relative_command",
                focus_travel_limit_pulses=self._focus_travel_limit,
                autofocus_settings=self.autofocus_settings(),
                autofocus_run=copy.deepcopy(self._autofocus_run),
                focus_limits_pulses=list(
                    getattr(
                        self._job,
                        "visual_limits",
                        (-self._focus_travel_limit, self._focus_travel_limit),
                    )
                ),
                turret_profile=self._visual_profile_summary(),
                visual_focus=copy.deepcopy(self._visual_focus),
                motor_power={
                    "objective": {
                        "enabled": power_status.objective.enabled if power_status else None,
                        "sleeping": (
                            getattr(power_status.objective, "sleeping", None)
                            if power_status
                            else None
                        ),
                    },
                    "focus": {
                        "enabled": power_status.focus.enabled if power_status else None,
                        "sleeping": (
                            getattr(power_status.focus, "sleeping", None) if power_status else None
                        ),
                    },
                },
                cameras={
                    "microscope": bool(self._camera and self._camera.is_open),
                    "side": bool(
                        self._side
                        and self._side.is_open
                        and getattr(self._side, "last_error", None) is None
                    ),
                },
                last_result=copy.deepcopy(self._last_result),
                recording=copy.deepcopy(self._recording_data),
                recording_sequence=copy.deepcopy(self._recording_sequence),
                stabilization=bool(
                    self._camera and getattr(self._camera, "stabilization_enabled", False)
                ),
                furnace_readings={
                    key: value
                    for key, value in self._readings.snapshot().items()
                    if key in ("available", "error")
                },
            )

    def camera_diagnostics(self):
        """Read capture diagnostics without changing acquisition or control state."""
        with self._frame_condition:
            if self._closed or not self._started:
                raise ServiceError(503, "Microscope service is closed")
            owner = self._camera
            if owner is None or not owner.is_open:
                raise ServiceError(503, "Microscope camera is unavailable")
            if self._frame_reads >= 4:
                raise ServiceError(503, "Microscope frame readers are busy")
            self._frame_reads += 1
            camera_session = self._camera_session
        try:
            diagnostics = getattr(owner, "get_diagnostics", None)
            if diagnostics is None:
                raise ServiceError(503, "Microscope camera diagnostics are unavailable")
            return {
                "instance": self.events.instance,
                "camera_session": camera_session,
                "demo": self.demo,
                "camera": diagnostics(),
                "native_preview_max_fps": 1 / MICROSCOPE_PREVIEW_INTERVAL,
            }
        except ServiceError:
            raise
        except Exception as error:
            raise ServiceError(503, "Microscope camera diagnostics failed") from error
        finally:
            with self._frame_condition:
                self._frame_reads -= 1
                self._frame_condition.notify_all()

    def camera_settings(self):
        """Read capabilities on demand from the owned camera without acquiring control."""
        with self._frame_condition:
            if self._closed or not self._started:
                raise ServiceError(503, "Microscope service is closed")
            owner = self._camera
            if owner is None or not owner.is_open:
                raise ServiceError(503, "Microscope camera is unavailable")
            if self._frame_reads >= 4:
                raise ServiceError(503, "Microscope frame readers are busy")
            self._frame_reads += 1
            session, instance = self._camera_session, self.events.instance
        try:
            reader = getattr(owner, "get_camera_settings", None)
            if not callable(reader):
                raise ServiceError(503, "Microscope camera settings are unavailable")
            settings = reader()
            with self._lock:
                self._check_camera_identity(owner, session, instance)
                return self._camera_settings_result(settings, session, instance)
        except ServiceError:
            raise
        except Exception as error:
            raise ServiceError(503, "Microscope camera settings could not be read") from error
        finally:
            with self._frame_condition:
                self._frame_reads -= 1
                self._frame_condition.notify_all()

    def _check_camera_identity(self, owner, session, instance):
        if (
            self._closed
            or not self._started
            or self._camera is not owner
            or not owner.is_open
            or self._camera_session != session
            or self.events.instance != instance
        ):
            raise ServiceError(409, "Microscope camera changed; refresh camera settings")

    def _camera_settings_result(self, settings, session, instance):
        return {
            "instance": instance,
            "camera_session": session,
            "demo": self.demo,
            "settings": settings,
        }

    def _camera_settings_command(self, job):
        self._check_job(job)
        with self._lock:
            self._check_camera_identity(job.camera_owner, job.camera_session, job.camera_instance)
        if job.action == "set_camera_settings":
            settings = job.camera_owner.configure_camera(job.args, cancel=job.cancel)
        else:
            settings = job.camera_owner.auto_white_balance(cancel=job.cancel)
        self._check_job(job)
        with self._lock:
            self._check_camera_identity(job.camera_owner, job.camera_session, job.camera_instance)
            result = self._camera_settings_result(settings, job.camera_session, job.camera_instance)
        if job.action == "auto_white_balance":
            result.update(status="requested", message="White balance requested.")
        return result

    def read_frame(
        self, camera, *, after_id=None, timeout=0.5, preview=False, png=False, native_preview=False
    ):
        """Read and encode one bounded copy from an already owned camera.

        ``png=True`` encodes a lossless full-size PNG still instead of a JPEG.

        Frame IDs and timestamp domains are unchanged: the main camera uses its
        capture wall time and the side camera uses its monotonic receive time.
        Native microscope previews retain resolution and share a 15 fps encode
        budget. Legacy previews fit PREVIEW_SIZE. Viewers share encoded frames.
        """
        if native_preview and (camera != "microscope" or png or not preview):
            raise ValueError("Native preview requires the microscope preview mode")
        if not isinstance(camera, str) or camera not in ("microscope", "side"):
            raise ValueError("Unknown microscope camera")
        if after_id is not None and (type(after_id) is not int or not 0 <= after_id < 2**63):
            raise ValueError("after_id must be a nonnegative integer")
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or not 0 <= timeout <= 0.5
        ):
            raise ValueError("Frame timeout must be within 0..0.5 seconds")
        with self._frame_condition:
            if self._closed or not self._started:
                raise ServiceError(503, "Microscope service is closed")
            owner = self._camera if camera == "microscope" else self._side
            if owner is None or not owner.is_open:
                raise ServiceError(503, "Microscope camera is unavailable")
            if self._frame_reads >= 4:
                raise ServiceError(503, "Microscope frame readers are busy")
            self._frame_reads += 1
        try:
            # A preview only reads the frame: the camera publishes a new array for each frame.
            packet = owner.get_frame_packet(
                after_id=after_id, wait=timeout > 0, timeout=timeout, copy=not preview
            )
            with self._frame_condition:
                if self._closed or not self._started:
                    raise ServiceError(503, "Microscope service closed during frame read")
            if packet is None:
                return None
            frame_id, captured_at, pixels = packet
            if (
                type(frame_id) is not int
                or frame_id < 0
                or isinstance(captured_at, bool)
                or not isinstance(captured_at, (int, float))
                or not math.isfinite(captured_at)
                or not isinstance(pixels, np.ndarray)
                or pixels.dtype != np.uint8
                or pixels.ndim not in (2, 3)
                or not pixels.shape[0]
                or not pixels.shape[1]
                or pixels.shape[0] * pixels.shape[1] > 16_000_000
                or (pixels.ndim == 3 and pixels.shape[2] not in (1, 3, 4))
            ):
                raise ServiceError(503, "Microscope camera returned an invalid frame")
            if after_id is not None and frame_id <= after_id:
                return None
            if png:
                frame = PreviewFrame(frame_id, float(captured_at), _png(pixels))
            elif preview:
                frame = self._preview(
                    camera, frame_id, float(captured_at), pixels, native=native_preview
                )
                if after_id is not None and frame.frame_id <= after_id:
                    return None
            else:
                frame = PreviewFrame(frame_id, float(captured_at), _jpeg(pixels))
            with self._frame_condition:
                if self._closed or not self._started:
                    raise ServiceError(503, "Microscope service closed during frame read")
                return frame
        except ServiceError:
            raise
        except Exception as error:
            raise ServiceError(503, "Microscope camera read failed") from error
        finally:
            with self._frame_condition:
                self._frame_reads -= 1
                self._frame_condition.notify_all()

    def _preview(self, camera, frame_id, captured_at, pixels, *, native=False):
        """Share encoded frames, with a global 15 fps budget for the microscope."""
        with self._preview_lock:
            key = (camera, "native") if native else camera
            cached = self._previews.get(key)
            # The ID and the time identify 1 frame, also after the side camera opens again.
            if cached and cached.frame_id == frame_id and cached.captured_at == captured_at:
                return cached
            if (
                native
                and cached
                and frame_id < cached.frame_id
                and captured_at <= cached.captured_at
            ):
                # A concurrent reader can reach this lock with an older packet.
                return cached
            now = time.monotonic()
            if native:
                if cached and now < self._microscope_preview_due:
                    return cached
                self._microscope_preview_due = now + MICROSCOPE_PREVIEW_INTERVAL
                output = pixels
            else:
                output = _reduced(pixels)
            frame = PreviewFrame(frame_id, captured_at, _jpeg(output))
            self._previews[key] = frame
            return frame

    def _side_camera(self):
        """Create the side reader for the configured go2rtc stream and its capture mode."""
        from cameras.uvc import USBCamera

        if self.config.side_mode is None:
            return USBCamera(self.config.side_stream)
        width, height, fps = self.config.side_mode
        return USBCamera(self.config.side_stream, resolution=(width, height), fps=float(fps))

    def start(self, *, background=True):
        with self._lifecycle:
            with self._lock:
                if self._closed:
                    raise RuntimeError("Microscope service is closed")
                if self._started:
                    return self
                self._starting = True
            try:
                self.config.validate()
                self._load_focus_travel()
                self._load_autofocus_settings()
                if self.demo and self._motor is None:
                    self._demo_port = _DemoSerial(home_switch=self.config.home_switch)
                    self._motor = MotorController(serial_factory=lambda **_: self._demo_port)
                    if self._camera is None:
                        from toupcam_camera import MicroscopeCamera

                        self._camera = MicroscopeCamera(
                            camera_index=0,
                            resolution=(200, 200),
                            settings={},
                            stabilization=False,
                            capture_factory=lambda *_args, **_kwargs: _DemoCapture(self._demo_port),
                        )
                    self._side = self._side or _DemoCamera(self._demo_port, side=True)
                if self._motor is None:
                    self._motor = MotorController()
                if self._camera is None:
                    from toupcam_camera import MicroscopeCamera

                    self._camera = MicroscopeCamera()
                if self._side is None:
                    self._side = self._side_camera()
                self._motor.connect(self.config.serial, reset_seconds=0 if self.demo else 1.8)
                if not self._motor.focus_completion:
                    raise RuntimeError("Microscope service requires reference-aware firmware")
                self._motor.safe_stop_disable()
                self._motor.set_microstep(4)
                self._status = self._motor.read_status()
                self._camera.open()
                self._camera_session = uuid.uuid4().hex
                with self._lock:
                    if self._closed or self._quit.is_set():
                        raise RuntimeError("Microscope startup was cancelled")
                    self._started = True
                    self._seq += 1
                if background:
                    self._readings.start()
                    thread = threading.Thread(
                        target=self._poll, name="microscope-lease", daemon=True
                    )
                    thread.start()
                    self._poller = thread
            except BaseException:
                self.close()
                raise
            finally:
                self._starting = False
        return self

    def _poll(self):
        next_status = 0.0
        while not self._quit.wait(0.05):
            try:
                self.lease.poll()
                if self._motor is not None and self._motor.fault:
                    if self._latch_fault("motor", self._motor.fault):
                        self.stop("motor-monitor", 0, keep_recording=True)
                with self._lock:
                    idle = self._job is None and not self._stopping
                if idle and self._started and self._motor and time.monotonic() >= next_status:
                    next_status = time.monotonic() + 1.0
                    status = self._motor.read_status()
                    with self._lock:
                        self._status = status
                        self._seq += 1
            except SideCaptureCancelled:
                # Stop or a reference change can revoke an idle status read.
                # The driver drains that response; the next poll reads fresh state.
                continue
            except Exception as error:
                if self._latch_fault("monitor", str(error)):
                    self.stop("motor-monitor", 0, keep_recording=True)

    def _sync_motor_fault(self):
        if self._motor is not None and self._motor.fault:
            if self._latch_fault("motor", self._motor.fault):
                self.stop("motor-monitor", 0, keep_recording=True)

    def _latch_fault(self, code, message):
        with self._lock:
            first = self._fault is None
            self._fault = self._fault or {"code": code, "message": str(message)}
            self._reference = None
            self._seq += 1
            # The lock refuses new motor work. An active recording continues and
            # stop_recording can still finalize it.
            if self._job is not None and self._job.action not in RECORDING_ACTIONS:
                self._job.cancel.set()
            self._cancel_turret_session_locked()
            return first

    def _lease_deadline(self):
        sampled_at = self._clock()
        return sampled_at + self._lease.snapshot()["remaining_s"]

    def _renew_job_authority(self, client):
        deadline = self._lease_deadline()
        with self._lock:
            if self._job is not None and self._job.client == client:
                self._job.cancel.renew(deadline)
            if self._recording is not None and self._recording.client == client:
                self._recording.cancel.renew(deadline)
            if self._turret_session is not None and self._turret_session.client == client:
                self._turret_session.cancel.renew(deadline)

    def _expire_handoff_locked(self):
        # The caller holds the raw lease lock, so acquisition cannot revive a
        # reference after its original deadline even before the poller runs.
        with self._lock:
            if self._handoff_deadline is None or self._clock() < self._handoff_deadline:
                return False
            self._handoff_deadline = None
        self.on_lease_expired()
        return True

    def _prepare_idle_handoff(self, deadline):
        # The caller anchors this absolute deadline before sampling the lease.
        # Neither scheduling delay nor a status read can extend its authority.
        with self._lock:
            candidate = (
                self._job is None
                and self._turret_session is None
                and self._recording is None
                and not self._stopping
                and not self._fault
            )
            reference = self._reference
        if candidate and reference is not None:
            try:
                status = self._motor.read_status(timeout=1.0)
                with self._lock:
                    valid = (
                        self._clock() < deadline
                        and self._job is None
                        and self._recording is None
                        and not self._stopping
                        and not self._fault
                        and self._reference == reference
                        and reference == (status.session, status.reference_epoch)
                        and status.microstep == 4
                        and status.zeroed
                        and status.limited
                        and (status.minimum, status.maximum) == self.config.focus_limits
                        and not status.homing
                        and not status.objective.moving
                        and not status.focus.moving
                        and status.focus.enabled
                        and status.minimum <= status.focus.position <= status.maximum
                    )
                    if valid:
                        self._status = status
                        self._handoff_deadline = deadline
                        return
            except Exception as error:
                self._latch_fault("reference", str(error))
        self.stop("lease-released", 0)

    def command(self, action, args, client):
        with self._lease.control(client):
            return self._dispatch(action, args, client)

    def _arguments(self, action, args):
        if not isinstance(args, dict) or action not in self.describe()["commands"]:
            raise ValueError("Unknown microscope command or parameters")
        if action in RECORDING_ACTIONS:
            self._recording_arguments(action, args)
            return
        if action in CAMERA_SETTINGS_ACTIONS:
            allowed = (
                {"auto_exposure", "exposure_us", "gain"}
                if action == "set_camera_settings"
                else set()
            )
            if set(args) - allowed or (action == "set_camera_settings" and not args):
                raise ValueError("Unexpected or missing camera settings parameters")
            if "auto_exposure" in args and type(args["auto_exposure"]) is not bool:
                raise ValueError("auto_exposure must be a boolean")
            for key in ("exposure_us", "gain"):
                if key in args and (type(args[key]) is not int or args[key] < 1):
                    raise ValueError(f"{key} must be a positive integer")
            return
        required = {
            "select_objective": {"id"},
            "objective_nudge": {"steps"},
            "autofocus": {"mode"},
            "focus_move": {"steps"},
        }
        allowed = set(required.get(action, set()))
        if action == "snapshot":
            allowed = {"path", "raw", "after_id", "expected_instance", "expected_camera_session"}
        elif action == "autofocus":
            allowed |= {"current_height", "focus_roi"}
        if action in ("select_objective", "autofocus", "snapshot"):
            allowed |= {"expected_instance", "expected_stop_epoch"}
        if set(args) - allowed or not required.get(action, set()) <= set(args):
            raise ValueError("Unexpected or missing microscope command parameters")
        if "expected_stop_epoch" in args and (
            type(args["expected_stop_epoch"]) is not int or args["expected_stop_epoch"] < 0
        ):
            raise ValueError("expected_stop_epoch must be a nonnegative integer")
        if "expected_instance" in args and (
            not isinstance(args["expected_instance"], str)
            or not 1 <= len(args["expected_instance"]) <= 128
        ):
            raise ValueError("expected_instance must be a bounded nonempty string")
        if action == "select_objective" and (
            type(args["id"]) is not int or args["id"] not in OBJECTIVE_ORDER
        ):
            raise ValueError("Unknown objective ID")
        if action == "objective_nudge" and (
            type(args["steps"]) is not int or args["steps"] not in NUDGE_STEPS
        ):
            raise ValueError("Nudge steps must be -10, -1, 1 or 10 full steps")
        if action == "autofocus" and args["mode"] not in ("full", "local"):
            raise ValueError("Autofocus mode must be full or local")
        if action == "autofocus":
            if "current_height" in args and type(args["current_height"]) is not bool:
                raise ValueError("current_height must be a boolean")
            if "focus_roi" in args:
                validate_focus_roi(args["focus_roi"])
        if action == "snapshot":
            if "raw" in args and type(args["raw"]) is not bool:
                raise ValueError("raw must be a boolean")
            if "after_id" in args and (type(args["after_id"]) is not int or args["after_id"] < 0):
                raise ValueError("after_id must be a nonnegative integer")
            for key in ("expected_instance", "expected_camera_session"):
                if key in args and (
                    not isinstance(args[key], str) or not 1 <= len(args[key]) <= 128
                ):
                    raise ValueError(f"{key} must be a bounded nonempty string")
            if not args.get("raw", False) and set(args) & {
                "after_id",
                "expected_camera_session",
            }:
                raise ValueError("Snapshot frame fences require raw=true")
        if action == "focus_move" and (
            type(args["steps"]) is not int or not -(2**31) <= args["steps"] < 2**31
        ):
            raise ValueError("Focus steps must be a signed 32-bit integer")
        if action == "snapshot" and "path" in args:
            if not isinstance(args["path"], str) or not args["path"] or len(args["path"]) > 4096:
                raise ValueError("Snapshot path must be a nonempty bounded string")
            if os.path.lexists(run_path(args["path"])):
                raise ValueError("Snapshot path already exists")

    def _check_nudge(self, steps):
        """Refuse a nudge before motion unless it stays inside the measured window."""
        window = self.config.nudge_steps
        if not window:
            raise ServiceError(409, "Turret nudges are off: the turret window is 0")
        if self._objective_id is None or self._objective_offset is None:
            raise ServiceError(409, "Turret offset unknown: select another objective first")
        offset = self._objective_offset + steps
        if abs(offset) > window:
            raise ServiceError(
                409, f"The turret offset would be {offset:+d}, outside ±{window} full steps"
            )

    def _dispatch(self, action, args, client):
        self._arguments(action, args)
        self._sync_motor_fault()
        deadline = self._lease_deadline()
        ending = action == "stop_recording" or (
            action == "record_with_sequence" and not args["enabled"]
        )
        with self._lock:
            if args.get("expected_instance", self.events.instance) != self.events.instance:
                raise ServiceError(409, "Microscope process identity changed")
            if args.get("expected_stop_epoch", self._stop_epoch) != self._stop_epoch:
                raise ServiceError(409, "Microscope Stop revision changed")
            if not self._started or self._closed:
                raise ServiceError(503, "Microscope is not connected")
            # Ending a recording uses only the camera, so a lock or a motor stop permits it.
            if self._fault and not ending:
                raise ServiceError(409, "Microscope is locked; only stop is allowed")
            if (
                self._job is not None
                or self._turret_session is not None
                or (self._stopping and not ending)
                or self._recording_draining()
            ):
                raise ServiceError(409, "Microscope is busy")
            if action == "start_recording" or (
                action == "record_with_sequence" and args["enabled"]
            ):
                if self._recording is not None:
                    raise ServiceError(409, "A recording or sequence arm is already active")
            if action == "stop_recording" or (
                action == "record_with_sequence" and not args["enabled"]
            ):
                if (
                    self._recording is None
                    or self._recording.ident != args["recording_id"]
                    or self._recording.client != client
                ):
                    raise ServiceError(409, "The recording ID is not active for this client")
            profile = self._require_visual_profile() if action in VISUAL_ACTIONS else None
            if action == "objective_nudge":
                self._check_nudge(args["steps"])
            if action == "home_focus" and not self.config.home_switch:
                raise ServiceError(409, "No configured focus home switch")
            if action == "set_focus_zero" and self.config.home_switch:
                raise ServiceError(409, "Use home_focus: a focus home switch is configured")
            job = _Job(
                uuid.uuid4().hex,
                action,
                client,
                copy.deepcopy(args),
                _AuthorityCancel(self._clock, deadline),
            )
            if action in CAMERA_SETTINGS_ACTIONS:
                if self._camera is None or not self._camera.is_open:
                    raise ServiceError(503, "Microscope camera is unavailable")
                job.camera_owner = self._camera
                job.camera_session = self._camera_session
                job.camera_instance = self.events.instance
            if profile is not None:
                job.turret_profile = profile
                job.focus_travel_limit = self._focus_travel_limit
                job.focus_travel_used = 0
                job.autofocus_half_ranges = dict(enumerate(self._autofocus_range_values().values()))
                if action == "autofocus_sequence":
                    job.focus_travel_limit = 16 * sum(job.autofocus_half_ranges.values())
            self._job = job
            self._seq += 1
            thread = threading.Thread(
                target=self._run_job, args=(job,), name="microscope-command", daemon=True
            )
            job.thread = thread
            try:
                thread.start()
            except BaseException as error:
                job.cancel.set()
                self._job = None
                self._seq += 1
                job.done.set()
                self._latch_fault("worker", "Microscope command worker could not start")
                self.stop("worker-start-failed", 0, keep_recording=True)
                if isinstance(error, Exception):
                    raise ServiceError(503, "Microscope command worker could not start") from error
                raise
            return job.ident

    def _check_job_locked(self, job):
        camera = job.action in RECORDING_ACTIONS
        if (
            job is not self._job
            or job.cancel.is_set()
            or self._closed
            or (self._stopping and not camera)
        ):
            raise SideCaptureCancelled("Microscope command was stopped")
        if self._fault and not camera:
            raise RuntimeError(self._fault["message"])

    def _check_job(self, job):
        try:
            with self._lease.control(job.client):
                with self._lock:
                    self._check_job_locked(job)
        except ServiceError as error:
            job.cancel.set()
            raise SideCaptureCancelled("Microscope control lease was revoked") from error

    def _fresh_status(self, job=None):
        if job is not None:
            self._check_job(job)
        status = self._motor.read_status(cancel_event=job.cancel if job is not None else None)
        if job is not None:
            self._check_job(job)
        with self._lock:
            self._status = status
            self._seq += 1
        return status

    def _guard_reference(self, job, *, clearance=False):
        status = self._fresh_status(job)
        with self._lock:
            valid = (
                self._reference == (status.session, status.reference_epoch)
                and status.microstep == 4
                and status.zeroed
                and status.limited
                and (status.minimum, status.maximum)
                == getattr(job, "visual_limits", self.config.focus_limits)
                and not status.homing
                and status.focus.enabled
                and status.minimum <= status.focus.position <= status.maximum
            )
            if not valid:
                self._reference = None
                raise RuntimeError("focus position unknown or reference changed")
            if clearance and (
                status.focus.moving
                or status.focus.position
                != getattr(job, "visual_clearance", self.config.switch_focus)
            ):
                raise RuntimeError("Focus is not stationary at the verified clearance position")
        return status

    def _reference_focus(self, job):
        self._check_job(job)
        status = self._fresh_status(job)
        if status.objective.moving or status.focus.moving:
            raise RuntimeError("Stop both axes before establishing focus zero")
        self._motor.set_microstep(4, cancel_event=job.cancel)
        self._motor.focus_enable(cancel_event=job.cancel)
        if job.action == "home_focus":
            self._motor.focus_home(cancel_event=job.cancel)
        else:
            self._motor.focus_zero(cancel_event=job.cancel)
        self._motor.focus_limits(*self.config.focus_limits, cancel_event=job.cancel)
        status = self._fresh_status(job)
        if not (
            status.microstep == 4
            and status.zeroed
            and status.limited
            and not status.homing
            and status.focus.position == 0
            and not status.focus.moving
            and (status.minimum, status.maximum) == self.config.focus_limits
        ):
            raise RuntimeError("Firmware did not confirm focus zero and limits")
        with self._lease.control(job.client):
            with self._lock:
                self._check_job_locked(job)
                self._reference = (status.session, status.reference_epoch)
        return {"focus_position_pulses": 0, "focus_zero_known": True}

    def _locator(self):
        if not self.demo:
            return Locator()
        locator = object.__new__(Locator)
        locator.near_px = 50.0
        locator.references = {
            ident: {"center": [99.5, 99.5], "shape": [200, 200]} for ident in OBJECTIVE_ORDER
        }
        return locator

    def _side_frame(self, job, *, fresh=False):
        try:
            if fresh:
                latest = self._side.get_frame_packet(wait=False, copy=False)
                cursor = latest[0] if latest is not None else None
                if cursor is not None and (type(cursor) is not int or cursor < 0):
                    raise _Unidentified("Invalid side-camera frame ID")
                threshold, deadline = time.monotonic(), time.monotonic() + 5.0
                packet = None
                while time.monotonic() < deadline:
                    self._check_job(job)
                    candidate = self._side.get_frame_packet(after_id=cursor, timeout=0.2)
                    if candidate is None:
                        continue
                    frame_id, captured_at, _ = candidate
                    if (
                        type(frame_id) is not int
                        or frame_id < 0
                        or isinstance(captured_at, bool)
                        or not isinstance(captured_at, (int, float))
                        or not math.isfinite(captured_at)
                    ):
                        raise _Unidentified("Invalid side-camera frame metadata")
                    if (cursor is None or frame_id > cursor) and captured_at >= threshold:
                        packet = candidate
                        break
            else:
                packet = self._side.get_frame_packet(timeout=5.0)
        except SideCaptureCancelled:
            raise
        except RuntimeError as error:
            cause = error.__cause__ or error
            raise _Unidentified(f"Side camera is unavailable: {cause}") from error
        self._check_job(job)
        if packet is None:
            raise _Unidentified("No fresh side-camera frame")
        return packet[2]

    def _identify(self, job, locator, *, fresh=False):
        """Return the visible objective ID before a turret turn."""
        measurement = locator.locate(self._side_frame(job, fresh=fresh), only_target=False)
        if not measurement["markers"]:
            status = measurement["status"]
            if status == "image_size_mismatch":
                height, width = measurement["shape"]
                reference_height, reference_width = measurement["reference_shape"]
                status = (
                    f"side frame {width}x{height} does not match "
                    f"the {reference_width}x{reference_height} references"
                )
            raise _Unidentified(f"Objective identification failed: {status}")
        return select_objective(measurement["markers"])["id"]

    def _select(self, job, motor):
        if job.args["id"] == self._objective_id:
            return {"objective_id": self._objective_id, "switches": [], "autofocus_run": False}
        self._autofocus_update(phase="switching", verified=False)
        result = self._switch(job, motor, self._profile_locator(job.turret_profile))
        job.focus_evidence = None
        self._focus_verified = None
        self._autofocus_update(objective_id=result["objective_id"], verified=False)
        result["autofocus_run"] = False
        return result

    def _autofocus_sequence(self, job, motor):
        results = []
        for objective in OBJECTIVE_ORDER:
            self._check_job(job)
            if self._objective_id != objective:
                raise ValueError("The autofocus sequence lost the expected objective identity")
            result = self._autofocus(job, motor)
            self._remember_autofocus(job, result)
            results.append({"objective_id": objective, **result})
            if objective != OBJECTIVE_ORDER[-1]:
                self._verify_switch_focus(job)
                self._autofocus_update(phase="switching", verified=False)
                self._switch(
                    job, motor, self._profile_locator(job.turret_profile), target=objective + 1
                )
                job.focus_evidence = None
        return {"objective_id": self._objective_id, "autofocus_results": results}

    def _switch(self, job, motor, locator, *, target=None):
        current = self._identify(
            job, locator, fresh=getattr(job, "turret_profile", None) is not None
        )
        target = job.args["id"] if target is None else target
        completed = []
        for _ in range(3):
            if current == target:
                break
            if job.action == "autofocus_sequence":
                self._verify_switch_focus(job)
            self._guard_reference(job, clearance=True)
            # The turret has a gap between the last and the first objective. Never cross it.
            direction = 1 if OBJECTIVE_ORDER.index(target) > OBJECTIVE_ORDER.index(current) else -1
            expected = OBJECTIVE_ORDER[OBJECTIVE_ORDER.index(current) + direction]
            # The objectives are not evenly spaced. Start from the steps that this
            # pair needed last time, so the turn lands near the target.
            default_steps = SwitchSettings().switch_steps
            settings = SwitchSettings(
                switch_steps=self._pair_steps.get((current, expected), default_steps)
            )
            if self.demo:
                settings = replace(
                    settings,
                    enable_settle_seconds=0,
                    release_settle_seconds=0,
                    move_settle_seconds=0,
                )
            switcher = self._switcher_factory(
                self._side,
                motor,
                locator=locator,
                settings=settings,
                cancel_event=job.cancel,
                before_move=lambda: self._guard_reference(job, clearance=True),
            )
            with self._lock:
                # The turret leaves the confirmed objective. A failed turn keeps it unknown.
                self._objective_id = self._objective_offset = None
            switch_index = getattr(job, "switch_index", 0)
            job.switch_index = switch_index + 1
            try:
                result = switcher.run(
                    direction,
                    f"microscope/{job.ident}-switch-{switch_index}.csv",
                    source_id=current,
                )
            except SwitchVisionError as error:
                # The switcher stopped and disabled the turret. Focus did not move.
                raise _Unidentified(str(error)) from error
            self._check_job(job)
            if result.target_id != expected:
                raise RuntimeError("Objective switch returned an unexpected identity")
            learned = round(abs(result.commanded_full_steps))
            self._pair_steps[(current, expected)] = max(
                default_steps - PAIR_STEPS_RANGE, min(default_steps + PAIR_STEPS_RANGE, learned)
            )
            current = result.target_id
            if getattr(job, "visual_open", False):
                self._visual_measure(job, job.turret_profile, current)
            item = asdict(result)
            item["log_path"] = str(item["log_path"])
            completed.append(item)
        if current != target:
            raise RuntimeError("Requested objective was not confirmed")
        with self._lease.control(job.client):
            with self._lock:
                self._check_job_locked(job)
                if completed:
                    # The side camera aligned the turret on this objective.
                    self._objective_offset = 0
                elif current != self._objective_id:
                    # Nothing turned, but the counted offset belongs to another objective.
                    self._objective_offset = None
                self._objective_id = current
        return {"objective_id": current, "switches": completed}

    def _nudge(self, job):
        """Turn the turret by full steps at the current focus, with the setup tool's call."""
        steps = job.args["steps"]
        pulses = full_steps_to_pulses(steps)
        status = self._guard_reference(job)
        if status.objective.moving or status.focus.moving:
            raise RuntimeError("Both axes must be stationary before a turret nudge")
        target = status.objective.position + pulses
        with self._lease.control(job.client):
            with self._lock:
                self._check_job_locked(job)
                objective, offset = self._objective_id, self._objective_offset
                # The turret leaves its counted position. A failed nudge keeps it unknown.
                self._objective_id = self._objective_offset = None
                self._seq += 1
        self._motor.objective_speed(NUDGE_SPEED, cancel_event=job.cancel)
        self._motor.objective_enable(cancel_event=job.cancel)
        self._guard_reference(job)
        self._motor.send_and_wait(
            f"OBJ MOVE {pulses}", "DONE OBJ", timeout=3, cancel_event=job.cancel
        )
        status = self._guard_reference(job)
        if status.objective.moving or status.objective.position != target:
            raise RuntimeError("The turret nudge did not reach its position")
        self._motor.objective_disable(cancel_event=job.cancel)
        offset += steps
        with self._lease.control(job.client):
            with self._lock:
                self._check_job_locked(job)
                self._objective_id, self._objective_offset = objective, offset
        return {"objective_id": objective, "objective_offset_steps": offset}

    def _autofocus(self, job, motor):
        status = self._guard_reference(job)
        half_range = job.autofocus_half_ranges[self._objective_id]
        remaining = job.focus_travel_limit - job.focus_travel_used
        if remaining < 16 * half_range:
            raise ValueError(
                "The remaining autofocus travel budget cannot cover the selected scan range"
            )
        self._autofocus_update(
            phase="autofocus",
            objective_id=self._objective_id,
            verified=False,
            search_half_range_pulses=half_range,
        )
        center = max(
            status.minimum + half_range, min(status.focus.position, status.maximum - half_range)
        )
        # Preserve the requested scan range; never silently shrink it to the manual cap.
        if center != status.focus.position:
            motor.focus_move(center - status.focus.position)
        self._guard_reference(job)

        def progress(measurement):
            self._check_job(job)
            self._autofocus_update(
                stage=measurement.stage,
                score=measurement.score,
                position_pulses=center + measurement.position,
            )

        options = dict(speed=self.config.focus_speed, cancel_event=job.cancel, progress=progress)
        if self.demo:
            options.update(
                settle_seconds=0,
                precision_settle_seconds=0,
                frames_per_position=1,
                precision_frames_per_position=1,
                backlash_steps=min(200, 2 * half_range),
            )
        if "focus_roi" in job.args:
            options["focus_roi"] = job.args["focus_roi"]
        focuser = self._autofocus_factory(self._camera, motor, **options)
        if job.args.get("mode", "full") == "local":
            result = focuser.run_local(
                half_range=half_range,
                step=min(100, max(1, half_range // 4)),
                fine_radius=max(1, half_range // 2),
                lock_exposure=False,
            )
        else:
            fine = min(100, max(2, half_range // 4))
            result = focuser.run(
                half_range=half_range,
                coarse_step=max(fine + 1, min(1000, half_range)),
                fine_step=fine,
                ultrafine_step=min(10, fine - 1),
                lock_exposure=False,
            )
        self._check_job(job)
        # A best score on a window edge that is not a focus limit is a rising curve.
        edge = center + result.position
        if abs(result.position) >= half_range and status.minimum < edge < status.maximum - 1:
            raise NoFocusPeak(
                "The best focus score is at the edge of the autofocus window; "
                "the focus peak may be outside it. Run full autofocus."
            )
        status = self._guard_reference(job)
        return {"measurement": asdict(result), "focus_position_pulses": status.focus.position}

    def _save_snapshot(self, job):
        if job.args.get("raw", False):
            from .raw_snapshot import save_raw_snapshot

            return save_raw_snapshot(self, job)
        first = self._camera.get_frame_packet(wait=False)
        packet = self._camera.get_frame_packet(after_id=first[0] if first else None, timeout=2.0)
        self._check_job(job)
        if packet is None:
            raise RuntimeError("No fresh microscope frame")
        destination = run_path(job.args.get("path", f"microscope/{job.ident}.png"))
        ok, encoded = cv2.imencode(".png", packet[2])
        if not ok:
            raise RuntimeError("Microscope snapshot could not be encoded")
        self._check_job(job)
        with private_open(destination, "xb") as output:
            output.write(encoded.tobytes())
        self._check_job(job)
        return {"path": str(destination), "frame_id": packet[0], "captured_at": packet[1]}

    def _run_job(self, job):
        result, outcome, message = None, "ok", ""
        try:
            motor = _GuardedMotor(self, job)
            if job.action in VISUAL_ACTIONS:
                self._prepare_visual(job)
                if job.action == "objective_nudge":
                    try:
                        self._check_nudge(job.args["steps"])
                    except ServiceError as error:
                        raise ValueError(str(error)) from error
            if job.action in ("set_focus_zero", "home_focus"):
                result = self._reference_focus(job)
            elif job.action == "focus_move":
                motor.focus_move(job.args["steps"])
                result = {"focus_position_pulses": self._guard_reference(job).focus.position}
            elif job.action == "select_objective":
                result = self._select(job, motor)
            elif job.action == "objective_nudge":
                result = self._nudge(job)
            elif job.action == "autofocus":
                result = self._autofocus(job, motor)
                self._remember_autofocus(job, result)
            elif job.action == "autofocus_sequence":
                result = self._autofocus_sequence(job, motor)
            elif job.action == "snapshot":
                result = self._save_snapshot(job)
            elif job.action in CAMERA_SETTINGS_ACTIONS:
                result = self._camera_settings_command(job)
            elif job.action in RECORDING_ACTIONS:
                result = self._recording_command(job)
            self._check_job(job)
            if job.action in VISUAL_ACTIONS:
                self._finish_visual(job, "ok")
                if job.action == "autofocus" and (
                    "current_height" in job.args or "focus_roi" in job.args
                ):
                    result["focus_evidence"] = copy.deepcopy(self._focus_verified)
        except (SideCaptureCancelled, AutofocusCancelled) as error:
            outcome, message = "stopped", str(error)
            self.stop("command-cancel", 0, keep_recording=True)
        except (_Unidentified, NoFocusPeak) as error:
            # No turret turn started, the switcher stopped and disabled the turret after
            # the side camera lost the marker, or autofocus ended its motion normally.
            # Keep the confirmed focus reference.
            outcome, message = "failed", str(error)
        except Exception as error:
            if job.action in CAMERA_ACTIONS:
                # A camera-only command never moves a motor: a refusal or failure
                # (existing path, reused recording ID, camera start) keeps the
                # motors, the focus reference and the lock as they are.
                outcome = "stopped" if job.cancel.is_set() else "failed"
                message = str(error)
            elif isinstance(error, (ValueError, CommandRejected)):
                outcome, message = "failed", str(error)
                self.stop("command-refused", 0, keep_recording=True)
            else:
                outcome, message = "failed", str(error)
                if not job.cancel.is_set():
                    self._latch_fault("command", message)
                else:
                    outcome = "stopped"
                self.stop("command-failure", 0, keep_recording=True)
        finally:
            job.failure_message = message or None
            if getattr(job, "visual_open", False):
                self._finish_visual(job, outcome)
            if job.action in VISUAL_ACTIONS and outcome != "ok":
                self._autofocus_update(
                    phase="stopped" if outcome == "stopped" else "failed",
                    error=message,
                    verified=False,
                )
            with self._lock:
                if job.cancel.is_set() and outcome == "ok":
                    self.stop("completion-authority-expired", 0, keep_recording=True)
                    outcome, message, result = "stopped", "Microscope command was stopped", None
                if job is self._job:
                    self._last_command = dict(
                        id=job.ident,
                        action=job.action,
                        client=job.client,
                        result=outcome,
                        message=message,
                        finished_at=self._wall_clock(),
                    )
                    self._last_result = result if outcome == "ok" else None
                    self._job = None
                    self._seq += 1
                job.done.set()
            self.events.add(
                "info" if outcome == "ok" else "warning",
                "Microscope command finished",
                command_id=job.ident,
                action=job.action,
                params=job.args,
                client=job.client,
                result=outcome,
                message_detail=message,
            )

    def stop(self, client, wait_s=0, *, keep_recording=False):
        # Internal motor stops (refused or failed commands, motor faults) pass
        # keep_recording=True. Stop from a client, lease loss and shutdown end
        # the recording without finalization.
        if (
            isinstance(wait_s, bool)
            or not isinstance(wait_s, (int, float))
            or not 0 <= wait_s <= 15
        ):
            raise ValueError("Stop wait must be within 0..15 seconds")
        with self._lock:
            self._stop_epoch += 1
            if self._owners_closing:
                # All accepted work and the current motor cleanup have drained.
                # Teardown owns the devices now; Stop cannot reopen dispatch.
                return "unconfirmed" if self._recording_stop_fault else self._stop_outcome
            if self._job is not None and not (
                keep_recording and self._job.action in RECORDING_ACTIONS
            ):
                self._job.cancel.set()
            self._cancel_turret_session_locked()
            if self._recording is not None and not keep_recording:
                self._recording.cancel.set()
                self._recording.finish.set()
                self._recording_sequence["armed"] = False
            self._reference = None
            self._handoff_deadline = None
            self._visual_nudge_reference = None
            self._focus_verified = None
            self._seq += 1
            if not self._stopping:
                if self._motor is None:
                    return "confirmed"
                self._stopping = True
                self._stop_done.clear()
                self._stop_outcome = "pending"
                thread = threading.Thread(
                    target=self._finish_stop, name="microscope-stop", daemon=True
                )
                self._stop_thread = thread
                try:
                    thread.start()
                except BaseException as error:
                    self._stopping = False
                    self._stop_outcome = "unconfirmed"
                    self._stop_done.set()
                    self._latch_fault("stop", str(error))
        return self._wait_stop(time.monotonic() + wait_s)

    def _wait_stop(self, deadline, *, drain_motor=False):
        with self._lock:
            done = self._stop_done
        while True:
            done.wait(max(0, deadline - time.monotonic()))
            with self._lock:
                motor_done = self._stop_done.is_set()
                if (motor_done or not drain_motor) and (
                    self._recording_stop_fault or self._stop_outcome == "unconfirmed"
                ):
                    return "unconfirmed"
                if motor_done and self._recording is None:
                    return self._stop_outcome
                if time.monotonic() >= deadline:
                    return "pending"
                # A new cleanup can rearm the motor event. Once motors are done,
                # block on the current recorder instead of spinning on that set
                # event. Both waits share the caller's original deadline.
                done = self._stop_done if not motor_done else self._recording.done

    def _finish_stop(self):
        outcome = "confirmed"
        try:
            self._motor.safe_stop_disable()
        except Exception as error:
            outcome = "unconfirmed"
            self._latch_fault("stop", str(error))
        finally:
            with self._lock:
                self._reference = None
                self._stopping = False
                self._stop_outcome = outcome
                self._stop_done.set()
                self._seq += 1

    def on_lease_expired(self):
        self.expiry_count += 1
        self.stop("lease-expired", 0)

    def close(self):
        with self._lifecycle:
            with self._lock:
                if self._shutdown_complete:
                    return
                self._closed = True
                self._quit.set()
                job, recording = self._job, self._recording
            deadline = time.monotonic() + 15
            self.stop("shutdown", max(0, deadline - time.monotonic()))
            if recording is not None and not recording.done.wait(3):
                raise RuntimeError(
                    "Microscope recording is still stopping; camera owner is retained"
                )
            if job is not None and not job.done.wait(3):
                raise RuntimeError(
                    "Microscope command is still stopping; camera and motor owners are retained"
                )
            # A cancelled accepted job can request another cleanup before setting
            # done. Observe that current round without starting a new one or
            # renewing shutdown's original motor/recording wait budget.
            while True:
                self._wait_stop(deadline, drain_motor=True)
                with self._lock:
                    if not self._stop_done.is_set():
                        if time.monotonic() >= deadline:
                            raise RuntimeError(
                                "Microscope motor cleanup is still stopping; owners are retained"
                            )
                        continue
                    self._owners_closing = True
                    failures = (
                        []
                        if self._stop_outcome == "confirmed" and not self._recording_stop_fault
                        else ["Motor or recording shutdown is unconfirmed"]
                    )
                    break
            self._readings.close()
            with self._frame_condition:
                if not self._frame_condition.wait_for(lambda: self._frame_reads == 0, timeout=2.0):
                    # Keep both owners intact until the accepted read returns.
                    # A later explicit close can finish cleanup; no new read is admitted.
                    raise RuntimeError("Microscope frame reads are still stopping")
            for device in (self._side, self._camera):
                if device is not None:
                    try:
                        device.close()
                    except Exception as error:
                        failures.append(str(error))
            if self._motor is not None:
                try:
                    self._motor.disconnect()
                except Exception as error:
                    failures.append(str(error))
            if self._poller is not None and self._poller is not threading.current_thread():
                self._poller.join(1)
                if self._poller.is_alive():
                    failures.append("Microscope monitor did not stop")
            with self._lock:
                self._started = False
                self._reference = None
                self._shutdown_complete = True
            if failures:
                raise RuntimeError("Microscope shutdown failed: " + "; ".join(failures))


class _GuardedMotor:
    """An algorithm gets only job-bound operations, never unrestricted motor access."""

    def __init__(self, service, job):
        self.service, self.job = service, job

    @property
    def connected(self):
        return self.service._motor.connected

    @property
    def ramped_motion(self):
        # The demo advances virtual time. Real elapsed time cannot locate its moving frames.
        return self.service.demo or self.service._motor.ramped_motion

    def _call(self, name, *args):
        self.service._guard_reference(self.job)
        return getattr(self.service._motor, name)(*args, cancel_event=self.job.cancel)

    def focus_enable(self):
        return self._call("focus_enable")

    def focus_speed(self, speed):
        return self._call("focus_speed", speed)

    def objective_stop(self):
        return self.send_and_wait("STOP OBJ", "OK STOP OBJ")

    def objective_disable(self):
        return self._call("objective_disable")

    def focus_stop(self):
        self.service._check_job(self.job)
        return self.service._motor.send_and_wait(
            "STOP FOCUS", "OK STOP FOCUS", cancel_event=self.job.cancel
        )

    def focus_move_async(self, steps, *, cancel_event=None):
        status = self.service._guard_reference(self.job)
        if (
            type(steps) is not int
            or not status.minimum <= status.focus.position + steps <= status.maximum
        ):
            raise ValueError("Focus move exceeds the relative command travel bounds")
        self.service._reserve_focus_travel(self.job, steps)
        return self.service._motor.focus_move_async(steps, cancel_event=self.job.cancel)

    def wait_focus_done(self, ticket, *, cancel_event=None):
        self.service._check_job(self.job)
        return self.service._motor.wait_focus_done(ticket, cancel_event=self.job.cancel)

    def focus_move(self, steps, *, cancel_event=None):
        return self.wait_focus_done(self.focus_move_async(steps))

    def send_and_wait(self, command, response_prefix, *, timeout=5.0, cancel_event=None):
        self.service._check_job(self.job)
        if command.startswith("OBJ MOVE "):
            self.service._guard_reference(self.job, clearance=True)
        elif command not in (
            "STOP OBJ",
            "OBJ DISABLE",
            "OBJ ENABLE",
            "MICRO 4",
        ) and not re.fullmatch(r"OBJ SPEED [1-9]\d{0,4}", command):
            raise ValueError("The algorithm requested an unsupported motor operation")
        else:
            self.service._guard_reference(self.job)
        typed = {"OBJ ENABLE": "objective_enable", "OBJ DISABLE": "objective_disable"}
        if command in typed:
            return getattr(self.service._motor, typed[command])(cancel_event=self.job.cancel)
        if command == "MICRO 4":
            return self.service._motor.set_microstep(4, cancel_event=self.job.cancel)
        if command.startswith("OBJ SPEED "):
            return self.service._motor.objective_speed(
                int(command.split()[-1]), cancel_event=self.job.cancel
            )
        return self.service._motor.send_and_wait(
            command, response_prefix, timeout=timeout, cancel_event=self.job.cancel
        )
