"""Console workspace: Twin (a 3D model of the bench that follows the devices).

The page loads the bench model and polls the state:

- ``GET model`` sends the model file ``MODEL`` (the ``twin-model`` asset of the
  installer; 404 when it is not installed).
- ``GET state`` reads the robot, stage, microscope and furnace once each with a
  fresh read identity. It returns the fields the page shows, the joint values of
  the model and its signals. It never acquires, renews or releases a lease.

Joint values are relative to the model's own state (the first bench video):
robot J1-J4 in degrees, ``stage_bottom``, ``stage_top`` and ``insert`` in mm,
``turret`` in degrees. A value is ``None`` when it is unknown.

The legacy stage reports pulse counts. ``STAGE`` maps them; camera snapshots of
the stage markers at half-step measured it:
mm = sign * pulses / pulses_per_mm + offset. The mapping holds while the counts
keep their reference and the microstep mode stays the same. Otherwise the stage
joints are ``None``. A stage connect resets the Arduino: the counts return to 0
and the mode to full step, so the joints stay ``None`` until half-step is set
again, and the offsets need a new snapshot unless the stage did not move.

Encoder stages report shaft rotations. ``ENCODER_STAGE`` maps them:
mm = sign * MM_PER_ROTATION * rotations + offset. The rotation count has a fixed
reference only after Auto calibrate (phase ``done``: 0 at the lower switch). A connect,
Reset position or a limit change clears it. So a joint is known only for an axis with
fresh encoder feedback, calibration ``done`` and a mapping with a sign and an offset.
Otherwise it is ``None``, and the arm move collision check sweeps the stage parts over
the full travel of that joint.
"""

from pathlib import Path

from flask import abort, jsonify, request, send_file

from labkit.lease import validate_client

from ...transfer_motion import fresh as encoder_fresh
from . import Workspace

DEVICES = ("robot", "stage", "microscope", "furnace")
MODEL = Path("/var/lib/mg400/twin/twin.glb")  # config/assets.toml: twin-model
STAGE_MICROSTEP = 2
STAGE = {  # model joint: (motor, sign, pulses per mm, offset mm)
    "stage_bottom": ("bottom", -1, 80.0, -19.93),
    "stage_top": ("top", -1, 80.0, -2.41),
    "insert": ("insert", -1, 80.0, 55.94),
}
MM_PER_ROTATION = 5.0  # 5 mm ball screw lead on every stage axis
# Model joint: (motor, sign, offset mm at the lower switch); None = not measured. Bottom and
# Top: wrist camera looks with marker 18 and marker 20 each at the image centre, from Z 130
# and Z 164, with the marker surface at cup touch Z -68.9 (a seal touch on marker 18); the
# mean of the 2 markers (they differ by about 4 mm from the model's marker layout). Insert:
# the wrist camera saw the orange feeder mount at 14.1 rot. Switch-to-switch: Bottom
# 7.23 rot, Top 8.636 rot, Insert 28.20 rot.
ENCODER_STAGE = {
    "stage_bottom": ("bottom", 1, -23.92),
    "stage_top": ("top", 1, -22.23),
    "insert": ("insert", 1, -0.4),
}
# The model shows objective 1 (10x) at work; 1 turret step = 72 deg (direction not checked).
WORKING_OBJECTIVE = 1
TURRET_STEP_DEG = 72.0
HOT_C = 50.0


def _pick(source, fields):
    return {key: source[key] for key in fields if key in source}


def _robot(state):
    row = _pick(state, ("joints", "actual", "enabled", "busy", "robot_error", "feedback_fresh"))
    row["alarms"] = len(state.get("alarms") or ())
    return row


def _stage(state):
    row = _pick(state, ("connected", "busy", "fault", "feedback_fresh", "microstep", "closed_loop"))
    row["motors"] = {
        m["id"]: _pick(m, ("position", "mode"))
        for m in state.get("motors") or ()
        if isinstance(m, dict) and isinstance(m.get("id"), str)
    }
    if state.get("closed_loop"):
        for motor in state.get("motors") or ():
            if not isinstance(motor, dict) or motor.get("id") not in row["motors"]:
                continue
            row["motors"][motor["id"]]["position_rotations"] = (
                motor.get("position_rotations") if encoder_fresh(state, motor) else None
            )
            row["motors"][motor["id"]]["calibration"] = motor.get("calibration")
        row["feedback_fresh"] = all(
            row["motors"].get(motor, {}).get("position_rotations") is not None
            for motor in ("bottom", "top", "insert")
        )
    return row


def _microscope(state):
    return _pick(
        state,
        ("connected", "busy", "fault", "objective_id", "focus_position_pulses", "focus_zero_known"),
    )


