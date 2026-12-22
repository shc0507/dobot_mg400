"""Pure planning rules of the chip transfer: poses, zones, chip choice, servo and recover plans.

No device access. Every function takes the Settings from config.py.
"""

import math

from .stop import Stop, refuse


def rot(vector, degrees):
    k, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return (k * vector[0] - s * vector[1], s * vector[0] + k * vector[1])


def flange_for(centre, r, r_look, tool_offset):
    """Flange XY that puts the cup over centre at tool R r.

    centre is a wrist camera chip point of a look at R r_look: it is already the flange for
    r_look, so only the turn of the tool offset changes.
    """
    a, b = rot(tool_offset, r_look), rot(tool_offset, r)
    return (round(centre[0] + a[0] - b[0], 3), round(centre[1] + a[1] - b[1], 3))


def near(pose, xy, z, cfg):
    return math.hypot(pose[0] - xy[0], pose[1] - xy[1]) < float(cfg.arm["near_xy_mm"]) and abs(
        pose[2] - z
    ) < float(cfg.arm["near_z_mm"])


def pose_class(pose, cfg, goal=None):
    """'look', 'park', 'trench_hover' or 'other' by XY and Z. R is not compared."""
    if near(pose, cfg.look[:2], cfg.look[2], cfg):
        return "look"
    if near(pose, cfg.park, cfg.travel_z, cfg):
        return "park"
    t = cfg.trench
    if (
        goal is not None
        and abs(pose[0] - goal[0]) < 2.5
        and abs(pose[1] - goal[1]) < 1.2
        and float(t["hover_z"]) - 2.1 <= pose[2] <= 21.0
    ):
        return "trench_hover"
    return "other"


def in_trench_zone(x, y, z, cfg):
    t = cfg.trench
    cx, cy = t["zone_centre"]
    return (
        math.hypot(x - cx, y - cy) < float(t["zone_radius"]) and z <= float(t["checked_low"]) + 0.01
    )


def in_tray_zone(x, y, z, cfg):
    return y < -150.0 and z <= float(cfg.tray["hover_z"]) + 0.01


def check_target(pose, speed, check, cfg):
    """Refuse a move before it is sent: speed cap, lowest Z, unchecked moves outside the zones."""
    x, y, z, _ = (float(v) for v in pose)
    cap = int(cfg.arm["speed_cap"])
    if not 1 <= int(speed) <= cap:
        raise Stop("SPEED", f"speed {speed} outside 1..{cap}: not sent")
    if z < float(cfg.arm["z_min"]):
        raise Stop("Z_LOW", f"Z {z} under {cfg.arm['z_min']}: not sent")
    if not all(math.isfinite(v) for v in pose):
        raise Stop("POSE", f"pose {pose} is not finite: not sent")
    if not check and not (in_trench_zone(x, y, z, cfg) or in_tray_zone(x, y, z, cfg)):
        raise Stop("UNCHECKED_ZONE", f"move without the twin check to {pose} outside the zones")


def tray_ok(xy, cfg):
    return xy[0] > float(cfg.tray["x_min"]) and math.hypot(*xy) >= float(cfg.tray["reach_min"])


def chip_yaw(across):
    """Long-axis yaw in degrees from the across-width unit vector of a located chip."""
    return math.degrees(math.atan2(-across[0], across[1]))


def choose_tray_chip(chips, cfg, only=None, foreign=()):
    """The first chip of tray_chip_order."""
    return tray_chip_order(chips, cfg, only, foreign)[0]


def tray_chip_order(chips, cfg, only=None, foreign=()):
    """The tray chips to carry, best first: sizes the trench takes, reachable, not foreign.

    chips: [{"xy", "size": [width, length], "yaw_deg"}]. only: (x, y) of the chip the owner names.
    Among the rest, the narrowest (0.25 mm classes), then the longest.
    """
    t = cfg.tray
    wmin, wmax = t["chip_width"]
    lmin, lmax = t["chip_length"]
    fit = []
    for chip in chips:
        xy, (width, length) = chip["xy"], chip["size"]
        if not tray_ok(xy, cfg):
            continue
        if only is not None and math.hypot(xy[0] - only[0], xy[1] - only[1]) > 6.0:
            continue
        if any(
            math.hypot(xy[0] - f[0], xy[1] - f[1]) < float(t["foreign_radius"]) for f in foreign
        ):
            continue
        if wmin <= width <= wmax and lmin <= length <= lmax:
            fit.append(chip)
    if not fit:
        raise Stop(
            "NO_CHIP",
            f"no tray chip fits ({wmin}-{wmax} wide, {lmin}-{lmax} long, x > {t['x_min']}, "
            f"reach >= {t['reach_min']})",
        )
    return sorted(fit, key=lambda c: (round(c["size"][0] * 4) / 4, -c["size"][1]))


