"""Device access of the chip transfer tools through labctl.

Every request goes through ``labctl`` (``sudo -n labctl`` when not root), so the Console's
leases, speed cap, alarm refusal and the bench twin check of ``labctl robot move`` stay in
force. Each call is echoed as ``> labctl ...`` and its duration goes to the timing log.
"""

import json
import os
import shlex
import subprocess
import time
import tomllib
import urllib.request

from .config import ROOT
from .stop import Stop

ROBOT_TOML = ROOT / "config" / "robot.toml"
FRAME_URL = "http://127.0.0.1:1984/api/frame.jpeg?src={camera}"
LEVEL_SCRIPT = """
import socket, sys
sys.path.insert(0, {src!r})
from mg400.controller_ownership import ControllerOwnership
own = ControllerOwnership({host!r})
own.acquire()
try:
    s = socket.create_connection(({host!r}, 29999), timeout=5)
    s.sendall(b"SetCollisionLevel({level})")
    print("controller reply:", s.recv(1024).decode(errors="replace").strip())
    s.close()
finally:
    own.release()
"""


def labctl_prefix():
    return ["labctl"] if os.geteuid() == 0 else ["sudo", "-n", "labctl"]


class LabctlBench:
    """The real bench. ``calls``: an open file for 1 JSON line per call (timing log)."""

    simulated = False

    def __init__(self, session, *, echo=print, calls=None, run=subprocess.run):
        self.session, self.echo, self.calls, self._run = session, echo, calls, run
        self.last_reply = None

    # ---- plumbing
    def now(self):
        return time.time()

    def sleep(self, seconds):
        time.sleep(seconds)

    def call(self, *args, timeout=150):
        argv = [*labctl_prefix(), *args, "--session", self.session]
        self.echo("> labctl " + shlex.join([*args, "--session", self.session]))
        t0 = time.time()
        try:
            done = self._run(argv, capture_output=True, text=True, timeout=timeout)
            try:
                reply = json.loads(done.stdout)
            except ValueError:
                reply = {"ok": False, "raw": (done.stdout + done.stderr)[-300:]}
        except subprocess.TimeoutExpired:
            reply = {"ok": False, "outcome": "timeout", "raw": f"no reply in {timeout} s"}
        if self.calls is not None:
            line = {"t": round(t0, 3), "dt": round(time.time() - t0, 3), "call": list(args)}
            self.calls.write(json.dumps(line) + "\n")
            self.calls.flush()
        return reply

    # ---- robot
    def state(self):
        """Robot state with a known pose (the pose is empty for a moment while the arm moves)."""
        for _ in range(25):
            reply = self.call("robot", "state")
            st = reply.get("state") or {}
            actual = st.get("actual")
            if isinstance(actual, list) and len(actual) == 4 and None not in actual:
                return st
            time.sleep(0.2)
        raise Stop("NO_POSE", f"robot gives no pose: {str(reply)[:200]}")

    def robot(self, verb):
        return self.call("robot", verb)

    def move(self, pose, speed, check=True):
        x, y, z, r = (f"{float(v):.3f}" for v in pose)
        extra = [] if check else ["--no-collision-check"]
        self.last_reply = (
            time.time(),
            self.call("robot", "move", x, y, z, r, "--speed", str(speed), *extra),
        )
        return self.last_reply[1]

    def vacuum(self, operation):
        return self.call("robot", "vacuum", operation)

    def gauge_after_move(self):
        """Gauge of the last move reply when it is fresh, else None."""
        if self.last_reply and time.time() - self.last_reply[0] < 1.0:
            st = (self.last_reply[1] or {}).get("state") or {}
            return (st.get("pressure") or {}).get("gauge_hpa")
        return None

    def set_collision_level(self, level, controller_src):
        """Release the robot, send SetCollisionLevel(level) as UID 1000 (controller lock owner),
        take the robot again. Return (ok, text)."""
        with open(ROBOT_TOML, "rb") as handle:
            host = tomllib.load(handle)["robot"]["host"]
        self.call("robot", "release")
        script = LEVEL_SCRIPT.format(src=str(controller_src), host=host, level=int(level))
        self.echo(f"> SetCollisionLevel({int(level)}) on {host}:29999 as UID 1000")
        done = self._run(
            ["sudo", "-n", "-u", "#1000", "python3", "-"],
            input=script,
            capture_output=True,
            text=True,
            timeout=30,
        )
        text = (done.stdout.strip() + " " + done.stderr.strip()[-200:]).strip()
        ok = "controller reply:" in done.stdout and done.stdout.split(":", 1)[1].strip().startswith(
            "0"
        )
        self.call("robot", "take")
        return ok, text

    # ---- other devices
    def take(self, device):
        return self.call(device, "take")

    def release(self, device):
        return self.call(device, "release")

    def stage_state(self):
        raw = self.call("stage", "state").get("state") or {}
        return {m["id"]: m["position"] for m in raw.get("motors", [])}, raw

    def stage_goto(self, motor, position, speed=None):
        extra = ["--speed", str(speed)] if speed else []
        return self.call(
            "stage", "goto", motor, str(position), "--timeout", "90", *extra, timeout=150
        )

    def furnace(self):
        return self.call("furnace", "state").get("state") or {}

    def locate_chips(self, camera, touch_z):
        return self.call("vision", "locate", "chips", str(camera), f"{touch_z:.2f}", timeout=180)

    def frame(self, camera="camera5"):
        import cv2
        import numpy as np

        with urllib.request.urlopen(FRAME_URL.format(camera=camera), timeout=8) as reply:
            data = reply.read()
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