def _furnace(state):
    row = _pick(
        state, ("connected", "busy", "fault", "pv_c", "target_c", "control_mode", "run_state")
    )
    flow = state.get("flow") if isinstance(state.get("flow"), dict) else {}
    row["valves_open"] = [
        bool(v.get("open")) for v in flow.get("gas_valves") or () if isinstance(v, dict)
    ]
    row["gas_percent"] = [
        g.get("actual_percent") for g in flow.get("gas_channels") or () if isinstance(g, dict)
    ]
    return row


READERS = {"robot": _robot, "stage": _stage, "microscope": _microscope, "furnace": _furnace}


def _holder(service, device, value, page):
    if value is None:
        return None
    for item in service.console.control(page):
        if item["device"] == device and item["holder"] == value:
            return "mine" if item["mine"] else "console"
    return "other"


def read(service, device, page):
    """Read one device from the device cache. A missing state becomes an unavailable row."""
    entry = service.devices.wait(device)
    if entry["phase"] in {"unconfigured", "offline"}:
        return {"available": False, "reason": entry["phase"]}
    if entry["phase"] != "ready":
        return {"available": False, "reason": "unreachable"}
    try:
        row = READERS[device](entry["state"])
    except Exception:
        return {"available": False, "reason": "unreachable"}
    row["available"] = True
    row["holder"] = _holder(service, device, entry["holder"], page)
    return row


def _number(value):
    return value if type(value) in (int, float) else None


def stage_joints(stage):
    """Model stage joint values in mm from the stage row (None = unknown)."""
    motors = stage.get("motors", {}) if stage.get("available") else {}
    if stage.get("closed_loop"):
        out = {}
        for name, (motor, sign, offset) in ENCODER_STAGE.items():
            axis = motors.get(motor, {})
            rotations = _number(axis.get("position_rotations"))
            known = (
                rotations is not None
                and axis.get("calibration") == "done"
                and sign is not None
                and offset is not None
            )
            out[name] = round(sign * MM_PER_ROTATION * rotations + offset, 2) if known else None
        return out
    same_mode = stage.get("microstep") == STAGE_MICROSTEP
    out = {}
    for name, (motor, sign, ppm, offset) in STAGE.items():
        pulses = _number(motors.get(motor, {}).get("position")) if same_mode else None
        out[name] = round(sign * pulses / ppm + offset, 2) if pulses is not None else None
    return out


def joints(rows):
    """Model joint values from the device rows (None = unknown)."""
    out = {}
    robot = rows.get("robot", {})
    j = robot.get("joints") if robot.get("available") else None
    for k in range(4):
        out[f"J{k + 1}"] = _number(j[k]) if isinstance(j, list) and len(j) == 4 else None
    out.update(stage_joints(rows.get("stage", {})))
    scope = rows.get("microscope", {})
    objective = scope.get("objective_id") if scope.get("available") else None
    out["turret"] = (
        (objective - WORKING_OBJECTIVE) * TURRET_STEP_DEG if type(objective) is int else None
    )
    out["focus"] = None  # focus pulses have no mm scale or zero yet
    return out


def signals(rows):
    """Conditions the page shows on the model."""
    robot, stage, furnace = rows.get("robot", {}), rows.get("stage", {}), rows.get("furnace", {})
    pv = _number(furnace.get("pv_c"))
    return {
        "robot_alarm": bool(robot.get("robot_error") or robot.get("alarms")),
        "robot_stale": not (robot.get("available") and robot.get("feedback_fresh")),
        "robot_moving": bool(robot.get("busy")),
        "stage_stale": not (stage.get("available") and stage.get("feedback_fresh")),
        "stage_moving": bool(stage.get("busy"))
        or any(m.get("mode") not in (None, "idle") for m in stage.get("motors", {}).values()),
        "stage_calibrated": all(value is not None for value in stage_joints(stage).values()),
        "furnace_c": pv,
        "furnace_hot": pv is not None and pv >= HOT_C,
        "furnace_running": furnace.get("control_mode") not in (None, "STOPPED"),
        "gas_on": any(furnace.get("valves_open") or ()),
    }


def register(blueprint, service):
    @blueprint.get("/model")
    def model():
        if not MODEL.is_file():
            abort(404)
        return send_file(MODEL, mimetype="model/gltf-binary", max_age=3600)

    @blueprint.get("/state")
    def state():
        page = request.headers.get("X-MG400-Client")
        page = validate_client(page) if page else None
        rows = {device: read(service, device, page) for device in DEVICES}
        return jsonify(devices=rows, joints=joints(rows), signals=signals(rows))


WORKSPACE = Workspace(
    id="twin", order=60, title={"en": "Twin", "zh": "实时台面"}, register=register
)
