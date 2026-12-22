"""Simulated bench for the chip transfer tools: tests and --dry-run plans.

The arm is the deterministic MG400 controller model of mg400.sim (EnableRobot, MovL,
DOExecute, DisableRobot on its dashboard and motion ports). Line pressure, stage, furnace,
leases and both cameras are small models here. Time is a model clock: about 4.15 s fixed per
arm move plus the motion, as the robot service journal showed. No device is contacted.
"""

import math

from mg400 import suction
from mg400.sim.model import Controller

from . import plan
from .stop import Stop

MOVE_FIXED_S = 4.15
MM_PER_S_PER_SPEED = 4.5
STATE_S = 0.25
STAGE_FIXED_S = 2.0


def ok(**extra):
    return {"ok": True, **extra}


class SimBench:
    simulated = True

    def __init__(self, cfg, *, pose=None, stage=None, echo=None):
        self.cfg = cfg
        self.controller = Controller()
        self.controller.pose = tuple(pose or cfg.look)
        self.controller.update(mode=4)  # disabled
        self.stage = dict(stage or {"bottom": 2.3916, "top": 2.0168, "insert": 0.0})
        self.furnace_state = {"connected": True, "pv_c": 22.0}
        self.clock = 0.0
        self.moves, self.stage_moves, self.calls = [], [], []
        self.echo = echo or (lambda text: None)
        self.holders = {}
        self.sealed = False
        self.trench_chip = None  # set by SimTrench: flange box (x0, y0, x1, y1) over a trench chip
        self.refuse = None  # callable(start, target) -> message: simulated twin refusal
        self.alarm_on = None  # callable(target) -> True: the controller raises an alarm there
        self.tray_chips = []  # [{"xy", "size", "yaw_deg"}], kept by SimTray
        self.tray_held = None  # (chip, flange - chip offset) while a tray chip is on the cup
        self.tray_seal_mm = 1.0  # the cup seals on a tray chip within this distance
        self.seal_trench_z = 13.05
        self.gauge_trace = []  # gauge reads while sealed, one per read; the last one stays
        self.gauge_fn = None  # callable(seconds since the seal) -> gauge while sealed
        self.seal_t = 0.0
        self.collision_level = None
        self.last_reply = None

    # ---- plumbing
    def now(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += seconds

    def _log(self, *args):
        self.calls.append(list(args))
        self.echo("> labctl " + " ".join(str(a) for a in args))

    # ---- robot
    @property
    def pose(self):
        return list(self.controller.pose)

    def _joints(self):
        x, y, _, r = self.controller.pose
        j1 = math.degrees(math.atan2(y, x))
        return [j1, 20.0, 20.0, r - j1]

    def state(self):
        self.clock += STATE_S
        sample = self.controller.sample
        alarm = sample.error_status or sample.mode == 9
        return {
            "actual": self.pose,
            "joints": self._joints(),
            "enabled": sample.mode in (5, 7),
            "alarms": [{"id": -2}] if alarm else None,
            "robot_error": alarm,
            "stop_unconfirmed": False,
            "lease": {"holder": self.holders.get("robot")},
            "vacuum": suction.decode_state(sample.digital_outputs, sample.digital_inputs),
            "pressure": {"gauge_hpa": self._gauge()},
            "connected": True,
        }

    def robot(self, verb):
        self._log("robot", verb)
        self.clock += 0.3
        if verb == "enable":
            self.controller.execute(29999, "EnableRobot()")
        elif verb == "disable":
            self.controller.execute(29999, "DisableRobot()")
        elif verb in ("take", "release"):
            return self.take("robot") if verb == "take" else self.release("robot")
        return ok()

    def take(self, device):
        self.holders[device] = "sim"
        return ok()

    def release(self, device):
        self.holders.pop(device, None)
        return ok()

    def set_collision_level(self, level, controller_src):
        self._log("robot", "release")
        self.collision_level = level
        self.clock += 4.0
        return True, "controller reply: 0,{},SetCollisionLevel(5);"

    def move(self, pose, speed, check=True):
        x, y, z, r = (float(v) for v in pose)
        args = [
            "robot",
            "move",
            f"{x:.3f}",
            f"{y:.3f}",
            f"{z:.3f}",
            f"{r:.3f}",
            "--speed",
            str(speed),
        ]
        self._log(*args, *([] if check else ["--no-collision-check"]))
        start = self.pose
        if check and self.refuse:
            message = self.refuse(start, (x, y, z, r))
            if message:
                return {"ok": False, "outcome": "collision", "error": {"message": message}}
        if self.controller.sample.mode != 5:
            return {"ok": False, "outcome": "refused", "error": {"message": "arm not enabled"}}
        self.controller.execute(30003, f"MovL({x:.6f},{y:.6f},{z:.6f},{r:.6f})")
        dist = math.dist(start[:3], (x, y, z))
        seconds = MOVE_FIXED_S + max(0.3, dist / (MM_PER_S_PER_SPEED * speed))
        self.clock += seconds
        self.moves.append(
            {
                "to": [round(v, 3) for v in (x, y, z, r)],
                "speed": speed,
                "check": check,
                "s": round(seconds, 2),
                "stage": dict(self.stage),
            }
        )
        if self.alarm_on and self.alarm_on((x, y, z, r)):
            self.controller.update(error_status=True, mode=9)
        if speed == 1 and z <= self.seal_trench_z:
            self.dragged = True
        self.last_reply = (self.clock, {"ok": True, "state": self.state()})
        return self.last_reply[1]

    def gauge_after_move(self):
        if self.last_reply and self.clock - self.last_reply[0] < 1.0:
            return self.last_reply[1]["state"]["pressure"]["gauge_hpa"]
        return None

    def vacuum(self, operation):
        self._log("robot", "vacuum", operation)
        for step in suction.STEPS[operation]:
            if step[0] != "wait":
                self.controller.execute(29999, suction.command_text(*step))
        if operation != "suck":
            self.sealed = False
            if self.tray_held is not None:
                chip, (dx, dy) = self.tray_held
                if (
                    self.pose[1] < -150
                ):  # put on the tray; a chip let go in the trench is SimTrench's
                    chip["xy"] = [round(self.pose[0] - dx, 3), round(self.pose[1] - dy, 3)]
                    self.tray_chips.append(chip)
                self.tray_held = None
        return ok()

    def _suck(self):
        return suction.bit(self.controller.sample.digital_outputs, suction.VACUUM_DO)

    def _contact(self):
        x, y, z, _ = self.pose
        if y < -150:
            if z > float(self.cfg.tray["touch_z"]) + 0.01:
                return False
            for chip in self.tray_chips:
                if math.hypot(x - chip["xy"][0], y - chip["xy"][1]) <= self.tray_seal_mm:
                    self.tray_chips.remove(chip)
                    self.tray_held = (chip, (x - chip["xy"][0], y - chip["xy"][1]))
                    return True
            return False
        if self.trench_chip is None:
            return False
        x0, y0, x1, y1 = self.trench_chip
        hit = x0 <= x <= x1 and y0 <= y <= y1 and z <= self.seal_trench_z
        if hit and self.tray_held is None:
            self.tray_held = ({"xy": None, "size": [3.4, 12.9], "yaw_deg": 0.0}, (0.0, 0.0))
        return hit

    def _gauge(self):
        if not self._suck():
            return -18.0
        if self.sealed or self._contact():
            if not self.sealed:
                self.seal_t = self.clock
            self.sealed = True
            if self.gauge_fn is not None:
                return float(self.gauge_fn(self.clock - self.seal_t))
            if self.gauge_trace:
                return self.gauge_trace.pop(0) if len(self.gauge_trace) > 1 else self.gauge_trace[0]
            return -650.0
        return -190.0

    # ---- other devices
    def stage_state(self):
        self.clock += STATE_S
        return dict(self.stage), {"connected": True}

    def stage_goto(self, motor, position, speed=None):
        self._log("stage", "goto", motor, position, "--speed", speed)
        seconds = STAGE_FIXED_S + abs(self.stage[motor] - position) / (speed or 0.25)
        self.clock += seconds
        self.stage_moves.append(
            {"motor": motor, "to": position, "speed": speed, "s": round(seconds, 1)}
        )
        self.stage[motor] = position
        return ok()

    def furnace(self):
        return dict(self.furnace_state)

    def locate_chips(self, camera, touch_z):
        raise NotImplementedError("SimTray locates chips")

    def frame(self, camera="camera5"):
        return None

    def summary(self):
        return {
            "arm_moves": len(self.moves),
            "unchecked_moves": sum(1 for m in self.moves if not m["check"]),
            "stage_moves": len(self.stage_moves),
            "model_time_s": round(self.clock, 1),
        }


class SimTray:
    """Tray chips as a list of {"xy", "size", "yaw_deg"}; a held chip leaves the list."""

    def __init__(self, bench, chips=None, tool_offset=(0.022, 0.185)):
        self.bench = bench
        bench.tray_chips = [
            dict(c)
            for c in (
                chips
                if chips is not None
                else [
                    {"xy": [2.65, -323.88], "size": [3.4, 12.9], "yaw_deg": 21.5},
                    {"xy": [-96.5, -227.7], "size": [4.3, 16.5], "yaw_deg": 0.0},
                ]
            )
        ]
        self.model = {"tool": {"offset_xy_mm": list(tool_offset)}}

    @property
    def chips(self):
        return self.bench.tray_chips

    def locate(self):
        self.bench.sleep(9.0)
        return [dict(c) for c in self.bench.tray_chips]

    def refine(self, chip, image, pose):
        return {"centre": chip["xy"], "size": chip["size"], "yaw_deg": chip["yaw_deg"]}

    def frame(self):
        return None


class SimTrench:
    """Trench camera model: a chip in the trench, the cup and the held chip, from the sim pose."""

    rows = (1230, 1600)

    def __init__(self, bench, cfg, *, chip=None, held_yaw=2.0, yaw_sign=1.0, fail=None):
        self.B, self.cfg = bench, cfg
        self.chip = chip  # {"centre_arm", "length", "width", "box_arm"} or None
        self.held_yaw, self.yaw_sign, self.fail = held_yaw, yaw_sign, set(fail or ())
        self.lip = 4.95
        self.verdict = "ok"
        self.opened = False
        self._sync()

    def _sync(self):
        taught = self.cfg.trench["taught"]
        if self.chip is None:
            self.B.trench_chip = None
            return
        (x0, y0), (x1, y1) = self.chip["box_arm"]
        self.B.trench_chip = (x0 + taught[0], y0 + taught[1], x1 + taught[0], y1 + taught[1])

    def open(self, note):
        self.opened = True

    def close(self):
        self.opened = False

    def capture(self, path):
        return None

    def drift_check(self, note, tag, auto=True):
        if self.verdict == "turned" and not auto:
            raise Stop("CAMERA_TURNED", "sim: camera turned")
        if self.verdict in ("moved", "no_fit"):
            raise Stop(
                "CAMERA_MOVED" if self.verdict == "moved" else "CAMERA_VIEW", "sim: camera moved"
            )
        return None

    def shift(self, previous_path, image):
        return (0.0, -1.0, 0.95)

    def detect(self, image, prefix, shift, ref_ends=None):
        lines = {
            k: {"a": -0.12, "b": 1500.0 + i * 300, "mad_px": 0.5}
            for i, k in enumerate(("outL", "outR"))
        }
        lines.update(
            {
                k: {"a": -0.01, "b": 1270.0 - i * 390, "mad_px": 0.5}
                for i, k in enumerate(("near", "step"))
            }
        )
        return {
            "shift_px": [280, -293],
            "lines_px": lines,
            "corners_px": [[0, 0], [10, 10], [20, 20], [30, 30]],
            "elevation_deg_from_foreshortening": 40.6,
            "chip": dict(self.chip) if self.chip else None,
        }

    def consistent(self, det):
        return None

    def _mapped(self, offset):
        x, y, z, _ = self.B.pose
        t = self.cfg.trench
        return y - t["taught"][1] + offset + (z - t["zw_nominal"]) * t["sy"], x - t["taught"][0]

    def cup(self, path, ref):
        if "cup" in self.fail:
            return None
        y, x = self._mapped(-0.05)
        return {"ok": True, "width_mm": self.lip, "mapped": [x, y]}

    def held_chip(self, path, ref):
        if "held" in self.fail:
            return {"ok": False}
        y, _ = self._mapped(0.0)
        r = self.B.pose[3]
        yaw = self.held_yaw + self.yaw_sign * (r - float(self.cfg.arm["place_r"]))
        return {"ok": True, "rows": 130, "width_mm": 3.7, "yaw_deg": yaw, "mid_y": y}

    def floor_chip_gone(self, path, ref):
        if self.B.sealed:
            self.chip = None
            self._sync()
        return {"gone": self.chip is None}

    def verify(self, path, ref):
        x, y, _, _ = self.B.pose
        taught = self.cfg.trench["taught"]
        centre = [round(x - taught[0], 3), round(y - taught[1], 3)]
        self.chip = {
            "centre_arm": centre,
            "length": 12.9,
            "width": 3.4,
            "box_arm": [[centre[0] - 6.45, centre[1] - 1.7], [centre[0] + 6.45, centre[1] + 1.7]],
        }
        self._sync()
        cx, cy = self.cfg.trench["centre"]
        return {
            "centre_arm": centre,
            "length": 12.9,
            "width": 3.4,
            "yaw_to_arm_x_deg": 0.4,
            "offset_from_trench_centre": [round(centre[0] - cx, 3), round(centre[1] - cy, 3)],
        }

    def register(self, frames, pose):
        self.B.sleep(4.1)
        return {"ok": True, "centre": list(self.cfg.trench["centre"]), "axis_deg": -0.44}


def trench_chip(cfg, dx=1.0, dy=-0.4, length=12.9, width=3.4):
    """A chip in the trench, dx/dy from the trench centre."""
    cx, cy = cfg.trench["centre"]
    x, y = cx + dx, cy + dy
    return {
        "centre_arm": [x, y],
        "length": length,
        "width": width,
        "box_arm": [[x - length / 2, y - width / 2], [x + length / 2, y + width / 2]],
    }


def joint_guard_problems(bench, path=None):
    """Joint-guard check (no obstacles) of every checked move of a simulated run, as the
    service's twin check does first. Return [(move index, problem)]."""
    from orchestrator import collision

    problems, start = [], None
    for index, move in enumerate(bench.moves):
        if start is not None and move["check"]:
            try:
                problem = collision.check(start, move["to"], path=path, obstacles=False)
            except collision.Unavailable as error:
                return [(None, {"unavailable": str(error)})]
            if problem:
                problems.append((index, problem))
        start = move["to"]
    return problems


__all__ = ["SimBench", "SimTray", "SimTrench", "trench_chip", "joint_guard_problems", "plan"]