def carry_out(at, r, cfg):
    """First legs of a carry from the tray hover at ``at``: out to carry_radius when the chip
    is nearer than min_reach, then up to travel_z."""
    rt, tz, hover = cfg.route, cfg.travel_z, float(cfg.tray["hover_z"])
    x, y = (float(v) for v in at)
    legs = []
    if math.hypot(x, y) < float(rt["min_reach"]):
        ang = math.atan2(y, x)
        x, y = float(rt["carry_radius"]) * math.cos(ang), float(rt["carry_radius"]) * math.sin(ang)
        legs.append((x, y, hover, r))
    legs.append((x, y, tz, r))
    return legs


def approach_legs(start, goal, r, cfg, guard, after=()):
    """Legs from ``start`` (x, y, z, r) to the tray hover over ``goal`` that keep the joint guards.

    The whole pick path is checked: the approach legs, the vertical touch leg down to
    touch_low_z, the lift back to the hover, and the ``after`` poses. Approach variants, in
    order: the direct line; down at the start XY to the hover height, then across; across at the
    start height, then down. ``guard(a, b)`` returns the joint-guard problem of the straight move
    a -> b, or None. Return (legs, problems): the legs of the first variant that passes, else None,
    and the first problem of each variant that failed.
    """
    sx, sy, sz, _ = (float(v) for v in start)
    gx, gy = (float(v) for v in goal)
    hz, low = float(cfg.tray["hover_z"]), float(cfg.tray["touch_low_z"])
    r = float(r)
    hover = (gx, gy, hz, r)
    variants = [[hover], [(sx, sy, hz, r), hover], [(gx, gy, sz, r), hover]]
    problems = []
    for legs in variants:
        at, problem = tuple(float(v) for v in start), None
        for pose in [*legs, (gx, gy, low, r), hover, *after]:
            problem = guard(at, pose)
            if problem:
                break
            at = pose
        if problem is None:
            return legs, problems
        problems.append(problem)
    return None, problems


def pick_r(centre, yaw, axis_deg, place_r):
    """Tool R at the pick that brings the chip along the trench axis at place_r, nearest J1."""
    j1 = math.degrees(math.atan2(centre[1], centre[0]))
    base = place_r - (axis_deg - yaw)
    return min((base + 180 * k for k in range(-4, 5)), key=lambda r: abs(r - j1))


def drop_place(chips, cfg):
    """First configured drop target clear of every chip on the tray."""
    gap = float(cfg.tray["drop_gap"])
    for target in cfg.tray["drop_targets"]:
        if not tray_ok(target, cfg):
            continue
        if all(math.hypot(target[0] - c["xy"][0], target[1] - c["xy"][1]) >= gap for c in chips):
            return (float(target[0]), float(target[1]))
    raise Stop("NO_TRAY_PLACE", "no free drop target on the tray")


def classify_trench_chip(chip, record, chip_at, cfg, told=None):
    """'ours', 'foreign' or 'unknown' for the trench chip, against the recorded chip of ours.

    The size comes from the trench camera result of our last place (record["result"]) when it
    has one: the same camera, the normal tolerances. Else from the wrist camera size on the
    tray (record["size"]), with the length tolerances wider by wrist_length_extra_mm: the
    trench camera measures a chip about 1.3 to 2 mm shorter than the wrist camera."""
    if told in ("ours", "foreign"):
        return told, {"by": "owner"}
    if chip_at in ("tray", "cup"):
        return "foreign", {"by": f"our chip is recorded on the {chip_at}"}
    placed = record.get("result") or {}
    same_camera = placed.get("length") is not None and placed.get("width") is not None
    if chip_at != "trench" or not (same_camera or record.get("size")):
        return "unknown", {"by": f"no record of our chip in the trench (chip_at {chip_at})"}
    f = cfg.foreign
    if same_camera:
        width, length = float(placed["width"]), float(placed["length"])
        extra = 0.0
    else:
        width, length = sorted(float(v) for v in record["size"])
        extra = float(f["wrist_length_extra_mm"])
    dl, dw = abs(chip["length"] - length), abs(chip["width"] - width)
    pos = record.get("trench_xy")
    dp = None
    if pos:
        dp = math.hypot(chip["centre_arm"][0] - pos[0], chip["centre_arm"][1] - pos[1])
    why = {
        "size_from": "trench camera" if same_camera else "wrist camera",
        "d_len": round(dl, 2),
        "d_wid": round(dw, 2),
        "d_pos": None if dp is None else round(dp, 2),
    }
    if dl > f["length_diff_mm"] + extra or dw > f["width_diff_mm"]:
        return "foreign", why
    if (
        dl <= f["ours_length_mm"] + extra
        and dw <= f["ours_width_mm"]
        and (dp is None or dp <= f["ours_position_mm"])
    ):
        return "ours", why
    return "unknown", why


