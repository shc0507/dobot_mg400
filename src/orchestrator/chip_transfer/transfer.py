"""One-call chip transfer between the tray and the crucible trench.

to_crucible: tray look, pick with the wrist camera, carry to PARK while the stage goes out,
trench camera reference, wrist registration when the crucible moved, approach, held-chip yaw
and Y servo, release, verify, back to PARK, stage in, home to the tray look pose.

to_tray: PARK with the stage out, trench reference; a chip that is not ours goes to the tray
first; cup servo over the chip, stepped descent with suction until the seal, lift, back to
PARK, stage in, drop on a free tray place.

Rules kept in every run: collision level 5 before the first move of the work, the twin check
of `labctl robot move` on every move except the vertical legs inside the trench and tray
zones, the speed cap, no enable/disable switching while the work goes on (``finish`` ends
it), and no stop on the J4 angle while the cup is empty.
"""

import contextlib
import json
import math
import os
import threading
import time
from pathlib import Path

from . import plan
from .stop import Stop, refuse


class J4Mismatch(Exception):
    """The robot service refused a move because the dashboard and feedback J4 disagree."""


# ---------------------------------------------------------------- persistent state
class StateStore:
    """The chip record between runs: where our chip is, foreign chips, trench references."""

    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        if self.path.exists():
            return json.loads(self.path.read_text())
        return {"chip_at": "unknown", "chip": {}}

    def save(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1, default=float))
        os.replace(tmp, self.path)


class MemoryStore(StateStore):
    def __init__(self, state=None):
        self.state = state or {"chip_at": "unknown", "chip": {}}

    def load(self):
        return json.loads(json.dumps(self.state))

    def save(self, state):
        self.state = json.loads(json.dumps(state, default=float))


# ---------------------------------------------------------------- options
class Options:
    """Per-run choices. Defaults follow config; the flags of the entrypoint change them."""

    def __init__(self, cfg, **kw):
        t = cfg.trench
        self.chip = kw.get("chip")  # (x, y) of the tray chip the owner names
        self.trench_chip = kw.get("trench_chip")  # owner: "ours" | "foreign"
        self.foreign_owner = kw.get("foreign_owner", "unknown")
        self.finish = bool(kw.get("finish", False))
        self.y_bias = float(kw.get("y_bias", t["y_bias"]))
        self.release_z = float(kw.get("release_z", t["release_z"]))
        self.always_register = bool(kw.get("always_register", False))
        self.auto_camcal = bool(kw.get("auto_camcal", True))
        self.thin_drag = bool(kw.get("thin_drag", True))
        self.foreign_removal = bool(kw.get("foreign_removal", True))
        self.back_to_tray = bool(kw.get("back_to_tray", False))
        self.force = bool(kw.get("force", False))
        if abs(self.y_bias) > 0.5:
            raise refuse("ARGS", "y-bias over 0.5 mm")
        if not float(cfg.arm["z_min"]) <= self.release_z <= float(t["servo_z"]):
            raise refuse(
                "ARGS", f"release Z {self.release_z} outside {cfg.arm['z_min']}..{t['servo_z']}"
            )


