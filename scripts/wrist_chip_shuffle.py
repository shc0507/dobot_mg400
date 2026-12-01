"""Move the chips on the tray to new places with the arm, and take wrist camera frames.

For each layout the script moves some chips, then takes frames from 16 look poses. Each layout
folder is an input of `scripts/wrist_chip_dataset.py`. With `--no-looks` the run is a pick test.

    uv run python scripts/wrist_chip_shuffle.py OUT [--layouts N] [--move K] [--no-looks]
        [--chip-mm T] [--seed S] [--world FILE] [--sim]

The pick point of a chip is `robot_mm` of `labctl vision locate chips 5 TOUCH_Z`. The script
picks the chip there, puts it at a random free place on the tray with a random turn of the
tool, looks again and compares. OUT gets `shuffle.json` and 1 folder `Lnnn` for each layout
with the frames and `frames.json`. A file named STOP in OUT ends the run before the next chip.

Start with the arm at the tray look pose. The script stops without a further move on an alarm,
a refused or failed move, a chip that is not found, a chip that moved without a pick, or 2
failed picks in a row. The moves in the last 14 mm above the plate use `--no-collision-check`:
the owner must monitor the run. `--sim` uses a simulated bench: no command goes to the arm.
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from mg400 import joint_limits
from orchestrator import collision
from vision import wrist_camera
from vision import wrist_dataset as wd

SESSION = "wrist"
FRAME_URL = "http://127.0.0.1:1984/api/frame.jpeg?src=camera5"
LOOK = (-39.0, -236.0, 163.8, -25.2)  # the tray look pose
# Look poses: offsets from the look pose at the same height, in rows that go back and forth.
OFFSETS = [(0, 0)] + [
    (x, y)
    for row, y in enumerate((0, -40, -80))
    for x in (-40, -10, 20, 50, 80)[:: 1 - 2 * (row % 2)]
]
PLATE = wd.PLATE_TOUCH_Z
CHIP_MM = 0.51
CLEAR = 45.0  # travel height: at Z 90 the arm cannot reach a radius under 214 mm (J2)
HOVER = PLATE + 14.0  # the lowest height that `labctl robot move` checks
FLOOR = PLATE - 0.2  # the lowest height of the tool
NEAR_MM = 2.5  # above the chip top: the free air reading, and the height between 2 touches
TOUCH_MM = 0.5  # above the chip top: suction lifts a thin chip to the cup from here
STEP = 0.25  # with free air at the touch height the cup goes down in these steps to the chip top
SCAN = (0.5, -0.5, 1.0, -1.0, 1.5, -1.5)  # mm across the chip width, after the touch at 0
# The tube and the cable load J4 at a large angle: the controller reported a collision at 142.
J4_MAX = 130.0
NO_CONTACT = -200.0  # hPa: above this nothing is under the cup (free air is about -180)
SEAL = -400.0  # hPa: at a touch below this the cup keeps the chip (a full seal is about -760)
HOLD = -350.0  # hPa: below this the pad holds a chip (a pad that half covers a chip: -230 to -510)
FREE_AIR = -180.0
VENTED = -15.0  # hPa: above this the cup has no vacuum
RELEASE_UP = 0.3  # release this far above the height of the seal
TURN = 60.0  # the largest turn of the tool for 1 put, degrees
LOW, HIGH = 10.0, wd.MARKER_PITCH_MM - 10.0  # tray coordinates of a place
CORNER = 34.0  # keep this far from a corner tile centre on 1 axis
GAP = 26.0  # between 2 chip centres
MOVED = 15.0  # a new place is at least this far from the old place
SETTLE = 1.5  # after a move, before a frame
SAME = 3.0  # a chip that was not moved stays inside this
PLACED = 6.0  # a moved chip is found inside this distance from its target


class Stop(Exception):
    """The run must stop without a further move."""


def unit(vector):
    return vector / np.linalg.norm(vector)


def across_width(outline):
    """Return (unit vector across the width, [width, length]) of a chip outline in mm."""
    (_, (wide, high), angle) = cv2.minAreaRect(np.asarray(outline, np.float32))
    long_axis = np.radians(angle + (90.0 if wide < high else 0.0))
    size = [round(float(min(wide, high)), 2), round(float(max(wide, high)), 2)]
    return [float(-np.sin(long_axis)), float(np.cos(long_axis))], size


def tray_frame(markers):
    """Return the tray frame (origin, 2 unit axes) from {marker: arm x, y} of 1 look.

    The look shows marker 0 and 1 of the 2 others. The tray is square, so the axis of the
    marker that is not in view is the other axis turned by 90 degrees.
    """
    origin, first, second = (markers.get(marker) for marker in wd.TRAY_MARKERS)
    if origin is None or (first is None and second is None):
        raise Stop(f"the look shows only the tray markers {sorted(markers)}")
    if second is not None:
        second = unit(np.subtract(second, origin))
        return np.array(origin), np.array([-second[1], second[0]]), second
    first = unit(np.subtract(first, origin))
    return np.array(origin), first, np.array([first[1], -first[0]])


def labctl(*arguments):
    command = ["sudo", "-n", "labctl", *arguments, "--session", SESSION]
    run = subprocess.run(command, capture_output=True, text=True, timeout=180)
    try:
        return json.loads(run.stdout)
    except ValueError:
        return {"ok": False, "raw": (run.stdout + run.stderr)[-300:]}


class Bench:
    """The real arm and the vision service through `labctl`, frames from the preview service."""

    def __init__(self, model):
        self.model = model

    def start(self):
        for device in ("robot", "vision"):
            out = labctl(device, "take")
            if not out.get("ok"):
                raise Stop(f"cannot take {device}: {(out.get('error') or {}).get('message')}")
        time.sleep(3)
        state = self.state()
        if state["alarms"]:
            raise Stop(f"alarm {state['alarms']}")
        if max(abs(a - b) for a, b in zip(state["actual"][:3], LOOK[:3])) > 5:
            raise Stop(f"not at the tray look pose: {state['actual']}")
        if not labctl("robot", "enable").get("ok"):
            raise Stop("cannot enable")
        time.sleep(1.5)

    def state(self):
        """Robot state with a valid pose. The feedback can be empty for a moment."""
        for _ in range(25):
            state = labctl("robot", "state").get("state") or {}
            actual = state.get("actual") or [None]
            if all(isinstance(value, (int, float)) for value in actual):
                return state
            time.sleep(0.2)
        raise Stop("no position feedback")

    def move(self, pose, speed, check=True):
        if pose[2] < FLOOR - 1e-6:
            raise Stop(f"a move to Z {pose[2]:.2f} is below the floor {FLOOR}: not sent")
        extra = [] if check else ["--no-collision-check"]
        values = [f"{value:.3f}" for value in pose]
        out = labctl("robot", "move", *values, "--speed", str(speed), *extra)
        if not out.get("ok"):
            reason = (out.get("error") or {}).get("message") or out.get("raw")
            raise Stop(f"move to {values} failed: {out.get('outcome')} {reason}")
        state = self.state()
        if state["alarms"]:
            raise Stop(f"alarm {state['alarms']}")
        return state["actual"]

    def suction(self, on):
        out = labctl("robot", "vacuum", "suck" if on else "off")
        if not out.get("ok"):
            raise Stop(f"vacuum command failed: {out.get('error') or out.get('raw')}")

    def blow(self):
        labctl("robot", "vacuum", "release")

    def gauge(self, count=2):
        reads = []
        for _ in range(40):
            value = (self.state().get("pressure") or {}).get("gauge_hpa")
            if value is not None:
                reads.append(value)
            if len(reads) == count:
                return reads
        raise Stop("no pressure reading")

    def frame(self):
        with urllib.request.urlopen(FRAME_URL, timeout=8) as reply:
            return reply.read()

    def tray(self):
        gray = cv2.imdecode(np.frombuffer(self.frame(), np.uint8), cv2.IMREAD_GRAYSCALE)
        found = wd.tray_markers(gray)
        pose = self.state()["actual"]
        points = wrist_camera.surface_points(self.model, list(found.values()), pose, PLATE)
        return tray_frame(dict(zip(found, points)))

    def locate(self, top):
        """Chips as the vision service gives them: [{"xy", "across", "size", "confidence"}]."""
        pose = self.state()["actual"]  # the arm is still: `labctl` reads the same pose
        last = labctl("vision", "locate", "chips", "5", f"{top:.2f}").get("last_command") or {}
        output = last.get("output") or {}
        if not output.get("calibrated"):
            raise Stop(f"vision locate failed: {str(last)[:300]}")
        chips = []
        for item in output.get("detections", []):
            if item.get("label", "Chip") != "Chip" or not item.get("polygon"):
                continue
            outline = wrist_camera.surface_points(self.model, item["polygon"], pose, top)
            across, size = across_width(outline)
            xy = [item["robot_mm"]["x"], item["robot_mm"]["y"]]
            confidence = item.get("confidence")
            chips.append({"xy": xy, "across": across, "size": size, "confidence": confidence})
        return chips

    def finish(self):
        labctl("robot", "disable")
        labctl("robot", "release")
        labctl("vision", "release")


class Sim:
    """A bench without hardware. With a world, a checked move uses the collision check."""

    def __init__(self, model, rng, world=None, chip_mm=CHIP_MM):
        self.model, self.world, self.top = model, world, PLATE + chip_mm
        self.pose, self.on, self.held, self.turn = list(LOOK), False, None, 0.0
        self.lowest = LOOK[2]
        self.reach = 1.0  # the pad holds a chip whose centre is this near, mm
        self.error = np.zeros(2)  # the place that `locate` gives minus the real place
        self.frame_of_tray = np.array([40.3, -184.2]), np.array([0.0, -1.0]), np.array([-1.0, 0.0])
        origin, first, second = self.frame_of_tray
        self.chips = []  # x, y, width, length, angle
        for a, b in ((30, 100), (110, 40), (75, 75)):
            x, y = origin + a * first + b * second
            self.chips.append([x, y, 4.5, 13.0, float(rng.uniform(0, 180))])

    def start(self):
        pass

    def state(self):
        gauge = self.gauge(1)[0]
        return {"actual": list(self.pose), "alarms": None, "pressure": {"gauge_hpa": gauge}}

    def move(self, pose, speed, check=True):
        if pose[2] < FLOOR - 1e-6:
            raise Stop(f"a move to Z {pose[2]:.2f} is below the floor {FLOOR}: not sent")
        self.lowest = min(self.lowest, pose[2])
        if check and self.world is not None:
            problem = collision.check(self.pose, pose, path=self.world)
            if problem:
                raise Stop(f"sim: labctl would refuse the move to {pose}: {problem}")
        self.pose = list(pose)
        return list(pose)

    def suction(self, on):
        if not on and self.held is not None:
            chip = self.chips[self.held]
            chip[0], chip[1] = self.pose[0], self.pose[1]
            chip[4] += self.pose[3] - self.turn
            self.held = None
        self.on = on

    def blow(self):
        self.suction(False)

    def gauge(self, count=2):
        if self.on and self.held is None and self.pose[2] <= self.top + TOUCH_MM + 1e-6:
            for index, chip in enumerate(self.chips):
                if np.hypot(chip[0] - self.pose[0], chip[1] - self.pose[1]) < self.reach:
                    self.held, self.turn = index, self.pose[3]
        value = 0.0 if not self.on else -700.0 if self.held is not None else FREE_AIR
        return [value] * count

    def frame(self):
        width, height = self.model["image_size"]
        image = np.full((height, width, 3), 160, np.uint8)
        for index, (x, y, wide, long, angle) in enumerate(self.chips):
            if index != self.held:
                box = cv2.boxPoints(((x, y), (wide, long), angle))
                pixels = np.round(wd.to_pixels(self.model, self.pose, box, self.top))
                cv2.fillPoly(image, [pixels.astype(np.int32)], (30, 30, 30))
        return cv2.imencode(".jpg", image)[1].tobytes()

    def tray(self):
        return self.frame_of_tray

    def locate(self, top):
        chips = []
        for index, (x, y, wide, long, angle) in enumerate(self.chips):
            if index != self.held:
                across, size = across_width(cv2.boxPoints(((x, y), (wide, long), angle)))
                xy = [float(x + self.error[0]), float(y + self.error[1])]
                chips.append({"xy": xy, "across": across, "size": size, "confidence": 1.0})
        return chips

    def finish(self):
        pass


def legs(pick, place, turn):
    """The moves that `labctl robot move` checks for 1 chip, as (start, target)."""
    r0 = LOOK[3]
    points = [
        LOOK,
        (LOOK[0], LOOK[1], CLEAR, r0),
        (*pick, CLEAR, r0),
        (*pick, HOVER, r0),
        (*pick, CLEAR, r0),
        (*place, CLEAR, r0 + turn),
        (*place, HOVER, r0 + turn),
        (*place, CLEAR, r0),
        (LOOK[0], LOOK[1], CLEAR, r0),
        LOOK,
    ]
    return list(zip(points, points[1:]))


WORLDS = {}


def out_of_range(world, start, target):
    """Return the reason when a point of a straight move is outside the joint guards, else None.

    The twin solves the joints but does not limit them. The controller refuses such a target.
    """
    model = WORLDS.get(world) or WORLDS.setdefault(world, collision.World(world, None))
    for _, pose, joints in model.line(start, target):
        try:
            joint_limits.validate_joints(joints)
        except ValueError as error:
            return f"{error} at {[round(float(v), 1) for v in pose]}"
        if joints[3] > J4_MAX:
            return (
                f"J4 {joints[3]:.0f} is above {J4_MAX:.0f} at {[round(float(v), 1) for v in pose]}"
            )
    return None


def blocked(world, pick, place, turn):
    """Return the reason when the twin does not clear the path of 1 chip, else None."""
    try:
        for start, target in legs(pick, place, turn):
            reason = out_of_range(world, start, target)
            if reason:
                return reason
            problem = collision.check(start, target, path=world)
            if problem:
                return f"{problem['obstacle']} {problem['clearance_mm']} mm at {problem['pose']}"
        # The 2 descents that labctl does not check: no contact down to 2 mm above the plate.
        for xy, r in ((pick, LOOK[3]), (place, LOOK[3] + turn)):
            reason = out_of_range(world, (*xy, HOVER, r), (*xy, FLOOR, r))
            if reason:
                return reason
            low = (*xy, PLATE + 2.0, r)
            problem = collision.check((*xy, HOVER, r), low, path=world, margin=1.0)
            if problem:
                return f"descent: {problem['obstacle']} {problem['clearance_mm']} mm"
    except collision.Unavailable as error:
        return str(error)
    return None


def choose_place(rng, tray, check, pick, others):
    """Return (place, turn) of a random free place for which check(pick, place, turn) is None."""
    origin, first, second = tray
    reasons = []
    for _ in range(60):
        a, b = rng.uniform(LOW, HIGH, 2)
        if min(a, wd.MARKER_PITCH_MM - a) < CORNER and min(b, wd.MARKER_PITCH_MM - b) < CORNER:
            continue
        place = origin + a * first + b * second
        if np.linalg.norm(place - pick) < MOVED:
            continue
        if any(np.linalg.norm(place - other) < GAP for other in others):
            continue
        turn = float(rng.uniform(-TURN, TURN))
        place = (round(float(place[0]), 2), round(float(place[1]), 2))
        reason = check(tuple(pick), place, turn)
        if reason is None:
            return place, round(turn, 1)
        reasons.append(reason)
    raise Stop(f"no free place that the twin clears: {reasons[-3:]}")


def vent(bench, nap):
    """After suction off, wait until the cup has no vacuum. Return the seconds it took.

    A smooth chip seals well: the vacuum stays for some seconds, and a lift in that time takes
    the chip up again. If the vacuum stays for 20 s, blow once.
    """
    for count in range(60):
        nap(0.3)
        if bench.gauge(1)[0] > VENTED:
            nap(0.6)
            return round(0.3 * (count + 1), 1)
    bench.blow()
    nap(1.5)
    if bench.gauge(1)[0] <= VENTED:
        raise Stop("the cup keeps its vacuum after suction off and a blow")
    return -1.0


def touch(bench, at, r0, nap, top):
    """Lower the still cup to the chip with suction off, then read the vacuum with suction on.

    A reading of free air at the touch height means that nothing is under the cup yet. The cup
    then goes down in steps to the chip top and stops at the first rise of the vacuum.
    Return (vacuum, flange Z).
    """
    z = top + TOUCH_MM
    bench.move((*at, top + NEAR_MM, r0), 3, check=False)
    bench.move((*at, z, r0), 2, check=False)
    bench.suction(True)
    nap(1.2)
    vacuum = float(np.mean(bench.gauge(2)))
    while vacuum > NO_CONTACT and z > top + 1e-6:
        z = max(z - STEP, top)
        bench.move((*at, z, r0), 2, check=False)
        nap(0.5)
        vacuum = float(np.mean(bench.gauge(2)))
    return vacuum, z


def let_go(bench, at, r0, nap, top):
    """Suction off, wait until the vacuum is gone, then lift the cup off the chip."""
    bench.suction(False)
    seconds = vent(bench, nap)
    bench.move((*at, top + NEAR_MM, r0), 3, check=False)
    return seconds


def best_offset(tries):
    """The middle of the offsets with nearly the strongest vacuum, or None when no touch holds."""
    strongest = min(value for _, value in tries)
    if strongest > HOLD:
        return None
    good = [offset for offset, value in tries if value <= strongest + 0.15 * (FREE_AIR - strongest)]
    return float(np.mean(good))


def carry(bench, pick, place, turn, record, nap, across, top):
    """Pick the chip at `pick` and put it at `place`. Return 'placed', 'missed' or 'dropped'.

    across: unit vector across the width of the chip. The pad (SMC ZP3-04UM, 4 mm, flat with
    groove) must be centred across the width. Without a full seal at the pick point, the cup
    touches the chip at the offsets SCAN along `across` and picks at the strongest vacuum.
    Suction is on only while the cup is still on the chip, and the cup does not go below the
    chip top. `record["holding"]` is True while the cup holds the chip.
    """
    r0 = LOOK[3]
    bench.move((LOOK[0], LOOK[1], CLEAR, r0), 12)
    bench.move((*pick, CLEAR, r0), 10)
    bench.move((*pick, HOVER, r0), 8)
    bench.move((*pick, top + NEAR_MM, r0), 3, check=False)
    bench.suction(True)
    nap(1.2)
    record["free_air"] = bench.gauge(3)
    if min(record["free_air"]) < HOLD:
        raise Stop(f"the cup has a vacuum in free air: {record['free_air']}")
    bench.suction(False)
    vent(bench, nap)
    # Touch at the pick point, then at the offsets across the width. The first full seal keeps
    # the chip: a further touch can shift it. Without a full seal, pick at the strongest vacuum.
    tries = record["tries"] = []
    for offset in (0.0, *SCAN):
        at = (pick[0] + offset * across[0], pick[1] + offset * across[1])
        vacuum, seal = touch(bench, at, r0, nap, top)
        tries.append([offset, round(vacuum, 1)])
        record["offset"] = offset
        if vacuum < SEAL:
            break
        let_go(bench, at, r0, nap, top)
    else:
        best = record["offset"] = best_offset(tries)
        if best is not None:
            at = (pick[0] + best * across[0], pick[1] + best * across[1])
            vacuum, seal = touch(bench, at, r0, nap, top)
            tries.append([round(best, 2), round(vacuum, 1)])
    record["vacuum"], record["picked_at"] = round(vacuum, 1), [round(float(v), 2) for v in at]
    record["seal_z"] = seal
    if record["offset"] is None:
        result = "missed"  # no touch held the chip: the cup is up and the suction is off
        bench.move((*at, HOVER, r0), 3, check=False)
    elif vacuum > HOLD:
        let_go(bench, at, r0, nap, top)
        result = "missed"
        bench.move((*at, HOVER, r0), 3, check=False)
    else:
        record["holding"] = True
        bench.move((*at, HOVER, r0), 3, check=False)
        nap(1.0)
        record["lifted"] = bench.gauge(3)
        if max(record["lifted"]) < HOLD:
            result = "placed"
            bench.move((*at, CLEAR, r0), 10)
            bench.move((*place, CLEAR, r0 + turn), 10)
            record["carried"] = bench.gauge(3)
            bench.move((*place, HOVER, r0 + turn), 8)
            bench.move((*place, seal + 1.5, r0 + turn), 3, check=False)
            record["before_release"] = bench.gauge(2)
            bench.move((*place, seal + RELEASE_UP, r0 + turn), 2, check=False)
            here = (*place, HOVER, r0 + turn)
        else:  # the hold is weak: put the chip back where it was
            result = "dropped"
            bench.move((*at, seal + 1.5, r0), 3, check=False)
            bench.move((*at, seal + RELEASE_UP, r0), 2, check=False)
            here = (*at, HOVER, r0)
        bench.suction(False)
        record["vent_s"] = vent(bench, nap)
        record["holding"] = False
        record["released"] = bench.gauge(2)
        bench.move(here, 3, check=False)
    here = bench.state()["actual"]
    bench.move((here[0], here[1], CLEAR, r0), 10)
    bench.move((LOOK[0], LOOK[1], CLEAR, r0), 10)
    bench.move(LOOK, 12)
    return result


def match(before, after, moved=None, target=None):
    """Return the chips of `after` in the order of `before`, or raise Stop.

    Each chip that was not moved must be at its old place. With a target, chip `moved` must
    be near it. Without a target (a missed or dropped chip) it can be at any place.
    """
    if len(after) != len(before):
        places = [[round(value, 1) for value in item["xy"]] for item in after]
        raise Stop(f"{len(before)} chips before, {len(after)} after: {places}")
    left, result = list(after), [None] * len(before)

    def take(index, want, limit):
        def far(item):
            return float(np.hypot(item["xy"][0] - want[0], item["xy"][1] - want[1]))

        best = min(left, key=far)
        if far(best) > limit:
            raise Stop(
                f"chip {index} is not at {want}: the nearest chip is {far(best):.1f} mm away"
            )
        left.remove(best)
        result[index] = best

    for index in range(len(before)):
        if index != moved:
            take(index, before[index]["xy"], SAME)
    if moved is not None:
        take(moved, target or before[moved]["xy"], PLACED if target else 1e9)
    return result


def take_looks(bench, folder, nap):
    """Save the frames of the look poses with their flange poses. End at the look pose."""
    folder.mkdir(parents=True, exist_ok=True)
    frames = []
    for number, (dx, dy) in enumerate(OFFSETS):
        bench.move((LOOK[0] + dx, LOOK[1] + dy, LOOK[2], LOOK[3]), 10)
        nap(SETTLE)
        pose = bench.state()["actual"]
        name = f"v{number:02d}.jpg"
        (folder / name).write_bytes(bench.frame())
        frames.append({"image": name, "pose": pose})
        (folder / "frames.json").write_text(json.dumps(frames))
    bench.move(LOOK, 10)
    return len(frames)


def run(bench, out, rng, check, *, layouts=1, move=3, looks=True, chip_mm=CHIP_MM, nap=time.sleep):
    """Move `move` chips for each layout and take its looks. Return the log, also on a stop."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    top = PLATE + chip_mm
    log = {"look_pose": LOOK, "chip_top": top, "moves": []}
    record = {}

    def save():
        (out / "shuffle.json").write_text(json.dumps(log, indent=1))

    def see():
        nap(SETTLE)
        return bench.locate(top)

    try:
        bench.start()
        bench.move(LOOK, 10)
        tray = bench.tray()
        chips = log["start"] = see()
        print(f"{len(chips)} chips on the tray", flush=True)
        if not chips:
            raise Stop("no chip on the tray")
        queue = [int(index) for index in rng.permutation(len(chips))]
        done = len(
            [
                path
                for path in out.iterdir()
                if path.is_dir() and path.name[:1] == "L" and path.name[1:].isdigit()
            ]
        )
        number = misses = 0
        for layout in range(done, done + layouts):
            for index in [queue[n % len(queue)] for n in range(move)]:
                if (out / "STOP").exists():
                    raise Stop("the STOP file is present")
                number += 1
                pick = tuple(round(float(value), 2) for value in chips[index]["xy"])
                others = [np.array(chip["xy"]) for n, chip in enumerate(chips) if n != index]
                place, turn = choose_place(rng, tray, check, np.array(pick), others)
                record = {"layout": layout, "chip": index, "pick": pick, "place": place}
                record.update(turn=turn, holding=False, size=chips[index]["size"])
                log["moves"].append(record)
                print(f"{number} chip {index}: {pick} -> {place}, turn {turn}", flush=True)
                across = chips[index]["across"]
                result = record["result"] = carry(
                    bench, pick, place, turn, record, nap, across, top
                )
                target = place if result == "placed" else None
                chips = match(chips, see(), index, target)
                record["found"] = chips[index]["xy"]
                if target:
                    error = [round(chips[index]["xy"][n] - place[n], 2) for n in (0, 1)]
                    record["error_mm"], misses = error, 0
                else:
                    misses += 1
                tries = record["tries"]
                print(f"   {result}: touches {tries}, found at {record['found']}", flush=True)
                save()
                if misses == 2:
                    raise Stop("2 picks in a row failed")
            queue = queue[move % len(queue) :] + queue[: move % len(queue)]
            if looks:
                if (out / "STOP").exists():
                    raise Stop("the STOP file is present")
                count = take_looks(bench, out / f"L{layout:03d}", nap)
                print(f"L{layout:03d}: {count} frames", flush=True)
        log["end"], log["result"] = chips, "done"
        save()
        bench.finish()
        print("done: at the look pose, suction off, arm disabled and released", flush=True)
    except (Stop, KeyboardInterrupt) as error:
        log["result"] = f"stopped: {error!r}"
        save()
        print(f"STOPPED, no further move: {error!r}", flush=True)
        try:
            if record.get("holding"):
                print("The cup may hold a chip: suction stays on.", flush=True)
            else:
                bench.suction(False)
            state = bench.state()
            gauge = (state.get("pressure") or {}).get("gauge_hpa")
            pose = [round(value, 2) for value in state["actual"]]
            print("pose", pose, "alarms", state["alarms"], "gauge", gauge, flush=True)
        except Exception as second:  # noqa: BLE001
            print("state not read:", second, flush=True)
    return log


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--layouts", type=int, default=1)
    parser.add_argument("--move", type=int, default=3, help="chips to move for each layout")
    parser.add_argument("--no-looks", action="store_true", help="pick test: no look poses")
    parser.add_argument("--chip-mm", type=float, default=CHIP_MM, help="chip thickness")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--world", default=str(collision.WORLD), help="collision world file")
    parser.add_argument("--sim", action="store_true")
    arguments = parser.parse_args(argv)
    rng = np.random.default_rng(arguments.seed)
    model = wrist_camera.load()
    if arguments.sim:
        bench, nap = Sim(model, rng, arguments.world, arguments.chip_mm), lambda seconds: None
    else:
        bench, nap = Bench(model), time.sleep

    def check(pick, place, turn):
        return blocked(arguments.world, pick, place, turn)

    log = run(
        bench,
        arguments.out,
        rng,
        check,
        layouts=arguments.layouts,
        move=arguments.move,
        looks=not arguments.no_looks,
        chip_mm=arguments.chip_mm,
        nap=nap,
    )
    return 0 if log["result"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
