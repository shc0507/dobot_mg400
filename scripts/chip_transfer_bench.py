"""One isolated job using the installed chipxfer tool (reviewed at 2f3be5e).

Import in a fresh worker process, never in the Console or from an HTTP request.
The service owns session control, heartbeat and emergency stops. The tool owns
motion, pressure checks, vision, chip records, taught routes and calibration.
"""

import contextlib
import importlib
import json
import math
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

BENCH = Path.cwd() / "work/chip-transfer"
CONSOLE = "http://127.0.0.2:8872/lab/"
SESSION = "chip-transfer"
DIRECTIONS = {"in": "to-crucible", "out": "to-tray"}
REVIEW = {
    "PRECHECK_NO_TRENCH_CHIP": "Last recorded on the tray. The crucible has not been checked.",
    "PRECHECK_TRENCH_FULL": "Crucible recorded as occupied. Check before loading.",
    "PRECHECK_HELD": "Cup recorded as holding a chip. Review the previous transfer.",
    "TRENCH_FULL": "Crucible occupied. Check the chip on the cup. No second chip was moved.",
    "NO_TRAY_PLACE": "No free tray position. Check the cup and tray before recovery.",
    "NO_CHIP": "No eligible match to the selection. Refresh the tray.",
    "HOLD_LOST": "Hold lost. Inspect the cup and locate the chip before another transfer.",
}