# ---------------------------------------------------------------- run
class Transfer:
    def __init__(self, cfg, bench, tray, trench, store, out_dir, options, echo=print):
        self.cfg, self.B, self.tray, self.T = cfg, bench, tray, trench
        self.store, self.out, self.o, self.echo = store, Path(out_dir), options, echo
        self.out.mkdir(parents=True, exist_ok=True)
        self.st = store.load()
        self.log = {"steps": []}
        self.timing = {}
        self.took = set()
        self.held = False
        self.putting_back = False
        self.hold = {}  # this hold: window medians, level, failing; reset at each new hold
        self.foreign = None
        self.dragged = False
        self.at_mid = None
        self.last_target = None
        self.level_set = False
        self.camera_open = False
        self.stage_abort = threading.Event()  # set when the arm route fails: no further stage move
        self.t0 = bench.now()
        self.lock = threading.Lock()

    # ---- record
    def note(self, text, **extra):
        with self.lock:
            self.log["steps"].append({"t": round(self.B.now(), 2), "what": text, **extra})
            (self.out / "log.json").write_text(json.dumps(self.log, indent=1, default=str))
        self.echo(text + (" " + json.dumps(extra, default=str)[:300] if extra else ""))

    def save(self):
        self.store.save(self.st)

    @contextlib.contextmanager
    def phase(self, name):
        t = self.B.now()
        run = self.st.setdefault("run", {})
        run["out"] = str(self.out)
        if name != "resume":  # a resume keeps the phase it continues
            run["phase"] = name
        self.save()
        self.note(f"-- {name}")
        try:
            yield
        finally:
            self.timing[name] = round(self.timing.get(name, 0) + self.B.now() - t, 1)

    def chip_at(self, where, **info):
        if self.foreign is not None:  # another chip on the cup: our record stays as it is
            self.foreign.update(info, at=where)
            self.st["foreign_at"], self.st["foreign_held"] = where, dict(self.foreign)
            if where == "tray":
                self.st.setdefault("foreign_chips", []).append(dict(self.foreign))
                self.st.pop("foreign_at", None)
                self.st.pop("foreign_held", None)
                self.foreign = None
            self.save()
            self.note("foreign chip at", where=where, **info)
            return
        self.st["chip_at"] = where
        self.st.setdefault("chip", {}).update(info)
        self.save()
        self.note("chip at", where=where, **info)

    # ---- arm
    def mv(self, pose, speed, check=True):
        pose = tuple(round(float(v), 3) for v in pose)
        if self.last_target == pose:  # the last move of this run reached it already
            return
        if self.weak_hold():
            speed = min(speed, int(self.cfg.vacuum["weak_speed"]))
        plan.check_target(pose, speed, check, self.cfg)
        try:
            self._move(pose, speed, check)
        except J4Mismatch as error:
            if plan.pose_class(self.pose(), self.cfg) != "park":
                raise Stop(
                    "J4_MISMATCH", f"move refused (J4 dashboard/feedback) away from PARK: {error}"
                )
            self.note("J4 dashboard/feedback mismatch at PARK: fixpark, then the move again")
            self.fixpark()
            self._move(pose, speed, check)

    def _move(self, pose, speed, check):
        self.last_target = None
        reply = self.B.move(pose, speed, check)
        if not reply.get("ok"):
            msg = (reply.get("error") or {}).get("message") or reply.get("raw") or str(reply)
            if "disagree" in str(msg):
                raise J4Mismatch(msg)
            if reply.get("outcome") == "collision" or "collision" in str(msg).lower()[:40]:
                raise Stop("TWIN_REFUSED", f"move to {pose}: {msg}")
            raise Stop("MOVE_FAILED", f"move to {pose}: {reply.get('outcome')} {msg}")
        st = reply.get("state") or {}
        if st.get("alarms") or st.get("robot_error"):
            raise Stop("ALARM", f"alarm after the move: {st.get('alarms')}")
        self.last_target = pose

    def pose(self):
        return list(self.B.state()["actual"])

    def gauge(self, count=1):
        reads = []
        for _ in range(40):
            value = (self.B.state().get("pressure") or {}).get("gauge_hpa")
            if value is not None:
                reads.append(value)
            if len(reads) == count:
                return reads
        raise Stop("NO_PRESSURE", "no line pressure reading")

    def gauge_after_move(self):
        value = self.B.gauge_after_move()
        return [value] if value is not None else self.gauge(1)

    def suction(self, on):
        reply = self.B.vacuum("suck" if on else "off")
        if not reply.get("ok"):
            raise Stop("VACUUM", f"vacuum command failed: {reply.get('error') or reply.get('raw')}")

    def hold_window(self, first=None):
        """About 1 s of gauge reads with their times; first: a read already taken."""
        reads, times = [], []
        if first is not None:
            reads.append(first)
            times.append(self.B.now())
        while len(reads) < int(self.cfg.vacuum["hold_reads"]):
            reads += self.gauge(1)
            times.append(self.B.now())
        return reads, times

    def new_hold(self):
        self.held = True
        self.hold = {"medians": [], "level": None, "checks": 0}

    def weak_hold(self):
        """A held chip that is not judged sealed: legs at weak_speed, no stage overlap."""
        return self.held and self.hold.get("level") != "sealed"

    def hold_check(self, where, first=None, put=None, window=None):
        """Judge the hold by its stability over a window and the floor.

        Sealed or weak: carry on (weak at weak_speed). Lost: stop with HOLD_LOST. Falling or
        noisy: put = (text, fn) puts the chip at the nearest safe place, then HOLD_FAILING;
        without put, the goal is the nearest safe place and the carry goes on at weak_speed.
        window: (reads, times) already taken, in place of a new window."""
        reads, times = window or self.hold_window(first)
        h = self.hold
        cls, info = plan.hold_class(reads, times, h.get("medians"), self.cfg)
        self.note("hold", where=where, cls=cls, **info)
        h["checks"] = h.get("checks", 0) + 1
        h.setdefault("medians", []).append(info["median"])
        if cls in ("sealed", "weak"):
            if h.get("level") != "failing":
                h["level"] = cls
            h.setdefault("first", {"where": where, "level": cls, "median": info["median"]})
            h["last"] = {"where": where, "level": cls, "median": info["median"]}
            return reads
        if cls == "lost":
            raise Stop("HOLD_LOST", f"hold lost {where}: {info['reads']} over the floor")
        h["level"] = "failing"
        h["failing"] = {"where": where, "class": cls, **info}
        if put is None:
            self.note("hold failing: on to the goal, the nearest safe place", where=where)
            return reads
        text, fn = put
        fn()
        raise Stop("HOLD_FAILING", f"hold {cls} {where}: {info['reads']}; {text}")

    def hold_report(self):
        """Hold of this run for the summary: level, first and last judged window, failing."""
        h = self.hold
        if not h:
            return None
        return {k: h[k] for k in ("level", "first", "last", "failing", "checks") if k in h}

    def free_air(self, reads):
        """True when every read is over the free-air limit: nothing is on the cup."""
        return min(reads) > float(self.cfg.vacuum["free_air_min_hpa"])

    def present(self, reads):
        """True when every read is under the hold floor: a chip is on the cup, weak or sealed."""
        return max(reads) < float(self.cfg.vacuum["hold_floor_hpa"])

    def on_cup_record(self):
        """The chip record puts a chip (ours or another) on the cup."""
        return "cup" in (self.st.get("chip_at"), self.st.get("foreign_at"))

    def vent(self):
        """Wait for free air after suction off. No air pulse at the crucible."""
        v = self.cfg.vacuum
        steps = int(float(v["vent_timeout_s"]) / 0.2)
        for count in range(steps):
            self.B.sleep(0.2)
            if self.gauge(1)[0] > float(v["vented_hpa"]):
                self.B.sleep(0.4)
                return round(0.2 * (count + 1), 1)
        raise Stop("NO_VENT", f"the cup keeps its vacuum {v['vent_timeout_s']} s after suction off")

    def level5_once(self):
        """Collision level 5 before the first move of the work. The level stays set while the arm
        stays enabled from the last run of the same work, so it is not set again then."""
        if self.level_set:
            return
        s = self.B.state()
        if self.st.get("kept_enabled") and s.get("enabled") and not s.get("alarms"):
            self.note("collision level kept from the earlier run (arm still enabled)")
            return
        level = int(self.cfg.arm["collision_level"])
        ok, text = self.B.set_collision_level(
            level, self.cfg.paths.get("controller_src", "/opt/mg400/src")
        )
        self.took.add("robot")
        self.note("collision level", level=level, ok=ok, reply=text[-200:])
        if not ok:
            raise Stop("LEVEL5", f"SetCollisionLevel({level}) not confirmed: {text[-200:]}")
        self.level_set = True
        self.B.robot("disable")  # J4 settles on its cable after the release
        self.B.sleep(2.0)

    def take_enable(self):
        reply = self.B.take("robot")
        if not reply.get("ok"):
            raise Stop("ROBOT_LEASE", f"cannot take the robot: {str(reply)[:300]}")
        self.took.add("robot")
        self.B.sleep(1.0)
        s = self.B.state()
        if s.get("alarms"):
            raise Stop("ALARM", f"alarm {s['alarms']}")
        if not s.get("enabled"):
            if not self.B.robot("enable").get("ok"):
                raise Stop("ENABLE", "cannot enable the arm")
            self.B.sleep(1.5)
        self.last_target = None
        return self.B.state()

    def fixpark(self):
        self.B.robot("disable")
        self.B.sleep(2.0)
        s = self.take_enable()
        if plan.pose_class(s["actual"], self.cfg) != "park":
            raise Stop("FIXPARK", f"arm not at PARK after the enable: {s['actual']}")

    def end_arm(self):
        """The arm stays enabled and held while the work goes on; finish ends it once."""
        if self.o.finish:
            self.B.robot("disable")
            self.st.pop("kept_enabled", None)
        else:
            self.st["kept_enabled"] = True
            self.note("arm kept enabled and held; end the work with the finish command")
        self.save()

    # ---- stage
    def stage_pos(self):
        return self.B.stage_state()[0]

    def stage_is_out(self, pos=None):
        pos = pos or self.stage_pos()
        tol = float(self.cfg.stage["tolerance"])
        ok = all(abs(pos[m] - p) < tol for m, p in self.cfg.stage["out"])
        return ok and pos["insert"] <= float(self.cfg.stage["insert_max"]), pos

    def stage_is_in(self, pos=None):
        pos = pos or self.stage_pos()
        s = self.cfg.stage
        return pos["bottom"] > float(s["in_bottom_min"]) and pos["insert"] <= float(
            s["insert_max"]
        ), pos

    def stage_seq(self, seq):
        if "stage" not in self.took:
            reply = self.B.take("stage")
            if not reply.get("ok"):
                raise Stop("STAGE_LEASE", f"cannot take the stage: {str(reply)[:300]}")
            self.took.add("stage")
        s = self.cfg.stage
        speed = float(s["trench_speed"] if self.st.get("chip_at") == "trench" else s["speed"])
        for motor, position in seq:
            if self.stage_abort.is_set():
                raise Stop("STAGE_ABORTED", "the arm route stopped: no further stage move")
            for _ in range(6):
                if self.B.stage_goto(motor, position, speed).get("ok"):
                    break
                self.note("stage goto not ok, retry", motor=motor)
                self.B.sleep(2.0)
            else:
                raise Stop("STAGE", f"stage {motor} -> {position} failed 6 times")
            self.B.sleep(float(s["pause_s"]))
        pos = self.stage_pos()
        self.note("stage", seq=seq, pos=pos)
        return pos

    def _background(self, work):
        box = {}

        def run():
            try:
                work()
            except BaseException as error:  # noqa: BLE001 - re-raised in join()
                box["error"] = error

        thread = threading.Thread(target=run, daemon=True)
        thread.start()

        def join():
            thread.join()
            if "error" in box:
                raise box["error"]

        return join

    def stage_out_with_route(self, route):
        """Stage out around the arm route to PARK. With overlap, bottom stays at or over
        route_clear_bottom while the arm is on the tray side of the route."""
        s = self.cfg.stage
        clear = float(s["route_clear_bottom"])
        out = dict(s["out"])
        ok, _ = self.stage_is_out()
        if ok:
            self.note("stage already out: bottom to the route-clear position first", bottom=clear)
            self.stage_seq([("bottom", clear)])
        if s.get("overlap") and not self.weak_hold():
            self.at_mid = threading.Event()

            def seq():
                self.stage_seq([("bottom", max(clear, out["bottom"])), ("top", out["top"])])
                self.at_mid.wait(120)
                self.stage_seq([("bottom", out["bottom"])])

            self._route_with_stage(route, self._background(seq))
        else:
            route()
            self.stage_seq(s["out"])
        ok, pos = self.stage_is_out()
        if not ok:
            raise Stop("STAGE_NOT_OUT", f"stage not out after the moves: {pos}")

    def _route_with_stage(self, route, join):
        """Run the arm route while the stage thread runs. When the route stops, the stage
        makes no further move after its current one."""
        try:
            route()
        except BaseException:
            self.stage_abort.set()
            if self.at_mid is not None:
                self.at_mid.set()
            with contextlib.suppress(BaseException):
                join()
            raise
        if self.at_mid is not None:
            self.at_mid.set()
        join()

    def stage_in_then_route(self, route):
        s = self.cfg.stage
        clear = float(s["route_clear_bottom"])
        top_in = dict(s["in"])["top"]
        if s.get("overlap") and not self.weak_hold():
            join = self._background(lambda: self.stage_seq(s["in"]))
            end = self.B.now() + 90.0
            while True:
                pos = self.stage_pos()
                if abs(pos["top"] - top_in) < float(s["tolerance"]) and pos["bottom"] >= clear:
                    break
                if self.B.now() > end:
                    self.stage_abort.set()
                    raise Stop(
                        "STAGE_STALL", f"stage not route-clear after 90 s: {pos}; arm at PARK"
                    )
                self.B.sleep(0.3)
            self._route_with_stage(route, join)
        else:
            self.stage_seq(s["in"])
            route()
        ok, pos = self.stage_is_in()
        if not ok:
            raise Stop("STAGE_NOT_IN", f"stage not in after the moves: {pos}")

    # ---- routes
    def _mid(self):
        if self.at_mid is not None:
            self.at_mid.set()

    def look_to_park(self):
        """Empty cup: tray look pose -> PARK at place_r."""
        x, y, _, r = self.pose()
        tz, park, r0 = self.cfg.travel_z, self.cfg.park, float(self.cfg.arm["place_r"])
        side = self.cfg.tray["side"]
        self.mv((x, y, tz, r), 15)
        self.mv((side[0], side[1], tz, r), 15)
        for px, py in self.cfg.route["tray_to_park"]:
            self.mv((px, py, tz, 0.0), 20)
            self._mid()
        self.mv((*park, tz, 0.0), 20)
        self.mv((*park, tz, r0), 15)

    def carry_to_park(self, at, r_pick):
        """Chip held at the tray hover -> PARK, hold check on each leg."""
        rt, tz = self.cfg.route, self.cfg.travel_z
        r0 = float(self.cfg.arm["place_r"])
        for leg in plan.carry_out(at, r_pick, self.cfg):
            self.mv(leg, 15)
        legs = rt["tray_to_park"]
        for i, (px, py) in enumerate(legs):
            r = r_pick + (r0 - r_pick) * (i + 1) / (len(legs) + 1)
            self.mv((px, py, tz, r), 15)
            self.hold_check("on the route", self.gauge_after_move()[0])
            self._mid()
        self.mv((*self.cfg.park, tz, r0), 15)
        self.hold_check("at PARK")

    def park_to_look(self, speed=15, held=False):
        """PARK -> tray look pose; with held, a hold check on each route leg."""
        tz, side, look = self.cfg.travel_z, self.cfg.tray["side"], self.cfg.look
        side_r = float(self.cfg.tray["side_r"])
        self.mv((*self.cfg.park, tz, 0.0), min(speed, 10) if held else speed)
        for px, py in reversed(self.cfg.route["tray_to_park"]):
            self.mv((px, py, tz, 0.0), 10 if held else 20)
            if held:
                self.hold_check("on the route", self.gauge_after_move()[0])
        self.mv((side[0], side[1], tz, side_r), 10 if held else 15)
        self.mv((side[0], side[1], look[2], side_r), 10 if held else 15)  # up first: J2/J3 guard
        self.mv(look, 10 if held else 15)

    def to_trench(self, goal, low_z, r=None):
        """PARK -> over the goal (twin-checked), then the unchecked vertical legs to low_z."""
        cfg = self.cfg
        r = float(cfg.arm["place_r"]) if r is None else r
        for w in cfg.approach_in:
            self.mv(w.pose(cfg.park, goal, r), w.speed)
        if self.held and not self.putting_back:
            self.hold_check("above the target", self.gauge_after_move()[0])
        for z, speed in cfg.approach_low:
            if z <= low_z:
                break
            self.mv((*goal, z, r), speed, check=False)
        self.mv((*goal, low_z, r), cfg.low_last_speed, check=False)

    def trench_to_park(self, xy, r):
        cfg = self.cfg
        self.mv((*xy, float(cfg.trench["checked_low"]), r), 3, check=False)
        for w in cfg.approach_out:
            self.mv(w.pose(cfg.park, xy, r), w.speed)

    # ---- trench camera reference and registration
    def reference(self, tag):
        """Trench camera frame with the arm at PARK and the stage out. Returns (det, reg_needed)."""
        t = self.cfg.trench
        path = self.out / f"t_{tag}.jpg"
        self.T.capture(path)
        image = self.T.drift_check(self.note, tag, self.o.auto_camcal)
        prev = self.st.get("last_ref")
        if prev:
            dx, dy, score = self.T.shift(prev["path"], image)
            self.note("crucible shift against the last reference", px=[dx, dy], score=score)
            if score < float(t["match_min"]) or max(abs(dx), abs(dy)) > float(t["bump_limit_px"]):
                raise Stop(
                    "CAMERA_BUMPED", f"trench not found near the last reference: {dx, dy, score}"
                )
            shift = (prev["det"]["shift_px"][0] + dx, prev["det"]["shift_px"][1] + dy)
            lines = prev["det"]["lines_px"]
            ref_ends = None
            if all(k in lines for k in ("near", "step")):
                ref_ends = {
                    k: {**lines[k], "b": lines[k]["b"] + dy - lines[k]["a"] * dx}
                    for k in ("near", "step")
                }
            det = self.T.detect(image, str(self.out / f"t_{tag}"), shift, ref_ends=ref_ends)
            ym = 0.5 * (self.T.rows[0] + self.T.rows[1]) + shift[1]
            walls = max(
                abs(
                    (det["lines_px"][k]["a"] - lines[k]["a"]) * ym
                    + det["lines_px"][k]["b"]
                    - lines[k]["b"]
                    - dx
                )
                for k in ("outL", "outR")
            )
            self.note("outer walls against the last reference", px=round(float(walls), 2))
            if walls > float(t["wall_px"]):
                raise Stop(
                    "CAMERA_BUMPED", f"outer walls moved {walls:.1f} px against the last reference"
                )
        else:
            det = self.T.detect(image, str(self.out / f"t_{tag}"), "auto")
        lines = det["lines_px"]
        lo, hi = t["elevation"]
        if max(lines[k]["mad_px"] for k in ("outL", "outR")) > float(t["mad_max_px"]) or not (
            lo < det["elevation_deg_from_foreshortening"] < hi
        ):
            raise Stop("TRENCH_DETECT", f"trench detection not reliable at {tag}")
        consistent = self.T.consistent(det)
        if consistent is not None and not consistent[0]:
            raise Stop(
                "TRENCH_DETECT", f"trench at {tag} differs from the base geometry: {consistent[1]}"
            )
        reg_needed = True
        reg = self.st.get("trench_reg")
        if reg and reg.get("ref_det"):
            corners = [
                abs(a - b)
                for pa, pb in zip(det["corners_px"][1:3], reg["ref_det"]["corners_px"][1:3])
                for a, b in zip(pa, pb)
            ]
            reg_needed = max(corners) > float(t["registration_reuse_px"])
            self.note(
                "registration reuse check", near_corners_px=max(corners), reuse=not reg_needed
            )
        self.st["last_ref"] = {"path": str(path), "det": det}
        self.save()
        return det, reg_needed

    def registration(self, det, reg_needed, tag):
        """Wrist registration of the trench at the registration pose when needed. Ends at PARK."""
        if not reg_needed and not self.o.always_register:
            return self.st["trench_reg"]
        cfg = self.cfg
        self.mv(cfg.registration_pose, 15)
        self.B.sleep(0.5)
        frames = []
        for _ in range(8):
            frames.append(self.tray.frame())
            self.B.sleep(0.3)
        result = self.T.register(frames, self.pose())
        self.mv((*cfg.park, cfg.travel_z, float(cfg.arm["place_r"])), 15)
        if not result.get("ok"):
            raise Stop("REGISTRATION", f"wrist registration failed: {result.get('notes')}")
        self.st["trench_reg"] = {
            "centre": result["centre"],
            "axis_deg": result["axis_deg"],
            "ref_det": det,
            "t": time.time(),
            "out": str(self.out),
        }
        self.save()
        self.note("registered", centre=result["centre"], axis=result["axis_deg"])
        return self.st["trench_reg"]

    # ---- tray
    def locate(self):
        """Tray chips from the vision service; takes the vision lease the first time."""
        if "vision" not in self.took:
            reply = self.B.take("vision")
            if not reply.get("ok"):
                raise Stop("VISION_LEASE", f"cannot take the vision lease: {str(reply)[:300]}")
            self.took.add("vision")
        return self.tray.locate()

    def touch(self, at, r):
        """Cup down to the chip top, suction on, step down only while the cup has free air."""
        t, v = self.cfg.tray, self.cfg.vacuum
        z = float(t["touch_z"])
        self.mv((*at, z, r), 8, check=False)
        self.suction(True)
        self.B.sleep(0.7)
        vacuum = self.gauge(1)[0]
        while vacuum > float(v["no_contact_hpa"]) and z > float(t["touch_low_z"]) + 1e-6:
            z = max(z - float(t["touch_step"]), float(t["touch_low_z"]))
            self.mv((*at, z, r), 3, check=False)
            self.B.sleep(0.5)
            vacuum = self.gauge(1)[0]
        return float(vacuum), z

    def touch_scan(self, at0, r, yaw):
        t, v = self.cfg.tray, self.cfg.vacuum
        n = (-math.sin(math.radians(yaw)), math.cos(math.radians(yaw)))
        tries = []
        for offset in (0.0, *t["scan"]):
            at = (round(at0[0] + offset * n[0], 3), round(at0[1] + offset * n[1], 3))
            vacuum, z = self.touch(at, r)
            tries.append([offset, round(vacuum, 1), z])
            if vacuum < float(v["seal_hpa"]):
                return at, vacuum, tries
            self.suction(False)
            self.vent()
            self.mv((*at, float(t["near_z"]), r), 10, check=False)
        self.mv((*at, float(t["hover_z"]), r), 10, check=False)
        raise Stop("NO_SEAL_TRAY", f"no seal on the tray chip: {tries}; arm at the hover")

    def guard(self, start, target):
        """Joint-guard problem of the straight move start -> target (no obstacles), or None.

        The same check as the first part of the twin check of ``labctl robot move``.
        """
        from orchestrator import collision

        try:
            return collision.check(
                start, target, path=self.cfg.paths.get("collision_world") or None, obstacles=False
            )
        except collision.Unavailable as error:
            raise Stop("PATH_CHECK", f"the joint-guard check cannot run: {error}") from error

    def approach(self, candidates, start):
        """The first (chip, goal, r, after) whose pick path keeps the joint guards.

        Return (chip, goal, r, approach legs). Chips whose path fails are skipped and noted.
        Stop with NO_PATH when no chip passes.
        """
        skipped = []
        for chip, goal, r, after in candidates:
            legs, problems = plan.approach_legs(start, goal, r, self.cfg, self.guard, after)
            if legs:
                if skipped:
                    self.note("chips skipped: the pick path breaks a joint guard", skipped=skipped)
                return chip, goal, r, legs
            skipped.append({"chip": list(chip["xy"]), "problem": problems[0]})
        raise Stop(
            "NO_PATH",
            f"no tray chip has a pick path that keeps the MG400 joint guards: {skipped}; "
            "arm at the tray look pose",
        )

    def tray_pick(self):
        """Tray look, choose, touch with the across scan, lift, hold check. Ends at the hover."""
        cfg = self.cfg
        hover = float(cfg.tray["hover_z"])
        self.mv(cfg.look, 10)
        self.B.sleep(0.5)
        chips = self.locate()
        image, pose = self.tray.frame(), self.pose()
        self.note("chips", chips=[{"xy": c["xy"], "size": c["size"]} for c in chips])
        foreign = [f["tray_xy"] for f in self.st.get("foreign_chips", []) if f.get("tray_xy")]
        fitted = []
        for chip in chips:
            f = self.tray.refine(chip, image, pose)
            if f:
                fitted.append(
                    {**chip, "xy": f["centre"], "size": f["size"], "yaw_deg": f["yaw_deg"]}
                )
        axis = (self.st.get("trench_reg") or {}).get("axis_deg", 0.0)
        candidates = []
        for chip in plan.tray_chip_order(fitted, cfg, self.o.chip, foreign):
            r = round(plan.pick_r(chip["xy"], chip["yaw_deg"], axis, float(cfg.arm["place_r"])), 2)
            offset = self.tray.model["tool"]["offset_xy_mm"]
            goal = plan.flange_for(chip["xy"], r, pose[3], offset)
            candidates.append((chip, goal, r, plan.carry_out(goal, r, cfg)))
        chip, goal, r_pick, legs = self.approach(candidates, pose)
        centre, yaw = tuple(chip["xy"]), chip["yaw_deg"]
        self.note("chosen", centre=centre, size=chip["size"], yaw=yaw, r_pick=r_pick, goal=goal)
        record = {"size": chip["size"], "tray_xy": list(centre), "yaw_tray": yaw}
        if self.foreign is not None:
            self.foreign.update(record)
        else:
            self.st["chip"] = record
        for leg in legs:
            self.mv(leg, 15)
        at, vacuum, tries = self.touch_scan(goal, r_pick, yaw)
        self.note("touch", tries=tries, at=at)
        if vacuum > float(cfg.vacuum["hold_hpa"]):
            self.suction(False)
            self.vent()
            self.mv((*at, hover, r_pick), 10, check=False)
            raise Stop(
                "WEAK_HOLD", f"weak hold {vacuum} on the tray chip; suction off, arm at the hover"
            )
        self.new_hold()
        self.chip_at("cup")
        self.mv((*at, hover, r_pick), 10, check=False)
        self.B.sleep(0.3)
        put = (
            "chip put back on the tray, arm at the look pose",
            lambda: self.put_back_on_tray(at, r_pick, centre),
        )
        self.hold_check("after the lift", put=put)
        return at, r_pick

    def put_back_on_tray(self, at, r, centre):
        """Failing hold at the tray hover: the chip back where it was picked, arm to look."""
        cfg, t = self.cfg, self.cfg.tray
        release, hover = float(t["release_z"]), float(t["hover_z"])
        self.mv((*at, release + 1.0, r), 5, check=False)
        self.mv((*at, release, r), 2, check=False)
        self.suction(False)
        vent_s = self.vent()
        self.held = False
        self.chip_at("tray", tray_xy=list(centre), vent_s=vent_s)
        self.mv((*at, hover, r), 5, check=False)
        self.mv((*at, float(t["clear_z"]), r), 10)
        self.mv((cfg.look[0], cfg.look[1], float(t["clear_z"]), cfg.look[3]), 10)
        self.mv(cfg.look, 10)

    def put_back_in_trench(self, goal, r0, from_park):
        """Failing hold after a trench pick: the chip back in the trench where the cup took it,
        suction off, arm to PARK. The stage stays out."""
        if from_park:
            self.putting_back = True
            try:
                self.to_trench(goal, float(self.cfg.trench["lift_z"]), r0)
            finally:
                self.putting_back = False
        self.mv((*goal, self.o.release_z, r0), int(self.cfg.low_last_speed), check=False)
        self.suction(False)
        vent_s = self.vent()
        self.held = False
        self.chip_at("trench", put_back=list(goal), vent_s=vent_s)
        self.trench_to_park(goal, r0)

    def drop_on_tray(self):
        """Chip held at the tray look pose: free place, release, back to the look pose."""
        cfg, t = self.cfg, self.cfg.tray
        look, clear, hover = cfg.look, float(t["clear_z"]), float(t["hover_z"])
        release = float(t["release_z"])
        self.B.sleep(0.5)
        chips = self.locate()
        place = plan.drop_place(chips, cfg)
        r = look[3]
        self.note("drop place", place=place)
        self.mv((look[0], look[1], clear, r), 10)
        self.mv((*place, clear, r), 10)
        self.mv((*place, hover, r), 8)
        self.mv((*place, release + 1.0, r), 5, check=False)
        self.mv((*place, release, r), 2, check=False)
        self.note("at tray release", gauge=self.gauge(1))
        self.suction(False)
        vent_s = self.vent()
        self.held = False
        self.chip_at("tray", tray_xy=list(place), vent_s=vent_s)
        self.mv((*place, hover, r), 5, check=False)
        self.mv((*place, clear, r), 10)
        self.mv((look[0], look[1], clear, r), 10)
        self.mv(look, 10)
        return {"tray_place": list(place)}

    # ---- trench place
    def held_reading(self, tag, big_yaw_ok=False):
        t = self.cfg.trench
        c = self.T.held_chip(self.out / f"t_{tag}.jpg", self.st["last_ref"])
        self.note("held chip", tag=tag, chip=c)
        if not c or not c.get("ok"):
            raise Stop("HELD_READING", f"held chip not measured at {tag}; chip held", resume=True)
        yaw_max, turn_max = float(t["yaw_max"]), float(t["yaw_turn_max"])
        if (
            big_yaw_ok
            and c["rows"] >= int(t["held_rows_min"])
            and yaw_max < abs(c["yaw_deg"]) <= turn_max
        ):
            return c
        wlo, whi = t["held_width"]
        if (
            c["rows"] < int(t["held_rows_min"])
            or not wlo <= c["width_mm"] <= whi
            or abs(c["yaw_deg"]) > yaw_max
        ):
            raise Stop(
                "HELD_READING", f"held chip not plausible at {tag}: {c}; chip held", resume=True
            )
        return c

    def place_from_hover(self, goal):
        """Held chip over the goal at hover_z: yaw by R, Y servo, release, verify, back to PARK."""
        cfg, t = self.cfg, self.cfg.trench
        hz, r0 = float(t["hover_z"]), float(cfg.arm["place_r"])
        self.mv((*goal, hz, r0), 2, check=False)
        c = self.held_reading("pl_hover", big_yaw_ok=True)
        r, yaw0 = r0, c["yaw_deg"]
        if abs(yaw0) > float(t["yaw_tolerance"]):
            # The sign of R against the image yaw is tried, not assumed.
            for sign in (-1, 1):
                r = round(r0 + sign * yaw0, 2)
                self.mv((*goal, hz, r), 2, check=False)
                try:
                    c = self.held_reading(f"pl_turn{sign:+d}", big_yaw_ok=True)
                except Stop as error:
                    self.note(
                        "turn reading failed, other sign next", sign=sign, error=str(error)[:200]
                    )
                    continue
                if abs(c["yaw_deg"]) < 0.5 * abs(yaw0) + 0.2:
                    if abs(c["yaw_deg"]) > float(t["yaw_max"]):
                        r = round(r + sign * c["yaw_deg"], 2)
                        self.mv((*goal, hz, r), 2, check=False)
                        c = self.held_reading(f"pl_turn{sign:+d}b")
                    break
            else:
                raise Stop(
                    "YAW", f"R turn did not reduce the chip yaw {yaw0:.2f}; chip held", resume=True
                )
        y_cmd, total = goal[1], 0.0
        target = float(t["centre"][1]) + self.o.y_bias
        for it in range(4):
            err = target - plan.true_y(c["mid_y"], hz, cfg)
            self.note("place servo", it=it, err=round(err, 3), y_cmd=y_cmd)
            if abs(err) <= float(t["tolerance"]):
                break
            if it == 3:
                raise Stop(
                    "SERVO",
                    f"chip not within tolerance after 3 corrections ({err:.3f})",
                    resume=True,
                )
            step, total = plan.servo_step(err, total, cfg)
            y_cmd = round(y_cmd + step, 3)
            self.mv((goal[0], y_cmd, hz, r), 2, check=False)
            c = self.held_reading(f"pl_servo{it}")
        held_y = round(plan.true_y(c["mid_y"], hz, cfg) - float(t["centre"][1]), 3)
        return self.release_and_verify((goal[0], y_cmd), r, held_y)

    def after_vent_frame(self):
        """1 trench camera frame after the vent, at a pause of the lift at the hover height.
        Return (fit or None, status). A failed, empty or implausible fit is noted, gives no
        offset, and the place goes on."""
        path = self.out / "t_pl_vent.jpg"
        try:
            self.T.capture(path)
            v = self.T.verify(path, self.st["last_ref"])
        except Exception as error:  # noqa: BLE001 - a record only, never a stop
            self.note("after-vent frame failed", error=str(error)[:200])
            return None, "failed"
        problems = plan.chip_fit_problems(v, self.cfg)
        if problems:
            status = "no chip found" if problems == ["no chip"] else "not valid"
            self.note(f"after-vent frame: {status}", problems=problems, result=v)
            return None, f"{status}: " + "; ".join(problems)
        self.note("after-vent frame", **v)
        return v, "ok"

    def release_and_verify(self, place, r, held_y=None):
        self.mv((*place, self.o.release_z, r), 2, check=False)
        self.B.sleep(0.3)
        self.note("at release", gauge=self.gauge(1))
        self.suction(False)
        vent_s = self.vent()
        self.held = False
        self.note("released", vent_s=vent_s)
        # The lift pauses at the hover height for 1 frame: the cup at the release height
        # hides the chip from the trench camera. Same vertical leg, same speed.
        frame_z = max(float(self.cfg.trench["hover_z"]), self.o.release_z)
        self.mv((*place, frame_z, r), 3, check=False)
        vented, vent_status = self.after_vent_frame()
        self.mv((*place, float(self.cfg.trench["checked_low"]), r), 3, check=False)
        path = self.out / "t_pl_after.jpg"
        self.T.capture(path)
        result = self.T.verify(path, self.st["last_ref"])
        lift_problems = plan.chip_fit_problems(result, self.cfg)
        lifted = None if lift_problems else result
        result = {
            **result,
            **plan.release_shifts(held_y, vented, lifted, self.o.release_z),
            "after_vent_z": frame_z,
            "after_vent_status": vent_status,
            "after_lift_status": "not valid: " + "; ".join(lift_problems)
            if lift_problems
            else "ok",
        }
        self.trench_to_park(place, r)
        self.note("RESULT trench camera", **result)
        self.chip_at(
            "trench",
            result=result,
            place_flange=list(place),
            r=r,
            trench_xy=result.get("centre_arm"),
        )
        return result

    # ---- trench recover
    def cup_reading(self, tag, x, y_cmd, hs):
        """Mean of 2 cup readings. When the reading fails near the last good one, the last
        reading plus the commanded Y change stands in for it."""
        last = self.st.get("cup_last")
        try:
            c = self._cup(tag)
            with contextlib.suppress(Stop):
                c2 = self._cup(tag + "b")
                c = dict(
                    c,
                    mapped=[(c["mapped"][i] + c2["mapped"][i]) / 2 for i in (0, 1)],
                    width_mm=(c["width_mm"] + c2["width_mm"]) / 2,
                )
            if (
                last
                and abs(last["x"] - x) <= 1.0
                and last["hs"] == hs
                and abs(c["width_mm"] - last["lip"]) > 0.25 * last["lip"]
            ):
                raise Stop(
                    "CUP_READING", f"lip width {c['width_mm']:.2f} against {last['lip']:.2f} mm"
                )
        except Stop:
            if (
                not last
                or abs(last["x"] - x) > 1.0
                or last["hs"] != hs
                or abs(y_cmd - last["y_cmd"]) > 0.8
            ):
                raise
            c = {
                "by_command": True,
                "width_mm": last["lip"],
                "mapped": [last["mapped"][0], round(last["mapped"][1] + y_cmd - last["y_cmd"], 4)],
            }
            self.note("cup by command (reading failed)", tag=tag, mapped=c["mapped"])
            return c
        self.st["cup_last"] = {
            "x": x,
            "y_cmd": y_cmd,
            "hs": hs,
            "mapped": c["mapped"],
            "lip": c["width_mm"],
        }
        self.save()
        return c

    def _cup(self, tag):
        c = self.T.cup(self.out / f"t_{tag}.jpg", self.st["last_ref"])
        lo, hi = self.cfg.trench["lip_range"]
        if not c or not c.get("ok") or not lo <= c["width_mm"] <= hi:
            raise Stop("CUP_READING", f"cup not found or not plausible at {tag}: {c}", resume=True)
        return c

    def recover_from_trench(self, det, reg):
        chip = det.get("chip")
        p_servo, hs = plan.recover_plan(chip, reg["centre"], self.cfg)
        self.st["run"].update(
            goal=list(p_servo),
            recover={"hs": hs, "chip": chip["centre_arm"], "width": chip["width"]},
        )
        self.save()
        self.note("recover plan", p_servo=p_servo, hs=hs, chip=chip["centre_arm"])
        self.to_trench(p_servo, hs)
        self.recover_from_hover(p_servo, hs, chip["centre_arm"][1], chip["width"])

    def recover_with_drags(self, det, reg, tag):
        """After a drag without a seal: look again; repeat while the chip nears the centre."""
        t = self.cfg.trench
        cy = float(t["centre"][1])
        for n in range(int(t["drag_max"]) + 1):
            try:
                return self.recover_from_trench(det, reg)
            except Stop as error:
                dragged, self.dragged = self.dragged, False
                if (
                    error.code != "NO_SEAL_TRENCH"
                    or not self.o.thin_drag
                    or n == int(t["drag_max"])
                    or not dragged
                ):
                    raise
                before = abs(det["chip"]["centre_arm"][1] - cy)
                det, _ = self.reference(f"{tag}_drag{n + 1}")
                if not det.get("chip"):
                    raise Stop(
                        "THIN_CHIP_LOST", "chip not seen after the drag; arm at PARK"
                    ) from error
                now = abs(det["chip"]["centre_arm"][1] - cy)
                self.note("after drag", n=n + 1, off_before=round(before, 3), off_now=round(now, 3))
                if before - now < float(t["drag_progress"]):
                    raise Stop(
                        "THIN_NO_PROGRESS", f"drag {n + 1} moved the chip {before - now:+.2f} mm"
                    ) from error

    def recover_from_hover(self, p_servo, hs, chip_map_y, width, y_now=None):
        cfg, t = self.cfg, self.cfg.trench
        r0, cy = float(cfg.arm["place_r"]), float(t["centre"][1])
        y_cmd = p_servo[1] if y_now is None else y_now
        c = self.cup_reading("rec_hover", p_servo[0], y_cmd, hs)
        lip = c["width_mm"]
        lo, hi = t["lip_range"]
        if not lo < lip < hi:
            raise Stop(
                "CUP_READING", f"lip width {lip:.2f} mm out of range; arm at {hs}", resume=True
            )
        chip_y = chip_map_y + 1.18 * float(t["sy"])
        clamp, drag = plan.cup_reach(lip, cfg), None
        if width and self.o.thin_drag:
            reach, off, seal_ok = plan.thin_plan(chip_y, width, lip, cfg)
            self.note("thin-chip plan", reach=round(reach, 3), off=round(off, 3), seal_ok=seal_ok)
            if not seal_ok and reach >= 0.05:
                clamp, drag = reach, -2 * reach * math.copysign(1.0, off)
        target = cy + max(-clamp, min(clamp, chip_y - cy))
        tol = min(float(t["tolerance"]), clamp + 0.04)
        total, prev, last_err, y_true = 0.0, None, None, None
        klo, khi = t["k_range"]
        for it in range(4):
            y_true = plan.true_y(c["mapped"][1], hs, cfg)
            err = target - y_true
            self.note("cup servo", it=it, err=round(err, 3), y_cmd=y_cmd)
            if (
                last_err is not None
                and err * last_err[1] < 0
                and max(abs(err), abs(last_err[1])) <= 0.2
            ):
                # 2 readings straddle the target: the middle of the 2 commands is nearest it
                y_cmd = round((y_cmd + last_err[0]) / 2, 3)
                self.mv((p_servo[0], y_cmd, hs, r0), 2, check=False)
                y_true = target
                break
            last_err = (y_cmd, err)
            if prev is not None and abs(prev[1]) >= 0.15 and not c.get("by_command"):
                k = (c["mapped"][1] - prev[0]) / prev[1]
                if not klo < k < khi:
                    raise Stop("SERVO_RESPONSE", f"cup moved {k:.2f} x the step; arm at {hs}")
            if abs(err) <= tol and abs(y_true - cy) <= clamp + 0.04:
                break
            if it == 3:
                raise Stop(
                    "SERVO",
                    f"cup not within {tol:.2f} after 3 corrections ({err:.3f})",
                    resume=True,
                )
            step, total = plan.servo_step(err, total, cfg)
            prev = (c["mapped"][1], step)
            y_cmd = round(y_cmd + step, 3)
            self.mv((p_servo[0], y_cmd, hs, r0), 2, check=False)
            c = self.cup_reading(f"rec_servo{it}", p_servo[0], y_cmd, hs)
        if abs(y_true - cy) > clamp + 0.05:
            raise Stop(
                "CUP_MARGIN",
                f"cup {y_true - cy:+.3f} from the centre: rim margin too small",
                resume=True,
            )
        self.descend_and_lift((p_servo[0], y_cmd), drag)

    def descend_and_lift(self, goal, drag=None):
        """Suction on at the hover (free-air read), one move to recover_top, then steps until the
        gauge drops drop_hpa; a thin chip is dragged toward the centre line once."""
        cfg, t, v = self.cfg, self.cfg.trench, self.cfg.vacuum
        r0 = float(cfg.arm["place_r"])
        self.suction(True)
        self.B.sleep(0.8)
        free = self.gauge(2)
        self.note("suction on at the hover", gauge=free)
        if max(free) < float(v["free_air_min_hpa"]):
            self.suction(False)
            self.vent()
            raise Stop("NO_FREE_AIR", f"no free air at the hover: {free}; suction off")
        base, drop, hit = max(free), float(v["drop_hpa"]), None
        for z in [
            float(t["recover_top"]),
            *(t["thin_steps"] if drag is not None else t["recover_steps"]),
        ]:
            self.mv((*goal, z, r0), 2, check=False)
            self.B.sleep(0.4)
            reads = self.gauge(1)
            if reads[0] < base - drop:
                reads += self.gauge(1)
            self.note("step", z=z, gauge=reads)
            if max(reads) < base - drop:
                hit = z
                break
        if hit is None and drag is not None:
            tz = float(t["thin_touch_z"])
            self.mv((goal[0], goal[1] + drag, tz, r0), 1, check=False)
            self.B.sleep(0.4)
            reads = self.gauge(2)
            self.note("drag", dy=round(drag, 3), gauge=reads)
            self.dragged = True
            goal = (goal[0], round(goal[1] + drag, 3))
            if max(reads) < base - drop:
                hit = tz
        self.B.sleep(0.6)
        self.mv((*goal, float(t["lift_z"]), r0), 2, check=False)
        self.B.sleep(0.5)
        lifted, times = self.hold_window()
        cls, info = plan.hold_class(lifted, times, None, cfg)
        gone = self.T.floor_chip_gone(self.out / "t_rec_lift.jpg", self.st["last_ref"])
        self.note("lifted", seal_z=hit, hold=cls, floor_chip=gone, **info)
        if cls == "lost":
            self.suction(False)
            self.vent()
            self.trench_to_park(goal, r0)
            raise Stop(
                "NO_SEAL_TRENCH", "no seal on the trench chip; suction off, arm at PARK, stage out"
            )
        self.new_hold()
        self.chip_at("cup", seal_z=hit, seal=cls)
        back = "chip put back in the trench, arm at PARK, stage out"
        put = (back, lambda: self.put_back_in_trench(goal, r0, from_park=False))
        self.hold_check("after the lift", put=put, window=(lifted, times))
        self.trench_to_park(goal, r0)
        put = (back, lambda: self.put_back_in_trench(goal, r0, from_park=True))
        self.hold_check("at PARK", put=put)

    def remove_foreign(self, det, chip, why, reg_needed):
        """Another chip in the trench: to a free tray place, recorded as not ours."""
        self.foreign = {
            "size_camera4": [round(chip["width"], 2), round(chip["length"], 2)],
            "trench_xy": [round(v, 2) for v in chip["centre_arm"]],
            "owner": self.o.foreign_owner,
            "why": why,
        }
        self.note("trench chip is not ours: to the tray first", **self.foreign)
        reg = self.registration(det, reg_needed, "reg_foreign")
        with self.phase("recover_foreign"):
            self.recover_with_drags(det, reg, "recf")
        with self.phase("stage_in_foreign"):
            self.stage_in_then_route(lambda: self.park_to_look(held=True))
        with self.phase("drop_foreign"):
            return self.drop_on_tray()

    # ---- prechecks
    def stage_check(self):
        """Stage connected and Insert out of the furnace. Return the stage position."""
        pos, raw = self.B.stage_state()
        if not raw.get("connected", True):
            raise refuse("PRECHECK_STAGE", "stage not connected")
        if pos.get("insert", 1.0) > float(self.cfg.stage["insert_max"]):
            raise refuse(
                "PRECHECK_INSERT",
                f"insert {pos.get('insert')} rot: crucible not out of the furnace",
            )
        return pos

    def furnace_check(self):
        """Furnace read and not over max_c. Return the temperature."""
        f = self.B.furnace()
        pv = f.get("pv_c")
        if not f.get("connected") or pv is None:
            raise refuse(
                "PRECHECK_FURNACE", f"furnace temperature not verified: {f.get('connected')}, {pv}"
            )
        if pv > float(self.cfg.furnace["max_c"]):
            raise refuse(
                "PRECHECK_FURNACE_HOT", f"furnace {pv} C over {self.cfg.furnace['max_c']} C"
            )
        return pv

    def precheck(self, direction):
        """Read-only start check. Return (start, stage_out)."""
        s = self.B.state()
        if s.get("alarms") or s.get("robot_error"):
            raise refuse("PRECHECK_ALARM", f"controller alarm: {s.get('alarms')}")
        start = plan.start_class(s["actual"], self.cfg)
        tube = plan.tube_check(s["actual"], s.get("joints"), self.cfg)
        if tube:
            raise refuse("PRECHECK_TUBE", "; ".join(tube))
        pos = self.stage_check()
        out_ok, _ = self.stage_is_out(pos)
        in_ok, _ = self.stage_is_in(pos)
        if not (out_ok or in_ok):
            raise refuse("PRECHECK_STAGE_POS", f"stage neither in nor out: {pos}")
        if start == "look" and not in_ok and direction != "to-tray":
            raise refuse("PRECHECK_STAGE_POS", "arm at the tray look pose with the stage out")
        pv = self.furnace_check()
        if self.st.get("foreign_at") == "cup" or self.st.get("chip_at") == "cup":
            raise refuse("PRECHECK_HELD", "state says a chip is on the cup: use resume")
        reads = self.gauge(1)
        if reads[0] < float(self.cfg.vacuum["start_max_hpa"]):
            raise refuse("PRECHECK_VACUUM", f"cup has vacuum before the start: {reads}")
        if direction == "to-crucible" and "trench" in (
            self.st.get("chip_at"),
            self.st.get("foreign_at"),
        ):
            raise refuse("PRECHECK_TRENCH_FULL", "state says a chip is in the trench already")
        if direction == "to-tray" and self.st.get("chip_at") == "tray" and not self.o.force:
            raise refuse(
                "PRECHECK_NO_TRENCH_CHIP", "state says our chip is on the tray (add --force)"
            )
        if direction == "to-crucible" and start == "park" and out_ok:
            raise refuse("PRECHECK_START", "arm at PARK with the stage out: no tray pick from here")
        self.note(
            "precheck ok",
            start=start,
            stage=pos,
            furnace_c=pv,
            gauge=reads,
            chip_at=self.st.get("chip_at"),
        )
        return start, out_ok

    # ---- commands
    def to_crucible(self, start):
        with self.phase("enable"):
            self.level5_once()
            self.take_enable()
        if start == "park":
            with self.phase("park_to_look"):
                self.park_to_look()
        with self.phase("tray_pick"):
            at, r_pick = self.tray_pick()
        with self.phase("carry_stage_out"):
            self.stage_out_with_route(lambda: self.carry_to_park(at, r_pick))
        with self.phase("trench_reference"):
            det, reg_needed = self.reference("ref_place")
            if det.get("chip"):
                if not self.o.foreign_removal or self.st.get("foreign_round"):
                    raise Stop("TRENCH_FULL", "a chip is in the trench already; chip held at PARK")
                return self._foreign_round()
            reg = self.registration(det, reg_needed, "reg_place")
        goal = plan.place_goal(reg["centre"], self.cfg)
        with self.phase("place"):
            self.to_trench(goal, float(self.cfg.trench["hover_z"]))
            self.st["run"]["goal"] = list(goal)
            self.save()
            result = self.place_from_hover(goal)
        with self.phase("stage_in_home"):
            self.stage_in_then_route(self.park_to_look)
            self.end_arm()
        return {"placed": result}

    def _foreign_round(self):
        """Ours is held and another chip lies in the trench: ours back to the tray, the other one
        to the tray, then ours again."""
        self.st["foreign_round"] = True
        self.save()
        try:
            with self.phase("ours_back_to_tray"):
                self.stage_in_then_route(lambda: self.park_to_look(held=True))
                self.drop_on_tray()
            with self.phase("to_park_stage_out_foreign"):
                self.stage_out_with_route(self.look_to_park)
                det, reg_needed = self.reference("ref_foreign")
            chip = det.get("chip")
            if not chip or not chip.get("length"):
                raise Stop(
                    "FOREIGN_GONE",
                    "the other trench chip is not seen at the second look; arm at PARK",
                )
            self.remove_foreign(det, chip, {"by": "trench chip while ours was held"}, reg_needed)
            self.o.chip = tuple(self.st["chip"]["tray_xy"])
            return self.to_crucible("look")
        finally:
            self.st.pop("foreign_round", None)
            self.save()

    def to_tray(self, start):
        r0 = float(self.cfg.arm["place_r"])
        with self.phase("enable"):
            self.level5_once()
            self.take_enable()
        with self.phase("to_park_stage_out"):
            if start == "look":
                self.stage_out_with_route(self.look_to_park)
            else:
                self.mv((*self.cfg.park, self.cfg.travel_z, r0), 10)
                self.stage_out_with_route(lambda: None)
        with self.phase("trench_reference"):
            det, reg_needed = self.reference("ref_recover")
            chip = det.get("chip")
            if chip and chip.get("length"):
                kind, why = plan.classify_trench_chip(
                    chip,
                    self.st.get("chip") or {},
                    self.st.get("chip_at"),
                    self.cfg,
                    self.o.trench_chip,
                )
            else:
                kind, why = "none", {}
            self.note("trench chip", kind=kind, **why)
            if kind == "none":
                raise Stop("NO_TRENCH_CHIP", "no chip in the trench; arm at PARK, stage out")
            if kind == "unknown":
                raise Stop(
                    "CHIP_UNKNOWN",
                    f"cannot tell whether the trench chip is ours: {why}; arm at PARK",
                )
            if kind == "foreign":
                result = self.remove_foreign(det, chip, why, reg_needed)
                self.end_arm()
                return {"foreign_to_tray": result}
            reg = self.registration(det, reg_needed, "reg_recover")
        with self.phase("recover"):
            self.recover_with_drags(det, reg, "rec")
        with self.phase("stage_in"):
            try:
                self.reference("ref_empty")
            except Stop as error:
                self.note("empty-trench reference not taken (record only)", error=str(error))
            self.stage_in_then_route(lambda: self.park_to_look(held=True))
        with self.phase("drop"):
            result = self.drop_on_tray()
            self.end_arm()
        return result

    def reach_check(self, place):
        """Read-only checks before a resume reaches into the trench: alarm, Insert, furnace,
        and for a place, a chip in the trench by the record. Refuse before any device change."""
        s = self.B.state()
        if s.get("alarms") or s.get("robot_error"):
            raise refuse("PRECHECK_ALARM", f"controller alarm: {s.get('alarms')}")
        self.stage_check()
        self.furnace_check()
        if place and "trench" in (self.st.get("chip_at"), self.st.get("foreign_at")):
            raise refuse("TRENCH_FULL", "state says a chip is in the trench already; chip held")

    def held_to_tray(self, where, goal, out_ok, in_ok):
        """A held chip that does not go to the trench: from the trench hover, PARK or the tray
        look pose to a free tray place."""
        r0 = float(self.cfg.arm["place_r"])
        if where == "trench_hover" and out_ok:
            self.trench_to_park(tuple(goal), r0)
            self.hold_check("at PARK")
            self.stage_in_then_route(lambda: self.park_to_look(held=True))
        elif where == "park" and out_ok:
            self.stage_in_then_route(lambda: self.park_to_look(held=True))
        elif where == "park" and in_ok:
            self.park_to_look(held=True)
        elif where != "look":
            raise Stop(
                "RESUME_NOT_SAFE",
                f"held chip at {where} (stage out {out_ok}, in {in_ok}): no path to the tray",
            )
        return self.drop_on_tray()

    def start_resumed_hold(self, reads, times):
        """A held chip at resume: the start window sets the level (and so the speed)."""
        self.new_hold()
        cls, info = plan.hold_class(reads, times, None, self.cfg)
        self.note("hold", where="at the resume start", cls=cls, **info)
        self.hold["checks"] = 1
        self.hold["medians"].append(info["median"])
        if cls in ("sealed", "weak"):
            self.hold.update(level=cls)
            self.hold["first"] = {"where": "resume", "level": cls, "median": info["median"]}
        elif cls in ("falling", "noisy"):
            self.hold.update(level="failing", failing={"where": "resume", "class": cls, **info})

    def resume(self, run):
        """Continue a stopped run from a safe pose; anything else stops with RESUME_NOT_SAFE.

        A chip is on the cup when the record says so or the gauge reads under hold_floor_hpa. Our
        chip continues the stopped command. Another chip, or a chip without a record, goes to a
        free tray place whatever the command was."""
        cmd, phase, goal = run.get("cmd"), run.get("phase"), run.get("goal")
        r0 = float(self.cfg.arm["place_r"])
        s = self.B.state()
        p = list(s["actual"])
        reads, times = self.hold_window((s.get("pressure") or {}).get("gauge_hpa"))
        recorded = self.on_cup_record()
        if recorded and self.free_air(reads):
            raise Stop(
                "CHIP_LOST",
                f"the record puts a chip on the cup, but the cup reads free air: {reads}",
            )
        held = recorded or self.present(reads)
        if not held and not self.free_air(reads):
            raise Stop(
                "CUP_UNCLEAR",
                f"cup reads {reads}: neither free air nor a chip; suction kept as it is",
            )
        if held and self.st.get("foreign_at") == "cup":
            who = "foreign"
            self.foreign = dict(self.st.get("foreign_held") or {"owner": self.o.foreign_owner})
        elif held and self.st.get("chip_at") != "cup":
            who = "unknown"
            self.foreign = {"owner": "unknown", "kind": "unknown", "why": {"by": "no record"}}
            self.st["foreign_at"], self.st["foreign_held"] = "cup", dict(self.foreign)
            self.save()
        else:
            who = "ours" if held else None
        where = plan.pose_class(p, self.cfg, goal)
        out_ok, pos = self.stage_is_out()
        in_ok, _ = self.stage_is_in(pos)
        self.note(
            "resume", cmd=cmd, phase=phase, pose=p, where=where, chip=who, gauge=reads, stage=pos
        )
        to_trench = who == "ours" and cmd == "to-crucible" and where in ("trench_hover", "park")
        if to_trench and not (where == "trench_hover" and self.o.back_to_tray):
            self.reach_check(place=True)
        elif not held and cmd == "to-tray" and where == "trench_hover":
            self.reach_check(place=False)
        self.take_enable()
        if held:
            self.start_resumed_hold(reads, times)
        if who in ("foreign", "unknown"):
            result = {"to_tray": self.held_to_tray(where, goal, out_ok, in_ok), "chip": who}
            self.end_arm()
            return result
        if cmd == "to-crucible" and held and where == "trench_hover" and out_ok:
            if self.o.back_to_tray:
                self.trench_to_park(tuple(goal), r0)
                self.hold_check("at PARK")
                self.stage_in_then_route(lambda: self.park_to_look(held=True))
                result = {"back_to_tray": self.drop_on_tray()}
            else:
                result = {"placed": self.place_from_hover(tuple(goal))}
                self.stage_in_then_route(self.park_to_look)
            self.end_arm()
            return result
        if cmd == "to-crucible" and held and where == "park":
            if not out_ok:
                self.stage_out_with_route(lambda: None)
            det, reg_needed = self.reference("ref_place_resume")
            if det.get("chip"):
                raise Stop("TRENCH_FULL", "a chip is in the trench already; chip held at PARK")
            goal = plan.place_goal(
                self.registration(det, reg_needed, "reg_resume")["centre"], self.cfg
            )
            self.to_trench(goal, float(self.cfg.trench["hover_z"]))
            self.st["run"]["goal"] = list(goal)
            result = {"placed": self.place_from_hover(goal)}
            self.stage_in_then_route(self.park_to_look)
            self.end_arm()
            return result
        if (
            cmd == "to-tray"
            and not held
            and where == "trench_hover"
            and out_ok
            and phase in ("recover", "recover_foreign")
        ):
            if phase == "recover_foreign":
                self.foreign = dict(self.st.get("foreign_held") or {"owner": self.o.foreign_owner})
            rec = run.get("recover") or {}
            cy = (rec.get("chip") or [None, float(self.cfg.trench["centre"][1])])[1]
            self.recover_from_hover(
                tuple(goal),
                rec.get("hs", float(self.cfg.trench["servo_z"])),
                cy,
                rec.get("width"),
                y_now=round(p[1], 3),
            )
            self.stage_in_then_route(lambda: self.park_to_look(held=True))
        elif cmd == "to-tray" and held and where == "park":
            if out_ok:
                self.stage_in_then_route(lambda: self.park_to_look(held=True))
            else:
                self.park_to_look(held=True)
        elif not (cmd == "to-tray" and held and where == "look"):
            raise Stop(
                "RESUME_NOT_SAFE",
                f"no resume path for {cmd}/{phase} at {where} (held {held}, stage out {out_ok})",
            )
        result = self.drop_on_tray()
        self.end_arm()
        return result


