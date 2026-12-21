"""Exercise the trusted worker boundary with no installed bench or device calls."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as Record

import pytest

from orchestrator.agent import Agent, parse_params
from orchestrator.agent_cli import _parser

spec = importlib.util.spec_from_file_location(
    "chip_transfer_bench", Path(__file__).parents[1] / "scripts" / "chip_transfer_bench.py"
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class Stop(Exception):
    def __init__(self, code, message, resume=False):
        self.code, self.message, self.resume = code, message, resume
        super().__init__(code)


@pytest.fixture()
def job(monkeypatch):
    monkeypatch.setattr(bench, "labctl", lambda *a, **k: pytest.fail("unexpected labctl"))
    x = Record(
        Stop=Stop,
        RELEASE=13.2,
        FURNACE_MAX_C=50,
        OURS_POS_TOL=2,
        OURS_WID_TOL=0.6,
        OURS_LEN_TOL=1.5,
        TRAY_REACH_MIN=200,
        TRAY_X_MIN=-90,
        FOREIGN_TRAY_R=6,
        save_state=lambda st: None,
    )
    selected = {"chip": {"xy": [3, -300], "width_mm": 3.2, "height_mm": 12.3}}
    return bench.Job(x, "in", selected, lambda event: None, lambda: False)


def test_private_transport_is_bound_to_test_console_and_session(monkeypatch):
    def fake_subprocess(args, **kwargs):
        assert args[:5] == ["sudo", "-n", "labctl", "stage", "state"]
        assert args[5:] == ["--session", "chip-transfer", "--url", "http://127.0.0.2:8872/lab/"]
        assert kwargs["timeout"] == 8
        return Record(stdout='{"ok":true,"mine":true}')

    monkeypatch.setattr(subprocess, "run", fake_subprocess)
    assert bench.labctl("stage", "state", timeout=8)["mine"]
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Record(stdout="bad"))
    assert bench.labctl("robot", "state")["outcome"] == "unknown"


def test_selected_chip_is_not_replaced_by_a_neighbor(job):
    chip = job.payload["chip"]
    options = bench._options(job.x, "in", chip)
    assert options.chip == "3,-300"
    assert options.no_foreign_removal and not options.no_level5
    assert not options.force and not options.take_foreign
    near = {"xy": [4, -300]}
    other = {"xy": [10, -300]}
    candidates, _, _ = job._select(lambda r: ([other, near], None, []), None)
    assert candidates == [near]
    for changes in ([], [other], [{"xy": [6, -300]}], [near, {"xy": [9, -300]}]):
        with pytest.raises(Stop, match="CHIP_CHANGED"):
            bench._unique(job.x, chip, changes)
    with pytest.raises(Stop, match="CHIP_CHANGED"):
        job._match_size(lambda: ({"size": [3.2, 16]}, 0))


def test_tray_filters_unreachable_and_foreign_chips(job):
    run = Record(st={"foreign_chips": [{"tray_xy": [4, -302]}]})
    d = {"xy": [3, -300], "size": [3.2, 12.3]}
    assert not bench._eligible(job.x, run, d)
    assert not bench._eligible(job.x, run, dict(d, xy=[0, -100]))
    assert not bench._eligible(job.x, run, dict(d, xy=[-95, -315]))
    assert bench._eligible(job.x, run, dict(d, xy=[0, -320]))


@pytest.mark.parametrize(
    "chip,code",
    [
        (None, "NO_TRENCH_CHIP"),
        ({"length": 5.5, "width": 3.2}, "NON_PICKABLE"),
        ({"length": 14, "width": 3.8}, "NON_PICKABLE"),
        ({}, "NON_PICKABLE"),
        ({"length": 14, "width": 3.2}, "CHIP_UNKNOWN"),
    ],
)
def test_inspection_distinguishes_missing_unsuitable_and_unidentified(job, chip, code):
    job.x.classify_trench_chip = lambda *args: ("foreign", {})

    def detect(run, tag):
        return {"chip": chip}, False

    with pytest.raises(Stop, match=code):
        job._reference(detect, None, "ref_recover")
    if chip is not None:
        with pytest.raises(Stop, match="TRENCH_FULL"):
            job._reference(detect, None, "ref_place_resume")


def test_failed_camera_check_is_never_empty(job):
    def detect(run, tag):
        raise Stop("CAMERA_MOVED", "Check camera")

    with pytest.raises(Stop, match="CAMERA_MOVED"):
        job._reference(detect, None, "ref_recover")


def test_pose_requests_never_move_the_arm(job):
    job.x.pose_class = lambda pose: "look"
    job.run = Record(pose=lambda: [1, 2, 3, 4])
    job.action = "inspect"
    with pytest.raises(Stop, match="CRUCIBLE_POSE"):
        job._execute()


@pytest.mark.parametrize("action", ["inspect", "resume"])
def test_automatic_actions_cannot_change_camera_calibration(job, action):
    assert bench._options(job.x, action, None, automatic=True).no_auto_camcal
    assert not bench._options(job.x, action, None).no_auto_camcal


def test_no_automatic_retake_after_loss_or_duplicated_stage_call(job, monkeypatch):
    calls = []

    def send(*args, **kwargs):
        calls.append(args)
        return {"ok": False, "outcome": "unknown"}

    monkeypatch.setattr(bench, "labctl", send)
    with pytest.raises(Stop, match="COMMAND_UNKNOWN"):
        job.dispatch("stage", "goto", "bottom", "1")
    with pytest.raises(Stop, match="COMMAND_UNKNOWN"):
        job.dispatch("stage", "goto", "bottom", "1")
    assert calls == [("stage", "goto", "bottom", "1")]
    assert job.uncertain


@pytest.fixture
def cooldown(job, monkeypatch):
    state = dict(connected=True, instance="s", reference_revision=44, stop_epoch=8)
    clock = Record(now=0.0, events=[], calls=[], state=state)
    job.readings["stage"] = state.copy()
    job.emit = clock.events.append
    monkeypatch.setattr(bench, "time", Record(monotonic=lambda: clock.now))
    monkeypatch.setattr(job.abort, "wait", lambda s: setattr(clock, "now", clock.now + s))

    # Use the labctl client's actual HTTP refusal envelope.
    def request(path, data=None):
        if path.endswith("heartbeat"):
            return 200, {"control": []}
        if "/state/" in path:
            return 200, {"state": state}
        assert path.endswith("/command/stage")
        return 409, {"outcome": "refused", "error": "Wait for the stage cooldown to finish."}

    client = Agent("http://example.invalid", http=Record(request=request))
    clock.refused = client.call("stage", "move_to_position", {"motor": "top", "position": 0.2854})
    clock.done = dict(ok=True, outcome="ok", state=state)
    clock.fresh = dict(ok=True, mine=True, state=state)
    clock.replies = [clock.refused, clock.fresh, clock.done]

    def send(*args, timeout):
        clock.calls.append((clock.now, args, timeout))
        return clock.replies.pop(0)

    monkeypatch.setattr(bench, "labctl", send)
    return clock


def test_next_axis_waits_for_bottom_cooldown_even_after_partial_pause(job, cooldown):
    c = cooldown
    c.replies = [
        dict(c.done, state=dict(c.state, motors=[{"id": "bottom", "cooldown": 1}])),
        c.done,
    ]
    job.dispatch("stage", "goto", "bottom", "0.6")
    c.now = 0.5
    job.dispatch("stage", "goto", "top", "0.2854")
    assert 1 <= c.calls[-1][0] <= 1.1
    assert len(c.calls) == 2 and not c.events


@pytest.mark.parametrize("direction", ["in", "out"])
def test_refused_cooldown_waits_and_retries_same_absolute_target(job, cooldown, direction):
    c = cooldown
    job.action = direction
    request = ("stage", "goto", "top", "0.2854", "--timeout", "90", "--speed", "0.4")
    assert job.dispatch(*request, timeout=150) == c.done
    assert [call[1] for call in c.calls] == [request, ("stage", "state"), request]
    assert c.calls[1][0] >= 1 and c.calls[-1][2] == 150
    assert [e["incident"]["outcome"] for e in c.events] == ["pending", "resolved"]
    assert not job.abort.is_set()


@pytest.mark.parametrize("reason", ["epoch", "revision", "instance", "fault", "lost", "cancel"])
def test_stop_or_state_change_during_cooldown_never_replays(job, cooldown, reason):
    c = cooldown
    if reason == "cancel":
        job.cancelled = lambda: c.now >= 0.1
    elif reason == "lost":
        c.fresh["mine"] = False
    else:
        field = {"epoch": "stop_epoch", "revision": "reference_revision"}.get(reason, reason)
        c.state[field] = 99
    with pytest.raises(Stop):
        job.dispatch("stage", "goto", "bottom", "0.6")
    assert len([call for call in c.calls if call[1][1] == "goto"]) == 1
    if reason == "cancel":
        assert c.now < 0.2


@pytest.mark.parametrize("outcome", ["refused", "unknown"])
def test_retry_is_bounded_and_lost_reply_remains_unknown(job, cooldown, outcome):
    c = cooldown
    c.replies[-1] = dict(c.refused, outcome=outcome)
    with pytest.raises(Stop):
        job.dispatch("stage", "goto", "top", "0.2854")
    assert not c.replies and job.abort.is_set()
    assert job.uncertain == (outcome == "unknown")
    assert c.events[-1]["incident"]["outcome"] == ("unknown" if job.uncertain else "failed")


@pytest.mark.parametrize("reason", ["fault", "command_id", "timeout", "relative", "robot"])
def test_other_refusals_do_not_get_cooldown_retry(job, cooldown, reason):
    c = cooldown
    if reason == "fault":
        c.refused["error"]["message"] = "Stage is locked."
    elif reason == "command_id":
        c.refused["command_id"] = "admitted"
    elif reason == "timeout":
        c.refused["outcome"] = "timeout"
    with pytest.raises(Stop):
        job.dispatch(
            "robot" if reason == "robot" else "stage",
            "move" if reason == "relative" else "goto",
            "top",
            "0.2854",
        )
    assert len(c.calls) == 1 and not c.events


@pytest.fixture()
def extraction(job, monkeypatch):
    case = Record(
        pos={"insert": 28.189},
        stage={"connected": True, "stop_epoch": 5, "instance": "0012", "reference_revision": 44},
        furnace={"connected": True, "pv_c": 50.0},
        pressure=0,
        events=[],
        commands=[],
        checks=[],
    )
    job.run = Record(
        B=Record(
            furnace=lambda: case.furnace,
            gauge=lambda count: [case.pressure],
            stage_state=lambda: (case.pos, case.stage),
        ),
        a=Record(max_furnace_c=50),
        st={},
    )
    job.x.INSERT_OUT = 0.05
    job.emit = case.events.append

    def precheck(run, direction):
        case.checks.append((direction, case.pos["insert"]))
        if case.pos["insert"] >= job.x.INSERT_OUT:
            raise Stop("PRECHECK_INSERT", "still in")
        return "look", False

    def send(*args, timeout):
        opts = _parser().parse_args([*args, "--session", bench.SESSION, "--url", bench.CONSOLE])
        assert (opts.group, opts.verb, opts.action) == ("stage", "call", "move_to_position_guarded")
        assert not opts.no_wait and 28.189 / 0.25 < opts.timeout < timeout < 210
        case.commands.append(parse_params(opts.params))
        case.pos["insert"] = 0
        return {"ok": True, "outcome": "ok", "state": case.stage}

    job.x.precheck = precheck
    monkeypatch.setattr(bench, "labctl", send)
    return case


@pytest.mark.parametrize("action", ["in", "out"])
@pytest.mark.parametrize("position", [0.05, 28.189])
def test_extract_once_then_continue_original_transfer(job, extraction, action, position):
    job.action = action
    extraction.pos["insert"] = position
    original = job.payload.copy()
    assert job._precheck() == ("look", False)
    assert job.payload == original
    direction = bench.DIRECTIONS[action]
    assert extraction.checks == [(direction, position), (direction, 0)]
    assert [e["phase"] for e in extraction.events] == ["extract_insert", "precheck"]
    assert extraction.commands == [
        dict(
            motor="insert",
            position=0,
            speed=0.25,
            stop_epoch=5,
            expected_instance="0012",
            expected_reference_revision=44,
        )
    ]


def test_no_extraction_for_tray_setup_or_already_out(job, extraction):
    job.action = "prepare"
    with pytest.raises(Stop, match="PRECHECK_INSERT"):
        job._precheck()
    job.action = "out"
    extraction.pos["insert"] = 0.049
    assert job._precheck() == ("look", False)
    assert not extraction.commands and not extraction.events


@pytest.mark.parametrize("reason", ["hot", "disconnected", "held", "vacuum", "busy", "reference"])
def test_no_extraction_with_failed_preconditions(job, extraction, reason):
    if reason == "hot":
        extraction.furnace["pv_c"] = 50.01
    if reason == "disconnected":
        extraction.furnace["connected"] = False
    if reason == "held":
        job.run.st["chip_at"] = "cup"
    if reason == "vacuum":
        extraction.pressure = -61
    if reason == "busy":
        extraction.stage["busy"] = True
    if reason == "reference":
        del extraction.stage["reference_revision"]
    with pytest.raises(Stop, match="PRECHECK"):
        job._precheck()
    assert not extraction.commands


@pytest.mark.parametrize("condition", ["stop", "ambiguous", "refused", "changed", "still_in"])
def test_extraction_does_not_retry_or_start_arm(job, extraction, condition, monkeypatch):
    def send(*args, **kwargs):
        extraction.commands.append(args)
        if condition == "stop":
            job.cancelled = lambda: True
        if condition in {"ambiguous", "refused"}:
            return {"ok": False, "outcome": "unknown" if condition == "ambiguous" else "rejected"}
        state = extraction.stage.copy()
        if condition == "changed":
            state["reference_revision"] += 1
        return {"ok": True, "outcome": "ok", "state": state}

    monkeypatch.setattr(bench, "labctl", send)
    with pytest.raises(Stop):
        job._execute()
    assert not job.started and len(extraction.commands) == 1
    assert job.uncertain == (condition in {"ambiguous", "changed"})


def test_operator_owns_leases_except_native_collision_setup(job, monkeypatch):
    calls, phases = [], []

    def send(*args, **kwargs):
        calls.append(args)
        if args == ("robot", "release"):
            return {"ok": True, "result": "released"}
        return {"ok": True, "mine": True}

    monkeypatch.setattr(bench, "labctl", send)
    job.emit = phases.append
    job.dispatch("stage", "take")
    job.dispatch("vision", "release")
    job._level(lambda: (job.dispatch("robot", "release"), job.dispatch("robot", "take")))
    assert calls == [("stage", "state"), ("robot", "release"), ("robot", "take")]
    assert phases == [{"phase": "collision_setup"}, {"phase": "enable"}]
    job.cancelled = lambda: True
    with pytest.raises(Stop, match="CANCELLED"):
        job.dispatch("robot", "move")
    assert len(calls) == 3


@pytest.mark.parametrize("result", [None, "not-held", "taking", "releasing"])
def test_collision_setup_needs_completed_robot_release(job, monkeypatch, result):
    def send(*args, **kwargs):
        assert args == ("robot", "release")
        return {"ok": True, "result": result}

    def native():
        job.dispatch("robot", "release")
        pytest.fail("collision setup ran without a confirmed release")

    monkeypatch.setattr(bench, "labctl", send)
    with pytest.raises(Stop, match="CONTROL_LOST"):
        job._level(native)
    assert job.abort.is_set()


def test_no_safe_tray_spot_preserves_held_chip(job, monkeypatch):
    class PlannerStop(Exception):
        pass

    monkeypatch.setitem(sys.modules, "shuffle", Record(Stop=PlannerStop))
    job.run = Record(
        a=Record(cmd="to-tray"),
        st={"chip_at": "cup", "run": {"phase": "drop"}},
        held=True,
        P=Record(),
        log={},
        timing={},
        note=lambda *a, **kw: None,
    )
    job.action, job.started = "out", True

    def full(run, chips):
        raise PlannerStop("no free place that the twin clears: []")

    with pytest.raises(Stop, match="NO_TRAY_PLACE") as caught:
        job._free_place(full, job.run, [])
    result = job._outcome(None, caught.value)
    assert result["status"] == "stopped"
    assert result["held"] is True and result["chip_at"] == "cup"
    assert not result["resume_allowed"]

    def unrelated(run, chips):
        raise PlannerStop("other failure")

    with pytest.raises(PlannerStop):
        job._free_place(unrelated, job.run, [])


@pytest.mark.parametrize("operation", ["suck", "off"])
def test_cancel_during_vacuum_is_an_unknown_hold(job, monkeypatch, operation):
    def send(*args, **kwargs):
        job.cancelled = lambda: True
        return {"ok": True}

    monkeypatch.setattr(bench, "labctl", send)
    with pytest.raises(Stop, match="CANCELLED"):
        job.dispatch("robot", "vacuum", operation)
    assert job.uncertain


def test_pressure_loss_and_unknown_command_override_stale_chip_record(job):
    job.run = Record(
        a=Record(cmd="to-crucible"),
        st={"chip_at": "cup", "run": {"phase": "place"}},
        held=True,
        P=Record(),
        log={},
        timing={},
        note=lambda *a, **kw: None,
    )
    job.started = True
    for code in ("HOLD_LOST", "WEAK_HOLD", "NO_VENT"):
        result = job._outcome(None, Stop(code, "Review"))
        assert not result["resume_allowed"]
        assert result["held"] is None
        assert result["chip_at"] == "unknown"


def test_recovery_bound_to_one_operator_action_and_one_run(job):
    job.run = Record(
        a=Record(cmd="to-crucible"),
        st={"chip_at": "cup", "run": {"cmd": "to-crucible", "phase": "place", "out": "original"}},
        held=True,
        P=Record(),
        log={},
        timing={},
        note=lambda *a, **kw: None,
    )
    job.started = True
    stop = Stop("HELD_READING", "Cup unclear", True)
    result = job._outcome(None, stop)
    assert result["resume_allowed"] and result["token"]
    payload = {"direction": "in", "token": result["token"]}
    job.run.st["run"]["out"] = "other"
    with pytest.raises(Stop, match="RESUME_NOT_SAFE"):
        bench._consume_resume(job.x, job.run, payload)
    job.run.st["run"]["out"] = "original"
    for stale in (dict(payload, direction="out"), dict(payload, token="different")):
        with pytest.raises(Stop, match="RESUME_NOT_SAFE"):
            bench._consume_resume(job.x, job.run, stale)
    bench._consume_resume(job.x, job.run, payload)
    with pytest.raises(Stop, match="RESUME_NOT_SAFE"):
        bench._consume_resume(job.x, job.run, payload)
    job.action, job.payload = "resume", payload
    assert job._outcome(None, stop)["resume_allowed"] is False


@pytest.fixture()
def route(job, monkeypatch):
    """Network-free observations including the measured intermediate position."""
    monkeypatch.setitem(sys.modules, "shuffle", Record(HOLD=-350.0))
    readings = dict(bottom=0.598876953125, top=0.28662109375, insert=0.0009765625)
    motors = {
        axis: dict(
            id=axis, position=value, telemetry_fresh=True, reference_valid=True, fault="none"
        )
        for axis, value in readings.items()
    }
    stage = dict(
        connected=True,
        instance="stage",
        reference_revision=44,
        stop_epoch=454,
        motors=list(motors.values()),
    )
    robot = dict(
        connected=True,
        feedback_fresh=True,
        enabled=True,
        instance="arm",
        actual=[291.6, -70.49, 110, -90],
        pressure={"gauge_hpa": -12.5},
        last_command={"id": "arm:123", "result": "ok"},
    )
    case = Record(
        stage=stage,
        robot=robot,
        motors=motors,
        events=[],
        calls=[],
        pose="park",
        checks=0,
        moved=True,
        furnace=dict(connected=True, pv_c=22),
    )
    job.emit = case.events.append
    job.x.STAGE_IN = [("top", 2.0168), ("bottom", 2.3916)]
    job.x.STAGE_OUT = [("bottom", 0.1101), ("top", 0.2854)]
    job.x.BOTTOM_ROUTE_CLEAR = 0.6
    job.x.INSERT_OUT = 0.05
    job.x.pose_class = lambda *args: case.pose
    states = {"robot": robot, "stage": stage, "furnace": case.furnace}

    def dispatch(device, verb, *args, timeout):
        if verb == "state":
            return dict(ok=True, mine=True, state=states[device])
        if device == "robot":
            case.calls.append(verb)
            return dict(ok=True, outcome="ok", state=robot)
        assert (device, verb, args[0]) == ("stage", "call", "move_to_position_guarded")
        opts = _parser().parse_args([device, verb, *args])
        params = parse_params(opts.params)
        case.calls.append(params)
        if case.moved:
            motors[params["motor"]]["position"] = params["position"]
        return dict(ok=True, outcome="ok", state=stage)

    def stage_state():
        state = job.dispatch("stage", "state")["state"]
        return {m["id"]: m["position"] for m in state["motors"]}, state

    def precheck(r, direction):
        case.checks += 1
        pos, _ = r.B.stage_state()
        if pos["insert"] >= 0.05:
            raise Stop("PRECHECK_INSERT", "Extract first.")
        if not r.stage_is_in(pos)[0]:
            raise Stop("PRECHECK_STAGE_POS", "Unknown starting configuration.")
        return case.pose, False

    job.x.precheck = precheck
    monkeypatch.setattr(bench, "labctl", dispatch)
    job.run = Record(
        a=Record(max_furnace_c=50, cmd="to-crucible"),
        B=Record(
            state=lambda: job.dispatch("robot", "state")["state"],
            furnace=lambda: job.dispatch("furnace", "state")["state"],
            stage_state=stage_state,
            gauge=lambda n: [robot["pressure"]["gauge_hpa"]] * n,
        ),
        stage_is_in=lambda p: (p["bottom"] > 2 and p["insert"] < 0.05, p),
        stage_is_out=lambda p: (
            abs(p["bottom"] - 0.1101) < 0.01
            and abs(p["top"] - 0.2854) < 0.01
            and p["insert"] < 0.05,
            p,
        ),
        st={},
        P=Record(),
        note=lambda *a, **k: None,
        log={},
        timing={},
    )
    return case


@pytest.mark.parametrize("action", ["in", "out"])
@pytest.mark.parametrize("pose", ["look", "park"])
def test_stage_waypoint_completes_y_and_rechecks_original_direction(job, route, action, pose):
    job.action, route.pose = action, pose
    assert job._precheck() == (pose, False)
    assert route.checks == 2
    assert route.calls == [
        dict(
            motor="bottom",
            position=2.3916,
            speed=0.25,
            stop_epoch=454,
            expected_instance="stage",
            expected_reference_revision=44,
        )
    ]
    first, final = (e["incident"] for e in route.events)
    assert (first["code"], first["action"]) == ("PRECHECK_STAGE_POS", "prepare_stage")
    assert (first["outcome"], final["outcome"]) == ("pending", "resolved")
    assert "2.3916" in final["detail"]
    assert first["snapshot"] == {
        "stage_y_rot": 0.598876953125,
        "stage_x_rot": 0.28662109375,
        "insert_rot": 0.0009765625,
        "arm_x_mm": 291.6,
        "arm_y_mm": -70.49,
        "arm_z_mm": 110,
        "arm_r_deg": -90,
        "pressure_hpa": -12.5,
        "furnace_c": 22,
    }


def test_extraction_can_reveal_route_waypoint_once(job, route):
    route.motors["insert"]["position"] = 28.189
    assert job._precheck() == ("park", False)
    assert route.checks == 3
    assert [c["motor"] for c in route.calls] == ["insert", "bottom"]
    assert [e["incident"]["outcome"] for e in route.events] == ["pending", "resolved"] * 2
    assert route.events[0]["incident"]["code"] == "PRECHECK_INSERT"


@pytest.mark.parametrize(
    "reason",
    [
        "unrecognized_y",
        "wrong_x",
        "stage_out",
        "unknown_pose",
        "stale",
        "arm_alarm",
        "bad_pressure",
        "hot",
        "stage_fault",
        "changed_reference",
        "other_action",
    ],
)
def test_no_waypoint_motion_outside_preconditions(job, route, reason):
    if reason == "unrecognized_y":
        route.motors["bottom"]["position"] = 0.8
    elif reason == "wrong_x":
        route.motors["top"]["position"] = 0.32
    elif reason == "stage_out":
        route.motors["bottom"]["position"] = 0.1101
        route.pose = "look"
    elif reason == "unknown_pose":
        route.pose = "other"
    elif reason == "stale":
        route.robot["feedback_fresh"] = False
    elif reason == "arm_alarm":
        route.robot["alarms"] = ["alarm"]
    elif reason == "bad_pressure":
        route.robot["pressure"]["gauge_hpa"] = -370
    elif reason == "hot":
        route.furnace["pv_c"] = 55
    elif reason == "stage_fault":
        route.motors["top"]["fault"] = "direction"
    elif reason == "changed_reference":

        def switch():
            route.stage["reference_revision"] += 1
            return route.robot

        job.run.B.state = switch
    elif reason == "other_action":
        job.action = "prepare"
    with pytest.raises(Stop):
        job._precheck()
    assert not route.calls


def test_waypoint_rejected_if_measurement_did_not_change(job, route):
    route.moved = False
    with pytest.raises(Stop, match="PRECHECK_STAGE_POS"):
        job._precheck()
    assert len(route.calls) == 1
    assert route.events[-1]["incident"]["outcome"] == "failed"


def eligible_resume(job, route, action, code):
    job.started, job.action = True, action
    route.motors["bottom"]["position"] = 0.1101
    route.pose = "trench_hover"
    route.robot["actual"] = [382.0, -90.6, 16.5, -90]
    job.run.a.cmd = bench.DIRECTIONS[action]
    job.run.held = action == "in"
    if job.run.held:
        route.robot["pressure"]["gauge_hpa"] = -460.0
    job.run.st = {
        "last_ref": {"path": "ref"},
        "run": dict(
            phase="place" if job.run.held else "recover",
            cmd=job.run.a.cmd,
            out="run-a",
            goal=[382.0, -90.6],
        ),
        "chip_at": "cup" if job.run.held else "trench",
    }
    job.run.B.state()
    job.run.B.stage_state()
    result = job._outcome(None, Stop(code, "Alignment", True))
    assert result["resume_allowed"]
    job.started, job.action = False, "resume"
    job.payload = dict(direction=action, token=result["token"], automatic=True)
    return result


@pytest.mark.parametrize(
    "action,code",
    [
        ("in", "SERVO"),
        ("in", "HELD_READING"),
        ("out", "CUP_READING"),
        ("out", "SERVO"),
    ],
)
def test_automatic_resume_tied_to_same_alignment(job, route, action, code):
    result = eligible_resume(job, route, action, code)
    assert result["auto_resume_allowed"] is True
    assert result["snapshot"]["arm_y_mm"] == -90.6
    snap = bench._consume_resume(job.x, job.run, job.payload)
    job._check_auto_resume(snap)
    assert not route.calls
    job.dispatch("robot", "move")
    assert route.calls == ["move"]
    with pytest.raises(Stop, match="RESUME_NOT_SAFE"):
        bench._consume_resume(job.x, job.run, job.payload)


@pytest.mark.parametrize(
    "reason",
    [
        "stage",
        "reference",
        "stop",
        "pose",
        "pressure",
        "pressure_late",
        "disabled",
        "command",
        "fault",
        "position",
        "manual_only",
        "foreign",
    ],
)
def test_ai_resume_cannot_switch_branches_or_reenable_arm(job, route, reason):
    result = eligible_resume(job, route, "in", "YAW" if reason == "manual_only" else "SERVO")
    assert result["auto_resume_allowed"] == (reason != "manual_only")
    if reason == "stage":
        route.stage["instance"] = "new"
    elif reason == "reference":
        route.stage["reference_revision"] += 1
    elif reason == "stop":
        route.stage["stop_epoch"] += 1
    elif reason == "pose":
        route.pose = "park"
    elif reason == "pressure":
        route.robot["pressure"]["gauge_hpa"] = -100
    elif reason == "disabled":
        route.robot["enabled"] = False
    elif reason == "command":
        route.robot["last_command"]["id"] = "arm:124"
    elif reason == "fault":
        route.robot["alarms"] = ["alarm"]
    elif reason == "position":
        route.motors["top"]["position"] = 0.33
    elif reason == "foreign":
        job.run.st["foreign_at"] = "cup"
    if reason == "pressure_late":
        snap = bench._consume_resume(job.x, job.run, job.payload)
        job._check_auto_resume(snap)
        route.robot["pressure"]["gauge_hpa"] = -10
        with pytest.raises(Stop, match="RESUME_NOT_SAFE"):
            job.dispatch("robot", "move")
    else:
        with pytest.raises(Stop, match="RESUME_NOT_SAFE"):
            job._execute()
    assert not route.calls