def true_y(mapped_y, z, cfg):
    """Trench camera Y of a point at flange Z, corrected for the parallax."""
    t = cfg.trench
    return mapped_y - (z - float(t["zw_nominal"])) * float(t["sy"])


def rim_half(cfg):
    lo, hi = cfg.trench["wide_y"]
    return (hi - lo) / 2


def cup_reach(lip, cfg):
    """How far the cup centre may stand from the trench centre line with the lip inside."""
    t = cfg.trench
    return max(0.0, rim_half(cfg) - max(lip, float(t["pad_lip"])) / 2 - float(t["rim_margin"]))


def thin_plan(chip_y, width, lip, cfg):
    """(reach, chip offset from the centre line, seal expected) for a trench chip."""
    reach = cup_reach(lip, cfg)
    off = chip_y - float(cfg.trench["centre"][1])
    gap = max(0.0, abs(off) - reach)
    return reach, off, gap <= width / 2 - float(cfg.trench["seal_land"])


def servo_step(err, total, cfg):
    """(step, new total) of one Y correction; Stop when the total exceeds the limit."""
    t = cfg.trench
    step = max(-float(t["max_step"]), min(float(t["max_step"]), err))
    total += abs(step)
    if total > float(t["max_total"]):
        raise Stop("SERVO", f"servo total {total:.2f} mm over the limit", resume=True)
    return step, total


def recover_plan(chip, centre, cfg):
    """Cup servo pose (x, y) and height over a trench chip, or Stop.

    centre: registered trench centre. A long chip is taken near its far end so that the lip
    image stays clear of the chip at the servo height.
    """
    t = cfg.trench
    lmin, lmax = t["chip_length"]
    wmin, wmax = t["chip_width"]
    if not chip or not (lmin < chip["length"] < lmax and wmin < chip["width"] < wmax):
        raise Stop("NO_TRENCH_CHIP", f"no chip of trench size found in the trench: {chip}")
    taught = t["taught"]
    base = (centre[0] + taught[0], centre[1] + taught[1])
    cx = chip["centre_arm"][0]
    far_end = min(p[0] for p in chip["box_arm"])
    long_chip = chip["length"] >= float(t["long_chip"])
    hs = float(t["servo_z_long"] if long_chip else t["servo_z"])
    lean = 1.04 * (hs - float(t["zw_nominal"]))
    tx = float(t["centre"][0])
    if long_chip:
        cx = min(tx, far_end - 3.2 + lean)
        if cx - 2.25 < far_end + 0.3:
            raise Stop("RECOVER_PLAN", f"no cup X over the long chip: far end {far_end:.2f}")
    if cx - lean > far_end - 0.8:
        raise Stop("RECOVER_PLAN", f"lip image would overlap the chip: cup X {cx:.2f}")
    return (round(base[0] + cx - tx, 3), round(base[1], 3)), hs


def place_goal(centre, cfg):
    taught = cfg.trench["taught"]
    return (round(centre[0] + taught[0], 3), round(centre[1] + taught[1], 3))


def tube_check(pose, joints, cfg):
    """Problems with the vacuum air tube at this pose: [] when none is known."""
    problems = []
    limit = float(cfg.tube.get("j4_max_abs", 180.0))
    if joints and len(joints) == 4 and joints[3] is not None and abs(joints[3]) > limit:
        problems.append(f"J4 {joints[3]:.1f} beyond +-{limit:g}: the air tube bends on the tool")
    if pose and None not in pose and pose[1] < -150.0 and pose[0] <= float(cfg.tray["x_min"]):
        problems.append(
            f"x {pose[0]:.1f} at or under {cfg.tray['x_min']}: tube snag on the -X posts"
        )
    return problems


def start_class(pose, cfg):
    """Where a run may start: 'look' or 'park'; refuse anything else."""
    where = pose_class(pose, cfg)
    if where not in ("look", "park"):
        raise refuse("PRECHECK_START", f"arm is not at the tray look pose or PARK: {pose}")
    return where