# ---------------------------------------------------------------- one command
def transfer_body(cmd):
    """The work of one transfer command, for execute()."""

    def body(run):
        if cmd == "resume":
            snapshot = dict(run.st.get("run") or {})
            if not snapshot.get("stopped"):
                raise refuse("RESUME_NOTHING", "the last run did not stop: nothing to resume")
            run.T.open(run.note)
            run.camera_open = True
            with run.phase("resume"):
                result = run.resume(snapshot)
            return result
        run.st["run"] = {"cmd": cmd}
        start, _ = run.precheck(cmd)
        run.T.open(run.note)
        run.camera_open = True
        return run.to_crucible(start) if cmd == "to-crucible" else run.to_tray(start)

    return body


def release_after_stop(run):
    """Suction off after a stop only when nothing is on the cup.

    A chip that the run holds, that the record puts on the cup, or that the gauge does not
    show as free air (2 reads) keeps the suction on; the run then counts it as held."""
    if run.held or run.on_cup_record():
        run.held = True
        return
    try:
        reads = run.gauge(2)
    except Stop:
        reads = None
    if reads is None or not run.free_air(reads):
        run.held = True
        run.note("suction kept on after the stop: the cup does not read free air", gauge=reads)
        return
    run.suction(False)


def execute(run, cmd, body=None):
    """Run the command body to its end. Return (exit code, summary)."""
    from .stop import EXIT_OK, EXIT_REFUSED, EXIT_STOPPED, EXIT_UNSAFE

    body = body or transfer_body(cmd)
    result, stop, safe = None, None, True
    try:
        result = body(run)
        run.st.setdefault("run", {})["phase"] = "done"
        run.st["run"].pop("stopped", None)
    except (Stop, J4Mismatch, RuntimeError, OSError, KeyError, KeyboardInterrupt) as error:
        stop = error if isinstance(error, Stop) else Stop("ERROR", repr(error))
        run.note("STOPPED, no further move", code=stop.code, message=stop.message)
        if not stop.refused:
            try:
                if "robot" in run.took:
                    release_after_stop(run)
                s = run.B.state()
                run.note(
                    "state after the stop",
                    pose=s.get("actual"),
                    alarms=s.get("alarms"),
                    gauge=(s.get("pressure") or {}).get("gauge_hpa"),
                )
                safe = not (s.get("alarms") or s.get("robot_error") or s.get("stop_unconfirmed"))
            except Exception as second:  # noqa: BLE001 - the stop report must still be written
                run.note("state read failed", error=repr(second))
                safe = False
            run.st.setdefault("run", {})["stopped"] = {
                "code": stop.code,
                "message": stop.message,
                "resume": stop.resume,
            }
    finally:
        if run.camera_open:
            with contextlib.suppress(Exception):
                run.T.close()
        if not run.held:
            for device in sorted(run.took - (set() if run.o.finish else {"robot"})):
                with contextlib.suppress(Exception):
                    run.B.release(device)
        run.save()
    if stop is None:
        code, outcome = EXIT_OK, "done"
    elif stop.refused:
        code, outcome = EXIT_REFUSED, "refused"
    else:
        code, outcome = (EXIT_STOPPED if safe else EXIT_UNSAFE), "stopped"
    summary = {
        "ok": stop is None,
        "outcome": outcome,
        "cmd": cmd,
        "chip_at": run.st.get("chip_at"),
        "result": result,
        "result_dir": str(run.out),
        "stop": None
        if stop is None
        else {
            "code": stop.code,
            "message": stop.message,
            "resume_allowed": stop.resume,
            "held": run.held,
            "safe_state_verified": safe,
        },
        "timing_s": {**run.timing, "total": round(run.B.now() - run.t0, 1)},
        "hold": run.hold_report(),
    }
    run.log["summary"] = summary
    (run.out / "log.json").write_text(json.dumps(run.log, indent=1, default=str))
    (run.out / "result.json").write_text(json.dumps(summary, indent=1, default=str))
    ledger = Path(getattr(run.store, "path", run.out / "state.json")).with_name("results.jsonl")
    with contextlib.suppress(OSError):
        with open(ledger, "a") as handle:
            handle.write(json.dumps({"t": time.time(), **summary}, default=str) + "\n")
    return code, summary