def labctl(*args, timeout=150):
    """Only called with arguments constructed by the transfer routines."""
    try:
        reply = subprocess.run(
            ["sudo", "-n", "labctl", *args, "--session", SESSION, "--url", CONSOLE],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        body = json.loads(reply.stdout)
        if isinstance(body, dict) and isinstance(body.get("ok"), bool):
            return body
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return {
        "ok": False,
        "outcome": "unknown",
        "error": {"code": "unknown", "message": "No conclusive reply from labctl."},
    }


def _load():
    # No command-line options, bench paths or models come from the browser.
    if os.environ.get("CHIPXFER_DRY"):
        raise RuntimeError("The physical worker cannot use simulated state.")
    sys.path.insert(0, str(BENCH))
    x = importlib.import_module("chipxfer")
    if Path(x.__file__).resolve() != BENCH / "chipxfer.py":
        raise RuntimeError("Unexpected chip transfer module.")
    return x


def _configure(x):
    from vision import wrist_camera

    x.MODEL_498 = wrist_camera.load(x.WRIST_498)
    x.load_approach(str(BENCH / "approach_s3.json"), False)
    for dependency in ("fast_pick", "chipfit", "reg", "camcal", "detect", "tcam"):
        importlib.import_module(dependency)


def check():
    """Verify imports, models and approved route without opening cameras or a device."""
    x = _load()
    x.Bench()  # initializes rig imports only
    _configure(x)
    for path in (x.LOWLIGHT, x.LEVEL5):
        if not Path(path).is_file():
            raise RuntimeError("Missing bench support script.")
    return {"ok": True, "session": SESSION, "url": CONSOLE}


def _options(x, action, chip, *, automatic=False):
    # Match chipxfer's production defaults. Only select the requested chip.
    return SimpleNamespace(
        cmd=DIRECTIONS.get(action, action),
        dry=False,
        finish=False,
        chip=",".join(map(str, chip["xy"])) if action == "in" else "",
        y_bias=0.1,
        release_z=x.RELEASE,
        max_furnace_c=x.FURNACE_MAX_C,
        trench_chip=None,
        take_foreign=None,
        no_foreign_removal=True,
        thin="drag",
        yaw_tol=None,
        aim_corr=False,
        hold_hpa=None,
        back_to_tray=False,
        place_yaw=None,
        place_dy=0.0,
        force=False,
        no_level5=False,
        always_register=False,
        no_auto_camcal=automatic,
        short_route=True,
        stage_overlap=True,
        stage_speed=0.6,
        trench_stage_speed=0.4,
    )


def _unique(x, selected, detections):
    # Bruce's --chip X,Y ranks *all* eligible detections within 6 mm. Never
    # let it pick a nearby substitute. Reuse the tool's chip identity tolerances.
    xy = selected["xy"]
    near = [d for d in detections if math.dist(xy, d["xy"]) <= 6.0]
    if len(near) != 1 or math.dist(xy, near[0]["xy"]) > x.OURS_POS_TOL:
        raise x.Stop("CHIP_CHANGED", "The selection moved or is ambiguous. Refresh the tray.")
    return near[0]


def _eligible(x, run, detection):
    xy = detection["xy"]
    return (
        7 <= detection["size"][1] <= 20
        and xy[0] > x.TRAY_X_MIN
        and math.hypot(*xy) >= x.TRAY_REACH_MIN
        and not any(
            f.get("tray_xy") and math.dist(f["tray_xy"], xy) < x.FOREIGN_TRAY_R
            for f in run.st.get("foreign_chips", [])
        )
    )


def _check_object(x, chip):
    # Native NO_TRENCH_CHIP also covers objects outside the pickup size range.
    # Call only AFTER the tool has established a usable view of the groove.
    if chip is None:
        raise x.Stop("NO_TRENCH_CHIP", "No chip visible in the crucible. No pickup attempted.")
    if not (5.5 < (chip.get("length") or 0) < 17 and 2.3 < (chip.get("width") or 0) < 3.8):
        raise x.Stop("NON_PICKABLE", "Object visible in the crucible. Outside pickup size limits.")


def _consume_resume(x, run, payload):
    """Bind the single resume to the original stopped job under the native lock."""
    original = run.st.get("run") or {}
    stopped = original.get("stopped") or {}
    token = original.get("panel_resume")
    if not (
        token
        and token == payload.get("token")
        and stopped.get("resume") is True
        and original.get("out") == original.get("panel_origin")
        and original.get("cmd") in DIRECTIONS.values()
        and original["cmd"] == DIRECTIONS.get(payload.get("direction"))
        and original.get("phase") == ("place" if payload["direction"] == "in" else "recover")
        and not run.st.get("foreign_at")
    ):
        raise x.Stop("RESUME_NOT_SAFE", "This stopped transfer cannot be resumed.")
    original.pop("panel_resume")
    original.pop("panel_origin", None)
    snap = dict(original)
    original.pop("panel_auto", None)
    x.save_state(run.st)
    return snap


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _stage_key(state):
    epoch, revision = state.get("stop_epoch"), state.get("reference_revision")
    if (
        state.get("connected")
        and not (state.get("busy") or state.get("locked") or state.get("fault"))
        and state.get("instance")
        and type(epoch) is int
        and type(revision) is int
    ):
        return [state["instance"], revision, epoch]
    return None


def _cooldown(state):
    # All axes share the lockout after any one of them stops.
    return max(
        (m["cooldown"] for m in state.get("motors", ()) if _number(m.get("cooldown"))),
        default=0.0,
    )


def _cooldown_refusal(reply, axis):
    error = reply.get("error")
    return (
        reply.get("ok") is False
        and reply.get("device") == "stage"
        and reply.get("action") == "move_to_position"
        and reply.get("outcome") == "refused"
        and not reply.get("command_id")
        and isinstance(error, dict)
        and error.get("status") == 409
        and error.get("code") == "refused"
        and error.get("message")
        in (
            "Wait for the stage cooldown to finish.",
            f"Wait for {axis}'s 1 second cooldown to finish.",
        )
    )


def _ready_arm(robot):
    pose = robot.get("actual") or []
    return (
        robot.get("connected")
        and robot.get("feedback_fresh")
        and not any(robot.get(k) for k in ("busy", "locked", "fault", "alarms", "robot_error"))
        and len(pose) == 4
        and all(_number(v) for v in pose)
    )


def _positions(stage):
    return {
        m["id"]: m["position"]
        for m in stage.get("motors", ())
        if m.get("telemetry_fresh") and m.get("reference_valid") and _number(m.get("position"))
    }


class Job:
    """Bind the bench tool's instrument calls and observations to this Console run."""

    def __init__(self, x, action, payload, emit, cancelled):
        self.x, self.action, self.payload = x, action, payload
        self.emit, self.cancelled = emit, cancelled
        self.abort = threading.Event()
        self.setting_level = False
        self.arm = self.stage = "unknown"
        self.frame = None
        self.run = None
        self.started = False
        self.suction = False
        self.uncertain = False
        self.pending = []
        self.failure = None
        self.readings = {}
        self.stage_ready_at = 0.0
        self.auto_resume = None

    def _snapshot(self):
        """Last measured values from this job. Never copy raw replies or identities."""
        robot = self.readings.get("robot", {})
        values = {
            "pressure_hpa": (robot.get("pressure") or {}).get("gauge_hpa"),
            "furnace_c": self.readings.get("furnace", {}).get("pv_c"),
        }
        if robot.get("feedback_fresh"):
            axes = ("arm_x_mm", "arm_y_mm", "arm_z_mm", "arm_r_deg")
            values.update(zip(axes, robot.get("actual") or (), strict=False))
        pos = _positions(self.readings.get("stage", {}))
        values.update(
            stage_x_rot=pos.get("top"), stage_y_rot=pos.get("bottom"), insert_rot=pos.get("insert")
        )
        return {k: v for k, v in values.items() if _number(v)}

    def guard(self):
        if self.failure:
            raise self.failure
        if self.cancelled() or self.abort.is_set():
            raise self.x.Stop("CANCELLED", "Transfer stopped. Inspect the arm and cup.")

    def _wait_for_stage(self):
        self.guard()
        while (remaining := self.stage_ready_at - time.monotonic()) > 0:
            self.abort.wait(min(remaining, 0.05))
            self.guard()

    def _stage_goto(self, args, timeout):
        self._wait_for_stage()
        key = _stage_key(self.readings.get("stage", {}))
        out = labctl("stage", "goto", *args, timeout=timeout)
        self.guard()
        axis = args[0]
        if not key or not _cooldown_refusal(out, axis):
            return out

        # Only this exact pre-admission refusal establishes that no move began.
        # Do not expose other failures to the bench tool's general retry loop.
        incident = dict(
            action="stage_cooldown",
            code="STAGE_COOLDOWN",
            message=f"Stage cooldown delayed the {axis} move.",
            solution="Wait for cooldown, confirm stage control and retry the same target once.",
            snapshot=self._snapshot(),
        )
        self.emit(dict(message=incident["message"], incident=dict(incident, outcome="pending")))
        self.stage_ready_at = time.monotonic() + 1.05
        self._wait_for_stage()
        state = self.dispatch("stage", "state").get("state") or {}
        if _stage_key(state) != key:
            self.abort.set()
            raise self.x.Stop(
                "STAGE_CHANGED", "Stage control or reference changed during cooldown."
            )
        self._wait_for_stage()
        out = labctl("stage", "goto", *args, timeout=timeout)
        self.guard()
        if out["ok"] and out.get("outcome") == "ok":
            outcome = "resolved"
        elif out.get("outcome") in ("failed", "refused", "rejected", "stopped"):
            outcome = "failed"
        else:
            outcome = "unknown"
        detail = f"Stage {axis} retry after cooldown: {outcome}."
        self.emit(dict(message=detail, incident=dict(incident, outcome=outcome, detail=detail)))
        return out

    def dispatch(self, device, verb, *args, timeout=150):
        self.guard()
        if verb == "take" and not (device == "robot" and self.setting_level):
            # The operator already took all 3 leases. Never retake one after loss.
            verb = "state"
        if verb == "release" and not (device == "robot" and self.setting_level):
            # Keep the Console's leases until explicit release.
            return {"ok": True}
        if self.auto_resume is not None and verb != "state":
            # cmd_resume first takes state, checks pressure/pose and reads the stage.
            # A disabled arm or a different branch must not issue even one command.
            if (
                device != "robot"
                or verb not in ("move", "vacuum")
                or self._resume_key(self.auto_resume["code"]) != self.auto_resume
            ):
                raise self.x.Stop("RESUME_NOT_SAFE", "The stopped alignment changed. Inspect it.")
            self.auto_resume = None
        if device == "stage" and verb == "goto":
            out = self._stage_goto(args, timeout)
        else:
            out = labctl(device, verb, *args, timeout=timeout)
        if device in ("stage", "robot", "furnace") and isinstance(out.get("state"), dict):
            self.readings[device] = out["state"]
            if device == "stage" and (delay := _cooldown(out["state"])) > 0:
                self.stage_ready_at = time.monotonic() + min(delay, 1.0) + 0.05
        if device == "robot" and verb == "vacuum" and (self.abort.is_set() or self.cancelled()):
            # The command may have changed the cup before pressure was observed.
            self.uncertain = True
        self.guard()
        if not out["ok"]:
            # Do not let the native tool repeat any other failure or unknown command.
            self.abort.set()
            self.uncertain = self.uncertain or out.get("outcome") in {
                "unknown",
                "interrupted",
                "timeout",
            }
            self.failure = self.x.Stop(
                "COMMAND_UNKNOWN" if self.uncertain else "COMMAND_FAILED",
                f"{device} {verb} failed. Check the device before continuing.",
            )
            raise self.failure
        # labctl can return ok=True while the lease is absent or changing hands.
        # Bruce's level 5 setup needs a completed release from this session.
        if verb == "release" and out.get("result") != "released":
            self.abort.set()
            raise self.x.Stop("CONTROL_LOST", "Robot release was not confirmed. Setup stopped.")
        if verb == "state" and device != "furnace" and out.get("mine") is not True:
            self.abort.set()
            raise self.x.Stop("CONTROL_LOST", f"Lost {device} control.")
        if device == "robot" and verb == "vacuum":
            self.suction = args[0] == "suck"
        state = out.get("state") or {}
        if device == "robot" and state:
            self.arm = (
                "alarm"
                if state.get("alarms")
                else {True: "enabled", False: "disabled"}.get(state.get("enabled"), "unknown")
            )
        if device == "stage" and state:
            self.stage = "connected" if state.get("connected") else "unknown"
        return out

    def _concurrent_stage(self, start, sequence):
        # A route failure can skip the tool's join call. Do not drop its lock
        # while a stage command is in flight. Stop new dispatches on either error.
        def move():
            try:
                if callable(sequence):
                    sequence()
                else:
                    self.run.stage_seq(sequence)
            except Exception as exc:
                self.failure = exc
                self.abort.set()
                raise

        join = start(move)
        self.pending.append(join)
        return join

    def _level(self, native):
        self.guard()
        self.emit({"phase": "collision_setup"})
        self.setting_level = True
        try:
            native()  # Bruce's release, approved level 5 script, take and disable.
        finally:
            self.setting_level = False
            self.emit({"phase": "enable"})

    def _note(self, original, text, **fields):
        original(text, **fields)
        if text.startswith("-- ") or text == "chip at":
            self.guard()
            self.emit(
                {
                    "phase": self.run._phase,
                    "chip_at": self.run.st.get("chip_at", "unknown"),
                    "held": self.run.held,
                    "arm": self.arm,
                    "stage": self.stage,
                }
            )

    def _select(self, detect, run):
        chips, image, pose = detect(run)
        d = _unique(self.x, self.payload["chip"], chips)
        # Restrict the native fitter itself to the single fresh candidate.
        return [d], image, pose

    def _free_place(self, native, run, chips):
        import shuffle

        try:
            return native(run, chips)
        except shuffle.Stop as exc:
            # The tray planner uses a different Stop class than chipxfer.
            if not str(exc).startswith("no free place that the twin clears"):
                raise
            raise self.x.Stop("NO_TRAY_PLACE", REVIEW["NO_TRAY_PLACE"]) from exc

    def _match_size(self, fitter, *args):
        fit, taper = fitter(*args)
        wanted = self.payload["chip"]
        if not fit or not (
            abs(fit["size"][0] - wanted["width_mm"]) <= self.x.OURS_WID_TOL
            and abs(fit["size"][1] - wanted["height_mm"]) <= self.x.OURS_LEN_TOL
        ):
            raise self.x.Stop("CHIP_CHANGED", "Chip dimensions changed. Select again.")
        return fit, taper

    def _reference(self, original, run, tag):
        self.guard()
        det, needed = original(run, tag)
        chip = det.get("chip")
        if tag == "ref_recover":
            _check_object(self.x, chip)
            if self.x.classify_trench_chip(run, chip)[0] != "ours":
                raise self.x.Stop("CHIP_UNKNOWN", "Check chip identity with the owner.")
        if tag == "ref_place_resume" and chip is not None:
            raise self.x.Stop("TRENCH_FULL", "The crucible is occupied. Inspect the cup.")
        return det, needed

    def _tray(self):
        import local_pick
        import shuffle

        from vision import wrist_camera

        x, r = self.x, self.run
        if x.pose_class(r.pose()) != "look":
            raise x.Stop("TRAY_POSE", "Move to tray view before selecting a chip.")
        detections, image, pose = r.P.locate_and_frame(r)
        height, width = image.shape[:2]
        chips = []
        for d in detections:
            self.guard()
            if not _eligible(x, r, d):
                continue
            fit, _ = r.P.chipfit(r, image, pose, d)
            if not fit:
                continue
            w, h = fit["size"]
            if not (3.1 <= w <= 3.9 and 7 <= h <= 17.1):
                continue
            px, py = wrist_camera.surface_pixels(
                x.MODEL_498, [fit["centre"]], pose, shuffle.PLATE + local_pick.CHIP_MM
            )[0]
            if 0 <= px < width and 0 <= py < height:
                chips.append(
                    {
                        "id": len(chips) + 1,
                        "x": float(px / width),
                        "y": float(py / height),
                        "width_mm": float(w),
                        "height_mm": float(h),
                        "xy": list(d["xy"]),
                    }
                )
        path = Path(r.out) / "pick_look.jpg"
        if not path.is_file():
            raise x.Stop("TRAY_CAMERA", "Tray image unavailable.")
        self.frame = {"kind": "tray", "path": str(path), "chips": chips}
        return {}

    def _setup(self):
        x = self.x
        bench = x.Bench()
        _configure(x)
        import fast_pick
        import local_pick
        import shuffle

        # All hooks are local to the single-use process. The installation,
        # chipxfer's CLI and the separate wrist operator are left untouched.
        bench.rig.labctl = self.dispatch
        local_pick.vision = lambda *args: self.dispatch("vision", *args, timeout=180)
        fast_pick.RIG["rig"] = bench.rig
        shuffle.VENTED = -25.0  # bench gauge offset, same as chipxfer.main
        native_level = bench.level5
        bench.level5 = lambda: self._level(native_level)
        perception = x.RealPerception()
        native_place = perception.free_place
        perception.free_place = lambda run, chips: self._free_place(native_place, run, chips)
        options = _options(
            x,
            self.action,
            self.payload.get("chip"),
            automatic=self.payload.get("automatic") is True,
        )
        self.run = r = x.Run(options, bench, perception)
        original_note = r.note
        x.NOTE = r.note = lambda text, **kw: self._note(original_note, text, **kw)
        native_stage = r.stage_thread
        r.stage_thread = lambda sequence: self._concurrent_stage(native_stage, sequence)
        if self.action == "in":
            native_frame = perception.locate_and_frame
            native_fit = perception.chipfit
            perception.locate_and_frame = lambda run: self._select(native_frame, run)
            perception.chipfit = lambda *args: self._match_size(native_fit, *args)
        original_ref = x.reference
        x.reference = lambda run, tag: self._reference(original_ref, run, tag)
        return r

    def _check_furnace(self):
        furnace = self.run.B.furnace()
        temperature = furnace.get("pv_c")
        if not furnace.get("connected") or not _number(temperature):
            raise self.x.Stop(
                "PRECHECK_FURNACE", "Furnace temperature unavailable. Check the furnace."
            )
        if temperature > self.run.a.max_furnace_c:
            raise self.x.Stop(
                "PRECHECK_FURNACE_HOT", f"Furnace above {self.run.a.max_furnace_c:g} °C."
            )

    def _at_waypoint(self, state):
        # The tray route has one taught intermediate position. Match it with
        # the same 0.01 rot tolerance as the native stage_is_out test.
        pos = _positions(state)
        return (
            pos.get("insert", math.inf) < self.x.INSERT_OUT
            and abs(pos.get("top", math.inf) - dict(self.x.STAGE_OUT)["top"]) < 0.01
            and abs(pos.get("bottom", math.inf) - self.x.BOTTOM_ROUTE_CLEAR) < 0.01
            and all(m.get("fault") == "none" for m in state["motors"])
        )

    def _prepare_stage(self, stopped):
        x, r = self.x, self.run
        extract = stopped.code == "PRECHECK_INSERT"
        initial = self.readings.get("stage", {})
        reference = _stage_key(initial)
        if not extract and not self._at_waypoint(initial):
            # PRECHECK_STAGE_POS also covers incompatible arm/stage combinations.
            raise stopped
        # Native precheck reports both stage errors before furnace and cup checks.
        self._check_furnace()
        if "cup" in (r.st.get("chip_at"), r.st.get("foreign_at")):
            raise x.Stop("PRECHECK_HELD", REVIEW["PRECHECK_HELD"])
        pressure = r.B.gauge(1)[0]
        if not _number(pressure) or pressure < -60:
            raise x.Stop("PRECHECK_VACUUM", "Check cup pressure before moving the stage.")

        if extract:
            action, axis, target = "extract_insert", "insert", 0
            status = "Extracting"
            solution = "Extract the crucible to 0 rotations."
            message = "Extracting the crucible to 0 rotations. Waiting for the stage."
        else:
            robot = r.B.state()
            if not _ready_arm(robot) or x.pose_class(robot["actual"]) not in ("look", "park"):
                raise x.Stop("PRECHECK_START", "Check the arm position before stage recovery.")
            # Move away from the arm. Native stage_is_in requires Bottom > 2 rot
            # with Insert out. Leave Top fixed and let chipxfer run its normal route.
            action, axis, target = "prepare_stage", "bottom", dict(x.STAGE_IN)["bottom"]
            status = "Preparing"
            solution = f"Move Y from the tray route waypoint to {target:g} rotations."
            message = f"Moving Y to the transfer start at {target:g} rotations."

        pos, state = r.B.stage_state()
        key = _stage_key(state)
        if not key or (initial and key != reference):
            raise x.Stop("PRECHECK_STAGE", "Check the stage and its reference before transfer.")
        if extract and pos["insert"] < x.INSERT_OUT:
            return key
        if not extract and not self._at_waypoint(state):
            raise stopped
        incident = dict(
            code=stopped.code,
            message=stopped.message,
            snapshot=self._snapshot(),
            action=action,
            solution=solution,
        )
        self.emit(
            dict(
                phase=action,
                stage=status,
                message=message,
                incident=dict(incident, outcome="pending", detail="Waiting for the stage."),
            )
        )
        try:
            self._move_stage(axis, target, key)
            self.guard()
            # Confirm the position on a new observation before marking it resolved.
            pos, state = r.B.stage_state()
            self.guard()
            if key != _stage_key(state):
                self.uncertain = True
                raise x.Stop("STAGE_CHANGED", "Stage reference changed. Verify the position.")
            if extract:
                if not pos["insert"] < x.INSERT_OUT:
                    raise x.Stop(stopped.code, "Insert did not reach the extracted position.")
            else:
                positions = _positions(state)
                if (
                    not {"insert", "top", "bottom"} <= positions.keys()
                    or not r.stage_is_in(positions)[0]
                ):
                    raise x.Stop(stopped.code, "Y did not reach the transfer start position.")
        except Exception as exc:
            unknown = self.uncertain or not isinstance(exc, x.Stop) or self.cancelled()
            self.emit(
                {
                    "incident": dict(
                        incident,
                        outcome="unknown" if unknown else "failed",
                        detail=getattr(exc, "message", "Stage move unavailable."),
                    )
                }
            )
            raise
        detail = f"{axis.title()} measured at {pos[axis]:.4f} rotations."
        self.emit(
            dict(
                phase="precheck",
                stage="Extracted" if extract else "Ready",
                message=detail,
                incident=dict(incident, outcome="resolved", detail=detail),
            )
        )
        return key

    def _move_stage(self, axis, target, key):
        instance, revision, epoch = key
        # Full extraction at 0.25 rot/s takes about 113 s. stage_goto times
        # out at 90 s and can retry. Submit each guarded absolute move once.
        response = self.dispatch(
            "stage",
            "call",
            "move_to_position_guarded",
            f"motor={axis}",
            f"position={target}",
            "speed=0.25",
            f"stop_epoch={epoch}",
            f"expected_instance={json.dumps(instance)}",
            f"expected_reference_revision={revision}",
            "--timeout",
            "170",
            timeout=190,
        )
        if response.get("outcome") != "ok" or _stage_key(response.get("state") or {}) != key:
            self.uncertain = True
            code = "EXTRACTION_UNKNOWN" if axis == "insert" else "STAGE_UNKNOWN"
            raise self.x.Stop(code, f"{axis.title()} travel unconfirmed. Inspect the stage.")

    def _precheck(self):
        x, r = self.x, self.run
        direction = DIRECTIONS.get(self.action, "to-crucible")
        allowed = {"PRECHECK_INSERT", "PRECHECK_STAGE_POS"} if self.action in DIRECTIONS else set()
        key = None
        while True:
            self.guard()
            try:
                result = x.precheck(r, direction)
            except x.Stop as exc:
                if exc.code not in allowed:
                    raise
                if key and key != _stage_key(self.readings.get("stage", {})):
                    raise x.Stop(
                        "STAGE_CHANGED", "Stage reference changed before transfer."
                    ) from exc
                allowed.remove(exc.code)
                if exc.code == "PRECHECK_STAGE_POS":
                    allowed.clear()
                key = self._prepare_stage(exc)
                continue
            self.guard()
            if key and key != _stage_key(self.readings.get("stage", {})):
                raise x.Stop("STAGE_CHANGED", "Stage reference changed before transfer.")
            return result

    def _resume_key(self, code):
        """Narrow native resume to the same stopped alignment over the same trench."""
        r = self.run
        record = r.st.get("run") or {}
        loading = record.get("cmd") == DIRECTIONS["in"]
        if (
            record.get("cmd") not in DIRECTIONS.values()
            or record.get("phase") != ("place" if loading else "recover")
            or code not in {"SERVO", "HELD_READING" if loading else "CUP_READING"}
            or r.held is not loading
            or r.st.get("chip_at") != ("cup" if loading else "trench")
            or r.st.get("foreign_at")
            or not r.st.get("last_ref")
            or not record.get("goal")
        ):
            return None
        robot = self.readings.get("robot", {})
        stage = self.readings.get("stage", {})
        key = _stage_key(stage)
        pos = _positions(stage)
        last = robot.get("last_command") or {}
        pressure = (robot.get("pressure") or {}).get("gauge_hpa")
        if (
            not key
            or not {"insert", "top", "bottom"} <= pos.keys()
            or not r.stage_is_out(pos)[0]
            or any(m.get("fault") != "none" for m in stage["motors"])
            or not _ready_arm(robot)
            or not robot.get("enabled")
            or not robot.get("instance")
            or last.get("result") != "ok"
            or not last.get("id")
            or self.x.pose_class(robot["actual"], record["goal"]) != "trench_hover"
            or not _number(pressure)
        ):
            return None
        import shuffle

        if (loading and pressure >= shuffle.HOLD) or (not loading and pressure < -60):
            return None
        return dict(code=code, stage=key, robot=robot["instance"], command=last["id"])

    def _check_auto_resume(self, snap):
        expected = snap.get("panel_auto")
        code = snap["stopped"]["code"]
        # Reacquire observations inside the same bench lock. Never rely on
        # cached measurements while the agent was deciding.
        self._check_furnace()
        self.run.B.stage_state()
        self.run.B.state()
        self.run.held = snap["cmd"] == DIRECTIONS["in"]
        if not expected or expected != self._resume_key(code):
            raise self.x.Stop("RESUME_NOT_SAFE", "Check the stopped alignment and cup pressure.")
        self.auto_resume = expected

    def _execute(self):
        x, r = self.x, self.run
        self.guard()
        if self.action == "tray":
            return self._tray()
        if self.action == "inspect":
            if x.pose_class(r.pose()) != "park" or not r.stage_is_out()[0]:
                raise x.Stop(
                    "CRUCIBLE_POSE", "Cannot inspect here. Start Out to position the view."
                )
            # A stationary inspection must leave the original resume state intact.
            r.P.open(r)
            r.perc_open = True
            save = x.save_state
            try:
                x.save_state = lambda state: None
                det, _ = x.reference(r, "inspection")
            finally:
                x.save_state = save
            _check_object(x, det.get("chip"))
            if x.classify_trench_chip(r, det["chip"])[0] != "ours":
                raise x.Stop("CHIP_UNKNOWN", "Check chip identity with the owner.")
            return {}
        if self.action == "resume":
            snap = _consume_resume(x, r, self.payload)
            if self.payload.get("automatic") is True:
                self._check_auto_resume(snap)
            self.started = True
            r.P.open(r)
            r.perc_open = True
            with r.phase("resume"):
                return x.cmd_resume(r, snap)

        start, out = self._precheck()
        self.guard()
        if self.action == "prepare" and start == "look":
            return self._tray()
        self.started = True
        r.st["run"] = {"cmd": r.a.cmd}
        r.P.open(r)
        r.perc_open = True
        if out and start == "park":
            with r.phase("camera_check"):
                r.P.capture(os.path.join(r.out, "t_cam_start.jpg"))
                r.P.cam_check(r, "start")
        if self.action == "prepare":
            with r.phase("enable"):
                r.level5_once()
                r.take_enable()
            with r.phase("park_to_look"):
                if out:
                    x.stage_in_then_route(r, lambda: x.park_to_look(r))
                else:
                    x.park_to_look(r)
            r.end_arm()
            return self._tray()
        if self.action == "in":
            return x.cmd_to_crucible(r, start, out)
        if self.action == "out":
            return x.cmd_to_tray(r, start, out)
        raise ValueError("Unsupported transfer action")

    def _image(self):
        if self.frame:
            return self.frame
        path = getattr(self.run.P, "last_path", None)
        if not path or not Path(path).is_file():
            return None
        image = Path(path)
        top = image.with_name(image.stem + "_topview.jpg")
        return {
            "kind": "placement" if image.stem == "t_pl_after" else "crucible",
            "path": str(top if top.is_file() else image),
            "chips": [],
        }

    def _outcome(self, result, stop):
        r = self.run
        token = None
        automatic = None
        code = stop.code if stop else ""
        if code == "CHIP_CHANGED":
            photo = Path(r.out) / "pick_look.jpg"
            if photo.is_file():
                self.frame = {"kind": "tray", "path": str(photo), "chips": []}
        record = r.st.get("run", {})
        if self.started:
            if stop:
                if (
                    self.action in DIRECTIONS
                    and stop.resume
                    and record.get("phase") in ("place", "recover")
                    and not self.uncertain
                    and not self.cancelled()
                ):
                    token = secrets.token_hex(16)
                    record["panel_resume"] = token
                    record["panel_origin"] = record.get("out")
                    automatic = self._resume_key(code)
                    if automatic:
                        record["panel_auto"] = automatic
                record["stopped"] = {
                    "code": code,
                    "message": stop.message,
                    "resume": token is not None,
                }
            else:
                record["phase"] = "done"
                record.pop("stopped", None)
            self.x.save_state(r.st)
        if result and "placed" in result and not result["placed"]:
            # place_in_trench may discard the returned measurements. Use the
            # observations that this same placement saved under the native lock.
            result["placed"] = (r.st.get("chip") or {}).get("result")
        where = r.st.get("chip_at", "unknown")
        held = r.held if self.started else None
        if code in {"HOLD_LOST", "WEAK_HOLD", "NO_VENT"} or self.uncertain:
            where, held = "unknown", None
        elif stop and self.suction and not held:
            where, held = "unknown", None
            self.uncertain = True
        status = "unknown" if self.uncertain else ("stopped" if stop else "done")
        messages = {
            "tray": "Select a chip from the tray.",
            "prepare": "Select a chip from the tray.",
            "inspect": "Chip visible in the crucible. No motion requested.",
            "in": "Transfer ended. Review the placement image.",
            "out": "Released at tray. Final position has not been visually verified.",
        }
        direction = self.payload.get("direction") if self.action == "resume" else self.action
        message = REVIEW.get(code, stop.message) if stop else messages[direction]
        if self.frame and not self.frame["chips"] and not stop:
            message = "No eligible chip visible on the tray."
        response = {
            "status": status,
            "code": code,
            "message": message,
            "chip_at": where,
            "held": held,
            "arm": self.arm,
            "stage": self.stage,
            "frame": self._image(),
            "result": result or {},
            "snapshot": self._snapshot(),
            "resume_allowed": bool(token),
            "auto_resume_allowed": automatic is not None,
            "token": token,
        }
        r.log["summary"] = {
            "outcome": status,
            "chip_at": where,
            "cmd": r.a.cmd,
            "result": result,
            "timing_s": r.timing,
            "stop": record.get("stopped") if stop else None,
        }
        r.note("Console transfer ended", status=status)
        return response

    def perform(self):
        x = self.x
        if not all(x.lock_free(path) for path in x.OTHER_LOCKS):
            raise x.Stop("PRECHECK_BENCH_BUSY", "Another bench operation is using the equipment.")
        r = self._setup()
        result = stop = None
        try:
            result = self._execute()
            self.guard()
        except x.Stop as exc:
            stop = exc
        except Exception:
            self.uncertain = True
            stop = x.Stop("BENCH_ERROR", "Unexpected bench result. Inspect the equipment.")
        finally:
            self.abort.set()
            for join in self.pending:
                with contextlib.suppress(Exception):
                    join()
            if r.perc_open:
                with contextlib.suppress(Exception):
                    r.P.close(r)
        return self._outcome(result, stop)


def run(action, payload, emit, cancelled):
    """One trusted coordinator request. Only stored detections can supply tray X/Y."""
    import fcntl

    if action not in ("status", "prepare", "tray", "inspect", "in", "out", "resume"):
        raise ValueError("Unsupported transfer action")
    x = _load()
    if action == "status":
        state = x.load_state()
        return {
            "status": "done",
            "chip_at": "cup"
            if state.get("foreign_at") == "cup"
            else state.get("chip_at", "unknown"),
            "saved_at": Path(x.STATE).stat().st_mtime if Path(x.STATE).is_file() else None,
        }
    with open(x.LOCK, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status": "stopped", "code": "BUSY", "message": "Another transfer is active."}
        try:
            return Job(x, action, payload, emit, cancelled).perform()
        except x.Stop as stop:
            return {"status": "stopped", "code": stop.code, "message": stop.message}