def hold_class(reads, times, history, cfg):
    """Judge a held chip from a short window of gauge reads. Return (class, info).

    Classes: "lost" (a read over the floor: plain air or nearly so), "noisy" (scatter around
    the line fit over the limit), "falling", else "sealed" (median under hold_hpa) or "weak"
    (steady between the floor and hold_hpa).

    Falling: the window rises toward 0 faster than hold_slope_hpa_s; or the median rose by
    more than hold_step_hpa since the last window and also in the interval before (a rise
    that continues); or it rose by more than hold_step_hpa to within hold_margin_hpa of the
    floor. One step to a new steady level away from the floor is still a hold.
    history: medians of the earlier windows of this hold, oldest first.
    """
    v = cfg.vacuum
    n = len(reads)
    med = sorted(reads)[n // 2] if n % 2 else sum(sorted(reads)[n // 2 - 1 : n // 2 + 1]) / 2
    slope = noise = 0.0
    span = (max(times) - min(times)) if times else 0.0
    if n >= 3 and span > 0.05:
        tm, rm = sum(times) / n, sum(reads) / n
        sxx = sum((t - tm) ** 2 for t in times)
        slope = sum((t - tm) * (r - rm) for t, r in zip(times, reads, strict=True)) / sxx
        resid = [r - rm - slope * (t - tm) for t, r in zip(times, reads, strict=True)]
        noise = math.sqrt(sum(e * e for e in resid) / (n - 2))
    history = list(history or [])
    rise = med - history[-1] if history else 0.0
    rise_before = history[-1] - history[-2] if len(history) >= 2 else 0.0
    info = {
        "reads": [round(r, 1) for r in reads],
        "median": round(med, 1),
        "slope_hpa_s": round(slope, 1),
        "noise_hpa": round(noise, 1),
        "rise_hpa": round(rise, 1),
    }
    if max(reads) > float(v["hold_floor_hpa"]):
        return "lost", info
    if noise > float(v["hold_noise_hpa"]):
        return "noisy", info
    step, floor = float(v["hold_step_hpa"]), float(v["hold_floor_hpa"])
    continuing = rise > step and rise_before > step
    near_floor = rise > step and med > floor - float(v["hold_margin_hpa"])
    if slope > float(v["hold_slope_hpa_s"]) or continuing or near_floor:
        return "falling", info
    return ("sealed" if med < float(v["hold_hpa"]) else "weak"), info


def chip_fit_problems(fit, cfg):
    """Why a trench camera chip fit is not a chip lying in the trench: [] when it is plausible.

    A fit of the cup or the air tube in place of the chip is wider than a chip, runs past the
    trench ends, or crosses the rims (negative gaps)."""
    if not fit or fit.get("offset_from_trench_centre") is None:
        return ["no chip"]
    t, problems = cfg.trench, []
    for key, (lo, hi) in (("width", t["chip_width"]), ("length", t["chip_length"])):
        value = fit.get(key)
        if value is None or not lo <= float(value) <= hi:
            problems.append(f"{key} {value} outside {lo}..{hi} mm")
    gaps = {f"rim {k}": v for k, v in (fit.get("gap_to_rims_mm") or {}).items()}
    gaps.update({k: fit.get(f"gap_to_{k}_mm") for k in ("step", "near_end")})
    for name, value in gaps.items():
        if value is not None and float(value) < 0.0:
            problems.append(f"gap to {name.replace('_', ' ')} {float(value):.2f} mm < 0")
    return problems


def release_shifts(held_y, vented, lifted, release_z):
    """Chip offsets from the trench centre around a place, and the shifts between them.

    held_y: Y offset of the held chip at the hover (last servo reading), or None.
    vented / lifted: trench camera results after the vent (lift paused at the hover) and after
    the lift; vented is None when that frame failed. Offsets are (X, Y) in mm, +Y toward the
    +Y rim. release_shift: after the vent minus the held Y (Y only). lift_shift: after the
    lift minus after the vent (X, Y and yaw).
    """

    def offset(r):
        o = (r or {}).get("offset_from_trench_centre")
        return [round(float(v), 3) for v in o] if o is not None else None

    after_vent, after_lift = offset(vented), offset(lifted)
    out = {
        "release_z": release_z,
        "held_offset_y": held_y,
        "offset_after_vent": after_vent,
        "yaw_after_vent": (vented or {}).get("yaw_to_arm_x_deg"),
        "offset_after_lift": after_lift,
        "release_shift_y": None,
        "lift_shift": None,
    }
    if after_vent is not None and held_y is not None:
        out["release_shift_y"] = round(after_vent[1] - held_y, 3)
    if after_vent is not None and after_lift is not None:
        shift = [round(a - b, 3) for a, b in zip(after_lift, after_vent, strict=True)]
        yaws = ((lifted or {}).get("yaw_to_arm_x_deg"), out["yaw_after_vent"])
        if None not in yaws:
            shift.append(round(float(yaws[0]) - float(yaws[1]), 3))
        out["lift_shift"] = shift
    return out
