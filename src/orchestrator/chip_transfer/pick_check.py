"""Tray pick check: first-touch picks with the wrist camera model, then a look at each put.

Each pick: look, choose the next usable chip, pick at the look R through the tool offset (the
across scan follows a miss), carry at clear_z to a free target with a chip turn, put, look.
A pick counts as first-touch when the cup sealed at offset 0. A put counts as placed when the
next look finds a chip within found_mm of the target; error = seen - target (arm frame).
All chips stay on the tray. A file named STOP in the result directory ends the run before the
next chip.
"""

import math

from . import plan
from .stop import Stop, refuse
from .transfer import Transfer


class PickCheck(Transfer):
    def precheck_tray(self):
        s = self.B.state()
        if s.get("alarms") or s.get("robot_error"):
            raise refuse("PRECHECK_ALARM", f"controller alarm: {s.get('alarms')}")
        if plan.pose_class(s["actual"], self.cfg) != "look":
            raise refuse("PRECHECK_START", f"arm is not at the tray look pose: {s['actual']}")
        tube = plan.tube_check(s["actual"], s.get("joints"), self.cfg)
        if tube:
            raise refuse("PRECHECK_TUBE", "; ".join(tube))
        if "cup" in (self.st.get("chip_at"), self.st.get("foreign_at")):
            raise refuse("PRECHECK_HELD", "state says a chip is on the cup")
        reads = self.gauge(1)
        if reads[0] < float(self.cfg.vacuum["start_max_hpa"]):
            raise refuse("PRECHECK_VACUUM", f"cup has vacuum before the start: {reads}")

    def look(self):
        self.mv(self.cfg.look, 10)
        self.B.sleep(0.5)
        chips = self.locate()
        image, pose = self.tray.frame(), self.pose()
        out = []
        for chip in chips:
            fitted = self.tray.refine(chip, image, pose)
            if fitted:
                out.append(
                    {
                        **chip,
                        "xy": fitted["centre"],
                        "size": fitted["size"],
                        "yaw_deg": fitted["yaw_deg"],
                    }
                )
        self.note("chips", chips=[{"xy": c["xy"], "size": c["size"]} for c in out])
        return out, pose

    def usable(self, chip):
        pc = self.cfg.pick_check
        wlo, whi = pc.get("width", [2.9, 4.0])
        llo, lhi = pc.get("length", [7.0, 17.5])
        foreign = [f["tray_xy"] for f in self.st.get("foreign_chips", []) if f.get("tray_xy")]
        radius = float(self.cfg.tray["foreign_radius"])
        return (
            plan.tray_ok(chip["xy"], self.cfg)
            and wlo <= chip["size"][0] <= whi
            and llo <= chip["size"][1] <= lhi
            and all(
                math.hypot(chip["xy"][0] - f[0], chip["xy"][1] - f[1]) >= radius for f in foreign
            )
        )

    def candidates(self, usable, n, r_look):
        """Usable chips from the n-th on, each with its goal, R and the pose after the lift."""
        clear = float(self.cfg.tray["clear_z"])
        offset = self.tray.model["tool"]["offset_xy_mm"]
        k = n % len(usable)
        for chip in usable[k:] + usable[:k]:
            goal = plan.flange_for(chip["xy"], r_look, r_look, offset)
            yield chip, goal, r_look, [(*goal, clear, r_look)]

    def pick_put(self, chip, goal, legs, target, turn, r_look):
        cfg, t = self.cfg, self.cfg.tray
        hover, clear, release = float(t["hover_z"]), float(t["clear_z"]), float(t["release_z"])
        r = r_look
        for leg in legs:
            self.mv(leg, 15)
        record = {
            "chip": chip["xy"],
            "size": chip["size"],
            "goal": list(goal),
            "target": list(target),
            "turn": turn,
        }
        at, vacuum, tries = self.touch_scan(goal, r, chip["yaw_deg"])
        record.update(
            tries=tries, first_touch=tries[0][1] < float(cfg.vacuum["seal_hpa"]), vacuum=vacuum
        )
        if vacuum > float(cfg.vacuum["hold_hpa"]):
            self.suction(False)
            self.vent()
            self.mv((*at, hover, r), 10, check=False)
            raise Stop("WEAK_HOLD", f"weak hold {vacuum}; suction off, arm at the hover")
        self.held = True
        self.mv((*at, hover, r), 10, check=False)
        self.B.sleep(0.3)
        self.hold_check("after the lift", self.gauge(2))
        put = (
            round(target[0] + at[0] - chip["xy"][0], 3),
            round(target[1] + at[1] - chip["xy"][1], 3),
        )
        r_put = r + turn
        self.mv((*at, clear, r), 10)
        self.mv((*put, clear, r_put), 10)
        self.mv((*put, hover, r_put), 8)
        self.mv((*put, release + 1.0, r_put), 5, check=False)
        self.mv((*put, release, r_put), 2, check=False)
        self.suction(False)
        record["vent_s"] = self.vent()
        self.held = False
        self.mv((*put, hover, r_put), 5, check=False)
        self.mv((*put, clear, r_put), 10)
        return record

    def check(self, count, stop_file=None):
        pc = self.cfg.pick_check
        turns = [float(v) for v in pc.get("turns", [0.0])]
        found_mm = float(pc.get("found_mm", 3.0))
        with self.phase("enable"):
            self.level5_once()
            self.take_enable()
        rows = []
        with self.phase("picks"):
            chips, pose = self.look()
            for n in range(count):
                if stop_file is not None and stop_file.exists():
                    raise Stop("STOP_FILE", f"STOP file present after {n} picks")
                usable = [c for c in chips if self.usable(c)]
                if not usable:
                    raise Stop("NO_CHIP", "no usable chip on the tray")
                chip, goal, _, legs = self.approach(self.candidates(usable, n, pose[3]), pose)
                target = plan.drop_place(chips, self.cfg)  # away from every chip, this one too
                record = self.pick_put(chip, goal, legs, target, turns[n % len(turns)], pose[3])
                self.mv(
                    (self.cfg.look[0], self.cfg.look[1], float(self.cfg.tray["clear_z"]), pose[3]),
                    10,
                )
                chips, pose = self.look()
                seen = min(chips, key=lambda c: math.dist(c["xy"], target), default=None)
                if seen is not None and math.dist(seen["xy"], target) <= found_mm:
                    record.update(
                        placed=True, error=[round(seen["xy"][i] - target[i], 3) for i in (0, 1)]
                    )
                else:
                    record.update(placed=False, error=None)
                rows.append(record)
                self.note(
                    "pick",
                    n=n + 1,
                    **{k: record[k] for k in ("chip", "first_touch", "placed", "error")},
                )
        self.end_arm()
        errors = [r["error"] for r in rows if r["error"]]
        mean = (
            [round(sum(e[i] for e in errors) / len(errors), 3) for i in (0, 1)] if errors else None
        )
        return {
            "picks": len(rows),
            "first_touch": sum(1 for r in rows if r["first_touch"]),
            "placed": sum(1 for r in rows if r["placed"]),
            "mean_error_mm": mean,
            "rows": rows,
        }


def body(count, stop_file=None):
    def run_check(run):
        run.st["run"] = {"cmd": "pick-check"}
        run.precheck_tray()
        return run.check(count, stop_file)

    return run_check
