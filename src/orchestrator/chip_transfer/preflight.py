"""Read-only arm status and preflight for the chip transfer and the tray pick check.

Only state requests: robot (alarm, enable state, lease, pose, joints, vacuum, line pressure),
stage positions, furnace temperature, and the stored chip record. No take, no command.
"""

from . import plan
from .stop import Stop


def _robot(bench):
    try:
        return bench.state(), None
    except Stop as error:
        return None, error.message


def status(bench, cfg, chip_state=None):
    """Return {"robot", "tube", "stage", "furnace", "chip", "ready": {command: [reasons]}}.

    An empty reason list means the command may start. Reasons describe what blocks it.
    """
    robot, robot_error = _robot(bench)
    reasons = []
    report = {"robot": None, "tube": [], "stage": None, "furnace": None}
    where = None
    if robot is None:
        reasons.append(f"robot: {robot_error}")
    else:
        pose, joints = robot.get("actual"), robot.get("joints")
        gauge = (robot.get("pressure") or {}).get("gauge_hpa")
        where = plan.pose_class(pose, cfg)
        report["robot"] = {
            "pose": pose,
            "joints": joints,
            "where": where,
            "enabled": robot.get("enabled"),
            "alarms": robot.get("alarms"),
            "robot_error": robot.get("robot_error"),
            "stop_unconfirmed": robot.get("stop_unconfirmed"),
            "lease": robot.get("lease"),
            "vacuum": robot.get("vacuum"),
            "gauge_hpa": gauge,
            "speed_factor": robot.get("speed_factor"),
        }
        if robot.get("alarms") or robot.get("robot_error"):
            reasons.append(f"robot alarm: {robot.get('alarms')}")
        if robot.get("stop_unconfirmed"):
            reasons.append("robot stop unconfirmed: Recover first")
        if where not in ("look", "park"):
            reasons.append(f"arm not at the tray look pose or PARK: {pose}")
        if gauge is None:
            reasons.append("no line pressure reading")
        elif gauge < float(cfg.vacuum["start_max_hpa"]):
            reasons.append(f"cup has vacuum: {gauge} hPa")
        report["tube"] = plan.tube_check(pose, joints, cfg)
        reasons += [f"tube: {p}" for p in report["tube"]]
    stage_reasons = []
    try:
        pos, raw = bench.stage_state()
        tol = float(cfg.stage["tolerance"])
        out = all(abs(pos.get(m, 99) - p) < tol for m, p in cfg.stage["out"])
        inside = pos.get("bottom", 0) > float(cfg.stage["in_bottom_min"])
        report["stage"] = {
            "positions": pos,
            "connected": raw.get("connected", True),
            "at": "out" if out else "in" if inside else "between",
        }
        if not raw.get("connected", True):
            stage_reasons.append("stage not connected")
        if pos.get("insert", 1.0) > float(cfg.stage["insert_max"]):
            stage_reasons.append(f"insert {pos.get('insert')}: crucible not out of the furnace")
        if not (out or inside):
            stage_reasons.append(f"stage neither in nor out: {pos}")
    except Exception as error:  # noqa: BLE001 - a read failure is a reason, not a crash
        stage_reasons.append(f"stage state: {error}")
    furnace_reasons = []
    try:
        f = bench.furnace()
        report["furnace"] = {"connected": f.get("connected"), "pv_c": f.get("pv_c")}
        if not f.get("connected") or f.get("pv_c") is None:
            furnace_reasons.append("furnace temperature not verified")
        elif f["pv_c"] > float(cfg.furnace["max_c"]):
            furnace_reasons.append(f"furnace {f['pv_c']} C over {cfg.furnace['max_c']} C")
    except Exception as error:  # noqa: BLE001
        furnace_reasons.append(f"furnace state: {error}")
    chip = chip_state or {}
    report["chip"] = {
        k: chip.get(k) for k in ("chip_at", "chip", "foreign_at", "foreign_chips", "run")
    }
    held = "cup" in (chip.get("chip_at"), chip.get("foreign_at"))
    transfer = (
        reasons
        + stage_reasons
        + furnace_reasons
        + (["state says a chip is on the cup: resume"] if held else [])
    )
    to_crucible = list(transfer)
    if "trench" in (chip.get("chip_at"), chip.get("foreign_at")):
        to_crucible.append("state says a chip is in the trench")
    to_tray = list(transfer)
    if chip.get("chip_at") == "tray":
        to_tray.append("state says our chip is on the tray")
    pick = [r for r in reasons if not r.startswith("arm not at")]
    if where != "look":
        pick.append("arm not at the tray look pose")
    report["ready"] = {"to-crucible": to_crucible, "to-tray": to_tray, "pick-check": pick}
    return report
