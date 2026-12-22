"""labctl agent groups with a fake console transport: parsing, JSON, exit codes, waits, stops."""

import contextlib
import io
import json
import os
import threading
import urllib.error
from pathlib import Path
from unittest.mock import Mock

import pytest
from werkzeug.serving import make_server

from orchestrator import agent as agent_module
from orchestrator import agent_cli
from orchestrator.agent import Agent, Unreachable, code_for, exit_code, hint, parse_params

WORLD = Path(__file__).parent / "fixtures/collision_world.json"


@pytest.fixture(autouse=True)
def collision_world(monkeypatch):
    """`robot move` checks the test world: the arm, the table, the tray table, the camera pole."""
    monkeypatch.setattr(agent_cli.collision, "WORLD", WORLD)


class FakeHttp:
    """Answer console paths from a table of handlers; record every request."""

    def __init__(self, routes=None):
        self.routes = dict(routes or {})
        self.calls = []

    def request(self, path, data=None, *, raw=False):
        self.calls.append((path, data))
        handler = self.routes.get(path.partition("?")[0])
        if handler is None:
            return 404, {"error": "Not found."}
        if isinstance(handler, Exception):
            raise handler
        return handler(data) if callable(handler) else handler

    def sent(self, path):
        return [data for item, data in self.calls if item == path]


class Clock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


def make(routes, *, direct=False, settings=None, **kwargs):
    clock = Clock()
    http = FakeHttp(routes)
    agent = Agent(
        session="t",
        http=http,
        settings=settings or {},
        direct=direct,
        clock=clock,
        sleep=clock.sleep,
        **kwargs,
    )
    return agent, http


def beat(*entries):
    return 200, {"control": [dict(entry, mine=True) for entry in entries]}


def states(*values):
    """Return a state handler that steps through values and then repeats the last."""
    values = list(values)

    def handler(data):
        state = values.pop(0) if len(values) > 1 else values[0]
        return 200, {"device": "x", "state": state, "control": None}

    return handler


def run_cli(argv, agent):
    out = io.StringIO()
    code = agent_cli.main(argv, out=out, agent_factory=lambda url, session: agent)
    lines = out.getvalue().splitlines()
    assert len(lines) == 1
    return code, json.loads(lines[0])


def test_values_are_json_strings_or_files(tmp_path):
    path = tmp_path / "p.json"
    path.write_text('{"a": [1, 2]}')
    params = parse_params(
        ["n=3", "s=bottom", "b=true", f"f=@{path}", "i=@-"], io.StringIO('{"x": 1}')
    )
    assert params == {"n": 3, "s": "bottom", "b": True, "f": {"a": [1, 2]}, "i": {"x": 1}}
    for bad in (["novalue"], ["=1"], ["a=1", "a=2"]):
        with pytest.raises(ValueError):
            parse_params(bad)


def test_error_codes_and_exit_codes():
    assert code_for(409, "Take control of this device first.") == "not_controlled"
    assert code_for(409, "Another console page controls this device.") == "held_by_other"
    assert code_for(409, "The service is locked.") == "locked"
    assert code_for(409, "A run is using this device.") == "busy"
    assert code_for(400, "x") == "invalid" and code_for(0, "x") == "unreachable"
    assert exit_code({"ok": True}) == 0
    assert exit_code({"ok": False, "outcome": "refused", "error": {"code": "refused"}}) == 1
    assert exit_code({"ok": False, "outcome": "refused", "error": {"code": "usage"}}) == 2
    assert exit_code({"ok": False, "outcome": "unknown", "error": {"code": "timeout"}}) == 3
    assert exit_code({"ok": False, "outcome": "interrupted", "error": {}}) == 130


def test_usage_errors_print_one_json_object_and_exit_2():
    agent, http = make({})
    code, result = run_cli(["robot", "fly"], agent)
    assert code == 2 and result["error"]["code"] == "usage"
    code, result = run_cli(["stage", "move", "bottom", "0"], agent)
    assert code == 2 and http.calls == []


def test_session_option_works_before_and_after_the_verb():
    seen = []

    def factory(url, session):
        seen.append(session)
        return make({"api/console/state/robot": states({})})[0]

    for argv in (["robot", "--session", "a", "state"], ["robot", "state", "--session", "b"]):
        agent_cli.main(argv, out=io.StringIO(), agent_factory=factory)
    assert seen == ["a", "b"]


@pytest.mark.parametrize(
    "arguments,action,params",
    [
        (
            ["move", "top", "0.125"],
            "move",
            {"motor": "top", "direction": "ccw", "rotations": 0.125, "speed": 0.25},
        ),
        (
            ["goto", "insert", "2.5"],
            "move_to_position",
            {"motor": "insert", "position": 2.5, "speed": 0.25},
        ),
        (["calibrate", "bottom"], "calibrate", {"motor": "bottom", "speed": 0.25}),
        (["clear-fault", "top"], "clear_fault", {"motor": "top"}),
        (["reset-position", "insert"], "reset_position", {"motor": "insert"}),
        (["set-limit", "bottom"], "set_limit", {"motor": "bottom"}),
        (["clear-upper-limit", "bottom"], "clear_upper_limit", {"motor": "bottom"}),
        (["clear-lower-limit", "bottom"], "clear_lower_limit", {"motor": "bottom"}),
    ],
)
def test_stage_shortcuts_send_encoder_commands(arguments, action, params):
    agent, http = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/command/stage": (202, {"command_id": "7"}),
        }
    )
    code, result = run_cli(["stage", *arguments, "--no-wait"], agent)
    assert code == 0 and result["outcome"] == "accepted"
    assert http.sent("api/console/command/stage") == [{"action": action, "params": params}]


@pytest.mark.parametrize(
    "arguments",
    [
        ["move", "top", "nan"],
        ["move", "top", "inf"],
        ["move", "top", "1", "--speed", "nan"],
        ["goto", "insert", "inf"],
        ["home", "top"],
        ["zero", "top"],
        ["goto", "top", "load"],
        ["pose", "load"],
    ],
)
def test_invalid_or_legacy_stage_coordinates_send_nothing(arguments):
    agent, http = make({})
    code, result = run_cli(["stage", *arguments], agent)
    assert code == 2 and result["error"]["code"] == "usage"
    assert http.calls == []


def test_contract_command_waits_for_its_own_result():
    pending = {"busy": True, "last_command": {"id": "41", "result": "ok"}}
    done = {"busy": False, "last_command": {"id": "42", "result": "ok", "message": "Done."}}
    agent, http = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "agent-t-1"}),
            "api/console/state/stage": states(pending, pending, pending, done),
            "api/console/command/stage": (202, {"outcome": "accepted", "command_id": "42"}),
        }
    )
    code, result = run_cli(["stage", "move", "bottom", "-0.5", "--speed", "0.25"], agent)
    assert code == 0 and result["outcome"] == "ok" and result["message"] == "Done."
    assert result["state"] == done
    assert http.sent("api/console/command/stage") == [
        {
            "action": "move",
            "params": {"motor": "bottom", "direction": "cw", "rotations": 0.5, "speed": 0.25},
        }
    ]


@pytest.mark.parametrize(
    ("result", "code", "outcome"),
    [("failed", 1, "failed"), ("stopped", 1, "stopped"), ("rejected", 1, "rejected")],
)
def test_contract_failures_exit_1(result, code, outcome):
    final = {"busy": False, "last_command": {"id": "9", "result": result, "message": "No."}}
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "furnace", "holder": "h"}),
            "api/console/state/furnace": states({"last_command": None}, final),
            "api/console/command/furnace": (202, {"command_id": "9"}),
        }
    )
    exit_, report = run_cli(["furnace", "gas", "1", "20"], agent)
    assert exit_ == code and report["outcome"] == outcome and report["error"]["message"] == "No."


@pytest.mark.parametrize(("final", "code", "outcome"), [("ok", 0, "ok"), ("failed", 1, "failed")])
def test_stage_move_waits_while_its_command_is_running(final, code, outcome):
    running = {"busy": True, "last_command": {"id": "42", "result": "running"}}
    done = {"busy": False, "last_command": {"id": "42", "result": final, "message": "End."}}
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/state/stage": states({"last_command": None}, running, running, done),
            "api/console/command/stage": (202, {"command_id": "42"}),
        }
    )
    exit_, result = run_cli(["stage", "move", "bottom", "0.0625"], agent)
    assert exit_ == code and result["outcome"] == outcome and result["state"] == done
    _, waited = run_cli(["stage", "wait", "42"], agent)
    assert waited["outcome"] == outcome


def test_wait_with_a_command_id_waits_while_it_is_running():
    running = {"busy": True, "last_command": {"id": "7", "result": "running"}}
    done = {"busy": False, "last_command": {"id": "7", "result": "ok"}}
    agent, _ = make({"api/console/state/stage": states(running, running, done)})
    code, result = run_cli(["stage", "wait", "7"], agent)
    assert code == 0 and result["outcome"] == "ok"


def test_an_unrecognized_result_is_still_unknown():
    odd = {"last_command": {"id": "9", "result": "partial"}}
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/state/stage": states({"last_command": None}, odd),
            "api/console/command/stage": (202, {"command_id": "9"}),
        }
    )
    code, result = run_cli(["stage", "calibrate", "top"], agent)
    assert code == 3 and result["outcome"] == "unknown"


def test_a_newer_command_of_this_session_makes_the_outcome_unknown():
    newer = {"last_command": {"id": "10", "result": "ok", "client": "h"}}
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/state/stage": states({"last_command": {"id": "8"}}, newer),
            "api/console/command/stage": (202, {"command_id": "9"}),
        }
    )
    code, result = run_cli(["stage", "calibrate", "top"], agent)
    assert code == 3 and result["outcome"] == "unknown"


def test_timeout_is_unknown_and_never_resends():
    agent, http = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/state/stage": states({"busy": True, "last_command": None}),
            "api/console/command/stage": (202, {"command_id": "9"}),
        }
    )
    code, result = run_cli(["stage", "goto", "insert", "0", "--timeout", "2"], agent)
    assert code == 3 and result["error"]["code"] == "timeout"
    assert len(http.sent("api/console/command/stage")) == 1
    # The wait beats the agent page about every second.
    assert len(http.sent("api/console/heartbeat")) >= 2


def robot_state(last, **fields):
    return {"instance": "i1", "busy": False, "locked": False, "last_command": last, **fields}


def test_robot_move_waits_for_its_command_id_and_uses_the_relative_pose():
    before = robot_state({"id": "i1:1", "action": "enable", "client": "h", "result": "ok"})
    before["actual"] = [250.0, 10.0, 40.0, 30.0]
    after = robot_state({"id": "i1:2", "action": "execute", "client": "h", "result": "ok"})
    agent, http = make(
        {
            "api/console/heartbeat": beat({"device": "robot", "holder": "h"}),
            "api/console/state/robot": states(before, before, after),
            "api/console/command/robot": (202, {"outcome": "accepted", "command_id": "i1:2"}),
        }
    )
    code, result = run_cli(["robot", "move", "0", "0", "-10", "0", "--relative"], agent)
    assert code == 0 and result["outcome"] == "ok"
    # The completion baseline skips the device cache, which can predate the last command.
    assert ("api/console/state/robot?fresh=1", None) in http.calls
    assert http.sent("api/console/command/robot") == [
        {"action": "execute", "params": {"targets": {"x": 250.0, "y": 10.0, "z": 30.0, "r": 30.0}}}
    ]


@pytest.mark.parametrize("what,action", [("markers", "read_markers"), ("chips", "detect")])
def test_vision_locate_sends_the_flange_pose_with_the_command(what, action):
    still = robot_state(None, actual=[278.0, -9.4, 100.0, -30.7])
    agent, http = make(
        {
            "api/console/heartbeat": beat({"device": "vision", "holder": "h"}),
            "api/console/state/robot": states(still),
            "api/console/command/vision": (202, {"command_id": "7"}),
        }
    )
    code, result = run_cli(["vision", "locate", what, "5", "-68.75", "--no-wait"], agent)
    assert code == 0 and result["outcome"] == "accepted"
    params = {"camera": 5, "flange_mm": [278.0, -9.4, 100.0, -30.7], "touch_z_mm": -68.75}
    assert http.sent("api/console/command/vision") == [{"action": action, "params": params}]


def test_vision_locate_sends_nothing_without_a_known_pose():
    moving = robot_state(None, actual=[None] * 4)
    agent, http = make(
        {
            "api/console/heartbeat": beat({"device": "vision", "holder": "h"}),
            "api/console/state/robot": states(moving),
        }
    )
    code, result = run_cli(["vision", "locate", "chips", "5", "-68.75"], agent)
    assert code == 1 and result["error"]["code"] == "busy"
    assert http.sent("api/console/command/vision") == []


def test_relative_move_waits_briefly_for_a_known_pose():
    moving = robot_state(None, actual=[None] * 4)
    agent, http = make(
        {
            "api/console/heartbeat": beat({"device": "robot", "holder": "h"}),
            "api/console/state/robot": states(moving),
        }
    )
    code, result = run_cli(["robot", "move", "0", "0", "1", "0", "--relative"], agent)
    assert code == 1 and result["error"]["code"] == "busy"
    assert http.sent("api/console/command/robot") == []


def move_agent(actual, **fields):
    last = {"id": "i1:1", "action": "enable", "client": "h", "result": "ok"}
    ready = robot_state(last, actual=actual, **fields)
    done = robot_state({"id": "i1:2", "action": "execute", "client": "h", "result": "ok"})
    return make(
        {
            "api/console/heartbeat": beat({"device": "robot", "holder": "h"}),
            "api/console/state/robot": states(ready, ready, done),
            "api/console/command/robot": (202, {"outcome": "accepted", "command_id": "i1:2"}),
            "api/console/ws/twin/state": (200, {"joints": {"stage_top": 4.0, "insert": None}}),
        }
    )


def no_check(*args, **kwargs):
    raise AssertionError("The collision check must not run.")


PROBLEM = {
    "obstacle": "pole tube 1",
    "group": "fixtures",
    "arm_part": "link4_3_0",
    "clearance_mm": 0.0,
    "along_mm": 48.8,
    "pose": [-117.8, -243.0, 163.7, -31.3],
    "start_clearance_mm": None,
}


def test_robot_move_is_refused_when_the_twin_shows_a_collision(monkeypatch):
    seen = []

    def check(start, target, **options):
        seen.append((start, target, options))
        return PROBLEM

    monkeypatch.setattr(agent_cli.collision, "check", check)
    agent, http = move_agent([10.0, 20.0, 30.0, 40.0], joints=[1.0, 2.0, 3.0, 4.0])
    code, result = run_cli(["robot", "move", "0", "0", "5", "0", "--relative"], agent)
    assert code == 1 and result["outcome"] == "refused"
    assert result["error"]["code"] == "collision" and result["collision"] == PROBLEM
    message = result["error"]["message"]
    assert "contact of the arm (link4_3_0) with 'pole tube 1' (fixtures)" in message
    assert "48.8 mm along the line, at flange (-117.8, -243, 163.7)" in message
    assert "No command was sent." in message and "--no-collision-check" in message
    options = {
        "joints": [1.0, 2.0, 3.0, 4.0],
        "stage": {"stage_top": 4.0, "insert": None},
        "obstacles": True,
    }
    assert seen == [([10.0, 20.0, 30.0, 40.0], [10.0, 20.0, 35.0, 40.0], options)]
    assert http.sent("api/console/command/robot") == []


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"clearance_mm": 6.2}, "6.2 mm from 'pole tube 1' (fixtures) 48.8 mm along the line"),
        ({"clearance_mm": 6.2}, "The margin is 10 mm."),
        ({"clearance_mm": 1.0, "start_clearance_mm": 3.0}, "At the start it is 3 mm away."),
        ({"clearance_mm": 1.0, "start_clearance_mm": 3.0}, "a move must not go closer"),
        ({"swept": True}, "The stage position is unknown (no Auto calibrate)"),
    ],
)
def test_robot_move_refusal_names_the_clearance(monkeypatch, change, text):
    monkeypatch.setattr(agent_cli.collision, "check", lambda *a, **k: {**PROBLEM, **change})
    agent, http = move_agent([10.0, 20.0, 30.0, 40.0])
    code, result = run_cli(["robot", "move", "1", "2", "3", "4"], agent)
    assert code == 1 and text in result["error"]["message"]
    assert http.sent("api/console/command/robot") == []


def test_robot_move_refusal_names_the_joint_guard(monkeypatch):
    problem = {
        "guard": "J2=-19.4 degrees outside uncalibrated reference range [-19, 85]",
        "along_mm": 63.9,
        "pose": [23.1, -218.4, 163.8, -21.2],
        "joints": [-84.6, -19.4, -17.4, 63.4],
    }
    monkeypatch.setattr(agent_cli.collision, "check", lambda *a, **k: problem)
    agent, http = move_agent([10.0, 20.0, 30.0, 40.0])
    code, result = run_cli(["robot", "move", "1", "2", "3", "4"], agent)
    assert code == 1 and result["error"]["code"] == "collision"
    assert result["collision"] == problem
    message = result["error"]["message"]
    assert "63.9 mm along the line, at flange (23.1, -218.4, 163.8)" in message
    assert "joints J1-J4 (-84.6, -19.4, -17.4, 63.4)" in message
    assert "J2 must stay at -19 degrees or more while J3 is 0 or less" in message
    # --no-collision-check does not skip the joint guards, so the refusal does not offer it.
    assert "No command was sent." in message and "--no-collision-check" not in message
    assert http.sent("api/console/command/robot") == []


def test_robot_move_is_refused_when_the_check_cannot_run(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_cli.collision, "WORLD", tmp_path / "missing.json")
    agent, http = move_agent([10.0, 20.0, 30.0, 40.0])
    code, result = run_cli(["robot", "move", "1", "2", "3", "4"], agent)
    assert code == 1 and result["error"]["code"] == "collision"
    assert (
        "The collision check cannot run: Cannot read the collision world"
        in (result["error"]["message"])
    )
    assert http.sent("api/console/command/robot") == []


def test_robot_move_without_the_check_checks_only_the_joint_guards(monkeypatch):
    seen = []

    def check(start, target, **options):
        seen.append(options)

    monkeypatch.setattr(agent_cli.collision, "check", check)
    agent, http = move_agent([10.0, 20.0, 30.0, 40.0])
    code, result = run_cli(["robot", "move", "1", "2", "3", "4", "--no-collision-check"], agent)
    assert code == 0 and result["outcome"] == "ok"
    assert seen == [{"joints": None, "stage": None, "obstacles": False}]
    assert http.sent("api/console/command/robot") == [
        {"action": "execute", "params": {"targets": {"x": 1.0, "y": 2.0, "z": 3.0, "r": 4.0}}}
    ]
    assert not any("twin" in path for path, _ in http.calls)


def test_robot_move_without_the_check_keeps_the_joint_guards():
    # 2026-11-30: this move entered the linkage zone and raised alarm -2.
    agent, http = move_agent([-38.3, -236.1, 163.8, -25.4])
    code, result = run_cli(
        ["robot", "move", "330", "-130", "164", "0", "--no-collision-check"], agent
    )
    assert code == 1 and result["error"]["code"] == "collision"
    assert result["collision"]["guard"].startswith("J2=")
    assert http.sent("api/console/command/robot") == []
    # A move into the camera pole is an obstacle problem, so the flag lets it go.
    agent, http = move_agent([-69.3, -237.9, 163.7, -31.3])
    code, result = run_cli(
        ["robot", "move", "-137.2", "-245.1", "163.7", "-31.3", "--no-collision-check"], agent
    )
    assert code == 0 and len(http.sent("api/console/command/robot")) == 1


def test_robot_move_without_the_check_and_without_the_world_sends_the_move(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_cli.collision, "WORLD", tmp_path / "missing.json")
    agent, http = move_agent([10.0, 20.0, 30.0, 40.0])
    code, result = run_cli(["robot", "move", "1", "2", "3", "4", "--no-collision-check"], agent)
    assert code == 0 and len(http.sent("api/console/command/robot")) == 1


def test_robot_stop_never_runs_the_collision_check(monkeypatch):
    monkeypatch.setattr(agent_cli.collision, "check", no_check)
    monkeypatch.setattr(agent_cli.collision, "WORLD", Path("/nonexistent/world.json"))
    agent, http = make({"api/console/stop/robot": (200, {"outcome": "confirmed"})})
    code, result = run_cli(["robot", "stop"], agent)
    assert code == 0 and result["results"] == {"robot": "confirmed"}
    assert [path for path, _ in http.calls] == ["api/console/stop/robot"]


@pytest.mark.parametrize(
    ("start", "target", "obstacle"),
    [
        # 2026-11-24: this move touched a screw on the pole of the tray camera.
        ([-69.3, -237.9, 163.7, -31.3], [-137.2, -245.1, 163.7, -31.3], "pole tube 1"),
        ([-39.0, -236.0, 163.8, -31.3], [41.0, -236.0, 163.8, -31.3], None),
        # 2026-11-30: this move entered the linkage zone and raised alarm -2.
        ([-38.3, -236.1, 163.8, -25.4], [330.0, -130.0, 164.0, 0.0], "guard"),
    ],
)
def test_robot_move_checks_the_line_in_the_bench_twin(start, target, obstacle):
    agent, http = move_agent(start)
    code, result = run_cli(["robot", "move", *map(str, target)], agent)
    sent = http.sent("api/console/command/robot")
    if obstacle is None:
        assert code == 0 and result["outcome"] == "ok"
        assert sent == [
            {"action": "execute", "params": {"targets": dict(zip("xyzr", target, strict=True))}}
        ]
    elif obstacle == "guard":
        assert code == 1 and result["error"]["code"] == "collision"
        assert result["collision"]["guard"].startswith("J2=")
        assert "J2 must stay at -19 degrees" in result["error"]["message"]
        assert sent == []
    else:
        assert code == 1 and result["error"]["code"] == "collision"
        assert result["collision"]["obstacle"] == obstacle
        assert result["collision"]["clearance_mm"] == 0
        assert 40 < result["collision"]["along_mm"] < 60
        assert f"'{obstacle}' (fixtures)" in result["error"]["message"]
        assert sent == []


def test_robot_superseding_stop_is_unknown_and_alarms_give_the_clear_hint():
    before = robot_state({"id": "i1:1", "action": "enable", "client": "h", "result": "ok"})
    stopped = robot_state({"id": "i1:3", "action": "stop", "client": "x", "result": "ok"})
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "robot", "holder": "h"}),
            "api/console/state/robot": states(before, stopped),
            "api/console/command/robot": (202, {"command_id": "i1:2"}),
        }
    )
    code, result = run_cli(["robot", "home"], agent)
    assert code == 3 and result["outcome"] == "unknown"
    failed = robot_state(
        {"id": "i1:2", "action": "home", "client": "h", "result": "failed"}, alarms=[{"id": 1}]
    )
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "robot", "holder": "h"}),
            "api/console/state/robot": states(before, failed),
            "api/console/command/robot": (202, {"command_id": "i1:2"}),
        }
    )
    code, result = run_cli(["robot", "home"], agent)
    assert code == 1 and result["outcome"] == "failed"
    assert result["hint"] == "labctl robot clear-alarm"


def test_failed_microscope_command_with_lost_zero_never_hints_zero():
    before = {"last_command": {"id": "6", "action": "focus_move", "client": "h", "result": "ok"}}
    failed = {
        "focus_zero_known": False,
        "last_command": {"id": "7", "action": "focus_move", "client": "h", "result": "failed"},
    }
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "microscope", "holder": "h"}),
            "api/console/state/microscope": states(before, failed),
            "api/console/command/microscope": (202, {"command_id": "7"}),
        }
    )
    code, result = run_cli(["microscope", "focus", "100"], agent)
    assert code == 1 and result["outcome"] == "failed"
    assert result["hint"] == "labctl microscope state"


def test_refusal_reports_the_code_and_the_next_command():
    agent, _ = make(
        {
            "api/console/heartbeat": beat(),
            "api/console/state/robot": states({}),
            "api/console/command/robot": (
                409,
                {"outcome": "refused", "error": "Take control of this device first."},
            ),
        }
    )
    code, result = run_cli(["robot", "enable"], agent)
    assert code == 1 and result["error"]["code"] == "not_controlled"
    assert result["hint"] == "labctl robot take"


def test_lost_connection_after_send_is_unknown():
    agent, _ = make(
        {
            "api/console/heartbeat": beat(),
            "api/console/state/stage": states({}),
            "api/console/command/stage": Unreachable("reset"),
        }
    )
    code, result = run_cli(["stage", "calibrate", "top"], agent)
    assert code == 3 and result["outcome"] == "unknown"


@pytest.mark.parametrize(
    ("reply", "final", "code", "outcome"),
    [
        (Unreachable("timed out"), "ok", 0, "ok"),
        ((502, {"outcome": "unknown"}), "ok", 0, "ok"),
        ((502, {"outcome": "unknown"}), "failed", 1, "failed"),
    ],
)
def test_a_lost_relay_reply_reports_the_recorded_result(reply, final, code, outcome):
    before = {"last_command": {"id": "8", "action": "connect", "client": "h"}}
    last = {"id": "9", "action": "connect", "client": "h", "result": final, "message": "M."}
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/state/stage": states(before, {"last_command": last}),
            "api/console/command/stage": reply,
        }
    )
    exit_, result = run_cli(["stage", "connect", "/dev/ttyACM0"], agent)
    assert exit_ == code and result["outcome"] == outcome
    assert result["command_id"] == "9" and result["last_command"]["message"] == "M."


@pytest.mark.parametrize(
    "last",
    [
        {"id": "8", "action": "connect", "client": "h"},
        {"id": "9", "action": "stop_all", "client": "h"},
        {"id": "9", "action": "connect", "client": "other"},
    ],
)
def test_a_lost_relay_reply_without_its_record_stays_unknown(last):
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/state/stage": states({"last_command": last}),
            "api/console/command/stage": (502, {"outcome": "unknown"}),
        }
    )
    code, result = run_cli(["stage", "connect", "/dev/ttyACM0"], agent)
    assert code == 3 and result["outcome"] == "unknown"


def test_interrupt_during_a_wait_sends_one_device_stop(monkeypatch):
    calls = {"n": 0}

    def state(data):
        calls["n"] += 1
        if calls["n"] > 2:
            raise KeyboardInterrupt
        return 200, {"state": {"busy": True, "last_command": None}}

    agent, http = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/state/stage": state,
            "api/console/command/stage": (202, {"command_id": "9"}),
            "api/console/stop/stage": (200, {"device": "stage", "outcome": "confirmed"}),
        }
    )
    code, result = run_cli(["stage", "calibrate", "top"], agent)
    assert code == 130 and result["outcome"] == "interrupted"
    assert result["stop"]["results"] == {"stage": "confirmed"}
    assert len(http.sent("api/console/stop/stage")) == 1


def test_interrupt_during_labctl_wait_sends_one_device_stop():
    def state(data):
        raise KeyboardInterrupt

    agent, http = make(
        {
            "api/console/state/stage": state,
            "api/console/stop/stage": (200, {"device": "stage", "outcome": "confirmed"}),
        }
    )
    code, result = run_cli(["stage", "wait", "9"], agent)
    assert code == 130 and result["outcome"] == "interrupted"
    assert result["command_id"] == "9"
    assert len(http.sent("api/console/stop/stage")) == 1


def test_relative_focus_does_not_hide_lease_recovery_hint():
    state = {"focus_zero_known": False, "focus_reference": "relative_command"}
    assert hint("microscope", "not_controlled", state) == "labctl microscope take"
    assert hint("microscope", "busy", state) == "labctl microscope wait"
    assert hint("microscope", "unknown", state) == "labctl microscope state"


def test_unconfirmed_robot_stop_hints_clear_alarm():
    assert hint("robot", "locked", {"stop_unconfirmed": True}) == "labctl robot clear-alarm"


def test_no_wait_returns_the_command_id_and_wait_finds_it():
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "microscope", "holder": "h"}),
            "api/console/command/microscope": (202, {"command_id": "7"}),
            "api/console/state/microscope": states({"last_command": {"id": "7", "result": "ok"}}),
        }
    )
    code, result = run_cli(["microscope", "focus", "100", "--no-wait"], agent)
    assert code == 0 and result == {
        "ok": True,
        "device": "microscope",
        "action": "focus_move",
        "outcome": "accepted",
        "command_id": "7",
    }
    code, result = run_cli(["microscope", "wait", "7"], agent)
    assert code == 0 and result["outcome"] == "ok"


def test_wait_without_a_command_id_reads_fresh_state():
    agent, http = make({"api/console/state/robot": states({"busy": False, "last_command": None})})
    code, result = run_cli(["robot", "wait"], agent)
    assert code == 0 and result["outcome"] == "ok"
    assert http.calls == [("api/console/state/robot?fresh=1", None)]


def test_record_start_makes_a_recording_id():
    agent, http = make(
        {
            "api/console/heartbeat": beat({"device": "microscope", "holder": "h"}),
            "api/console/command/microscope": (202, {"command_id": "7"}),
        }
    )
    run_cli(["microscope", "record", "start", "--mode", "live", "--no-wait"], agent)
    params = http.sent("api/console/command/microscope")[0]["params"]
    assert len(params["recording_id"]) == 32 and params["mode"] == "live"


def test_stops_never_take_control_and_never_beat():
    agent, http = make(
        {
            "api/dashboard/motion": (202, {"operation_id": "op"}),
            "api/console/stop/robot": (200, {"outcome": "confirmed"}),
            "api/console/stop/stage": (200, {"outcome": "confirmed"}),
            "api/console/stop/microscope": (409, {"error": "The service is not configured."}),
        }
    )
    code, result = run_cli(["all", "stop"], agent)
    assert code == 0 and result["results"] == {
        "robot": "confirmed",
        "stage": "confirmed",
        "microscope": "not-configured",
    }
    paths = {path for path, _ in http.calls}
    assert not any("heartbeat" in path or "control" in path for path in paths)


@contextlib.contextmanager
def served(service, create_app):
    """Serve a real service app on loopback and record the params of each api/stop."""
    stops = []
    stop = service.stop

    def recorded(client, wait_s, **params):
        stops.append(params)
        return stop(client, wait_s, **params)

    service.stop = recorded
    server = make_server("127.0.0.1", 0, create_app(service), threaded=True)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/", stops
    finally:
        server.shutdown()
        thread.join(2)


@pytest.fixture
def stage_service():
    from stage_controller.app import create_app
    from stage_controller.controller import MotorController

    controller = MotorController(demo=True)
    controller.connect("DEMO")
    with served(controller, create_app) as value:
        yield value
    controller.close()


@pytest.fixture
def furnace_service():
    from furnace.app import create_app, make_service

    service = make_service(demo=True)
    service.start(background=False)
    with served(service, create_app) as value:
        yield value
    service.close()


def test_direct_stops_work_when_the_console_is_down(stage_service):
    url, stops = stage_service
    down = Unreachable("refused")
    # Nothing listens on port 9, so the robot and microscope direct stops are unreachable.
    closed = "http://127.0.0.1:9/"
    settings = {
        "MG400_ORCH_STAGE_URL": url,
        "MG400_ORCH_ROBOT_URL": closed,
        "MG400_ORCH_MICROSCOPE_URL": closed,
    }
    routes = {
        "api/dashboard/motion": down,
        "api/console/stop/robot": down,
        "api/console/stop/stage": down,
        "api/console/stop/microscope": down,
    }
    agent, _ = make(routes, direct=True, settings=settings)
    code, result = run_cli(["all", "stop"], agent)
    assert result["results"] == {
        "robot": "unreachable",
        "stage": "confirmed",
        "microscope": "unreachable",
    }
    assert code != 0 and stops == [{}]
    assert result["dashboard"] == {"result": "unreachable"}


def test_direct_furnace_stop_and_gas_off_reach_the_service(furnace_service):
    url, stops = furnace_service
    down = Unreachable("refused")
    routes = {
        "api/dashboard/heat": down,
        "api/console/stop/furnace": down,
        "api/console/ws/process/gas-stop": down,
    }
    agent, _ = make(routes, direct=True, settings={"MG400_ORCH_FURNACE_URL": url})
    code, result = run_cli(["furnace", "stop"], agent)
    assert code == 0 and result["results"] == {"furnace": "confirmed"}
    assert stops == [{}]
    code, result = run_cli(["furnace", "gas-off", "1"], agent)
    assert code == 0 and result["results"] == {"1": "confirmed"}
    assert result["paths"]["direct:1"] == "confirmed"
    assert stops == [{}, {"gas_channel": 1}]


def test_a_demo_console_url_sends_no_direct_stops():
    assert Agent("http://127.0.0.1:18772/lab/", settings={}).direct is False
    assert Agent(settings={}).direct is True


def test_furnace_stop_confirms_heat_off():
    agent, http = make(
        {
            "api/dashboard/heat": (202, {"operation_id": "op"}),
            "api/console/stop/furnace": (200, {"outcome": "confirmed"}),
        }
    )
    code, result = run_cli(["furnace", "stop"], agent)
    assert code == 0 and result["kind"] == "heat"
    assert http.sent("api/dashboard/heat") == [{"confirmed": True}]


def test_gas_off_stops_every_channel():
    agent, http = make(
        {
            "api/console/ws/process/gas-stop": lambda data: (
                200,
                {"channel_index": data["channel_index"], "outcome": "confirmed"},
            )
        }
    )
    code, result = run_cli(["furnace", "gas-off"], agent)
    assert code == 0 and result["results"] == {"0": "confirmed", "1": "confirmed", "2": "confirmed"}


def test_sessions_are_checked():
    with pytest.raises(ValueError):
        Agent(session="a b", settings={})
    assert Agent(session="bench-1", settings={}).page == "agent-bench-1"


def test_owner_and_default_session_name_the_user_and_short_host(monkeypatch):
    monkeypatch.setattr(agent_module.socket, "gethostname", lambda: "olares.lab.example")
    monkeypatch.setattr(agent_module.getpass, "getuser", lambda: "bruce")
    assert agent_module.owner({}) == "bruce@olares"
    # sudo labctl names the person who ran sudo; unsafe characters become _.
    assert agent_module.owner({"MG400_AGENT_USER": "a b/c" + "x" * 20}) == "a_b_cxxxxxxxxxxx@olares"
    assert agent_module.default_session({}) == "bruce.olares"
    assert agent_module.default_session({"MG400_AGENT_SESSION": "bench"}) == "bench"
    monkeypatch.setattr(agent_module.getpass, "getuser", Mock(side_effect=KeyError("uid")))
    assert agent_module.owner({}) == "unknown@olares"


def test_requests_send_the_owner_label(monkeypatch):
    seen = {}

    class Opener:
        def open(self, request, timeout):
            seen.update(request.headers)
            raise urllib.error.URLError("offline")

    http = agent_module.Http("http://console.invalid/lab/", "agent-t", owner="bruce@olares")
    http.opener = Opener()
    with pytest.raises(agent_module.Unreachable):
        http.request("api/console/heartbeat", {})
    assert seen["X-mg400-client"] == "agent-t"
    assert seen["X-mg400-agent-user"] == "bruce@olares"


def test_cli_session_defaults_to_the_environment_then_user_and_host(monkeypatch):
    sessions = []

    def factory(url, session):
        sessions.append(session)
        raise ValueError("stop here")

    monkeypatch.setattr(agent_cli, "default_session", lambda: "bruce.olares")
    agent_cli.main(["robot", "state"], out=io.StringIO(), agent_factory=factory)
    agent_cli.main(["robot", "state", "--session", "x"], out=io.StringIO(), agent_factory=factory)
    assert sessions == ["bruce.olares", "x"]


def test_unreachable_console_read_exits_1():
    agent, _ = make({"api/console/state/robot": Unreachable("refused")})
    code, result = run_cli(["robot", "state"], agent)
    assert code == 1 and result["error"]["code"] == "unreachable"


def test_retired_microscope_side_camera_is_rejected_before_request():
    agent, _ = make({})
    code, result = run_cli(["microscope", "frame", "side"], agent)
    assert code == 2 and result["error"]["code"] == "usage"
    assert agent.microscope_frame("side")["error"]["code"] == "usage"


def test_frames_are_saved_to_the_out_path(tmp_path):
    agent, _ = make({})
    url = "http://127.0.0.1:8770/api/camera/microscope/frame.jpg"
    agent.http.routes[url] = lambda data: (200, b"\xff\xd8jpeg")
    code, result = run_cli(
        ["microscope", "frame", "microscope", "--out", str(tmp_path / "s.jpg")], agent
    )
    assert code == 0 and (tmp_path / "s.jpg").read_bytes() == b"\xff\xd8jpeg"
    assert result["bytes"] == 6


def test_constants_match_the_design():
    assert agent_module.POLL_S == 0.2 and agent_module.DEFAULT_TIMEOUT_S == 300


def run_routes(
    statuses,
    *,
    result_json='{"state": "present", "center_xy_mm": [1, 2], "angle_deg": 30, "reason": null}',
):
    """Orchestrator routes for 1 borrowed run that steps through statuses."""
    statuses = list(statuses)

    def state(data):
        status = statuses.pop(0) if len(statuses) > 1 else statuses[0]
        return 200, {
            "last_command": {"id": "cmd", "result": "ok"},
            "active_run": {
                "run_id": "r1",
                "status": status,
                "closed": status != "running" and status != "held",
                "detail": "Step failed.",
            },
        }

    return {
        "api/console/heartbeat": beat({"device": "robot", "holder": "h"}),
        "api/heartbeat": (200, {}),
        "api/renew": (200, {}),
        "api/release": (200, {}),
        "api/runs": (202, {"command_id": "cmd"}),
        "api/state": state,
        "api/runs/r1/abort": (202, {"command_id": "a"}),
        "api/runs/r1": (
            200,
            {
                "steps": [
                    {
                        "skill": "vision.slot_state",
                        "status": "completed",
                        "result_json": result_json,
                        "error": None,
                    }
                ]
            },
        ),
    }


def test_do_runs_with_borrowed_control_and_releases_the_orchestrator_lease():
    agent, http = make(run_routes(["running", "completed"]))
    code, result = run_cli(["do", "slot-state", "slot=groove_07"], agent)
    assert code == 0 and result["run_id"] == "r1" and result["devices"] == ["robot"]
    assert http.sent("api/runs") == [
        {"recipe": "slot-state", "params": {"slot": "groove_07"}, "borrow": True}
    ]
    assert http.sent("api/release") == [{}] and http.sent("api/runs/r1/abort") == []


def test_do_aborts_a_held_run_once():
    agent, http = make(run_routes(["held", "held", "aborted"]))
    code, result = run_cli(["do", "slot-state"], agent)
    assert code == 1 and result["status"] == "aborted"
    assert http.sent("api/runs/r1/abort") == [{}]


def test_do_names_the_devices_to_take():
    routes = run_routes(["completed"])
    routes["api/runs"] = (409, {"error": "Take control of these devices first: robot, vision."})
    agent, http = make(routes)
    code, result = run_cli(["do", "chip-pick"], agent)
    assert code == 1 and result["hint"] == "labctl robot take; labctl vision take"
    assert http.sent("api/release") == [{}]


def test_a_second_do_of_the_session_is_refused_before_the_lease():
    routes = run_routes(["running"])
    running = routes["api/state"](None)[1]
    routes["api/state"] = (200, {**running, "lease": {"holder": "agent-t"}})
    agent, http = make(routes)
    for argv in (["do", "slot-state"], ["do", "no-such-recipe"], ["chip", "locate", "g1"]):
        code, result = run_cli(argv, agent)
        assert code == 1 and result["error"]["code"] == "busy" and result["run_id"] == "r1"
    assert http.sent("api/heartbeat") == http.sent("api/runs") == http.sent("api/release") == []


def test_a_refused_start_keeps_the_lease_of_an_open_run():
    # 2 do calls of 1 session start at the same time; the second one is refused.
    routes = run_routes(["running"])
    routes["api/runs"] = (409, {"error": "Take control of these devices first: robot."})
    agent, http = make(routes)
    code, result = run_cli(["do", "slot-state"], agent)
    assert code == 1 and result["error"]["code"] == "not_controlled"
    assert http.sent("api/heartbeat") == [{}] and http.sent("api/release") == []


def test_chip_locate_prints_the_slot_result():
    agent, _ = make(run_routes(["completed"]))
    code, result = run_cli(["chip", "locate", "groove_07"], agent)
    assert code == 0 and result == {
        "ok": True,
        "slot": "groove_07",
        "state": "present",
        "center_xy_mm": [1, 2],
        "angle_deg": 30,
        "reason": None,
        "run_id": "r1",
    }


def test_robot_busy_message_maps_to_busy_not_held_by_other():
    assert code_for(409, "Another robot operation is in progress") == "busy"
    assert code_for(409, "Another client holds this device.") == "held_by_other"


def test_gas_off_keeps_the_console_answer_when_the_direct_stop_times_out(monkeypatch):
    calls = []

    def direct(self, device, **params):
        calls.append((device, params))
        return "unreachable"

    monkeypatch.setattr(Agent, "_direct_stop", direct)
    agent, _ = make(
        {"api/console/ws/process/gas-stop": (200, {"outcome": "unconfirmed"})}, direct=True
    )
    code, result = run_cli(["furnace", "gas-off", "1"], agent)
    assert code == 3 and result["results"] == {"1": "unconfirmed"}
    assert "no relay echo" in result["error"]["message"]
    assert calls == [("furnace", {"timeout": agent_module.GAS_STOP_TIMEOUT_S, "gas_channel": 1})]


def test_furnace_stop_gives_the_direct_stop_the_gas_stop_timeout(monkeypatch):
    calls, waits = [], []

    def direct(self, device, **params):
        calls.append((device, params))
        return "confirmed"

    real = Agent._parallel

    def parallel(tasks, wait_s=agent_module.STOP_TIMEOUT_S * 4):
        waits.append(wait_s)
        return real(tasks, wait_s)

    monkeypatch.setattr(Agent, "_direct_stop", direct)
    monkeypatch.setattr(Agent, "_parallel", staticmethod(parallel))
    agent, _ = make(
        {
            "api/dashboard/heat": (202, {"operation_id": "op"}),
            "api/console/stop/furnace": (200, {"outcome": "unconfirmed"}),
        },
        direct=True,
    )
    code, result = run_cli(["furnace", "stop"], agent)
    assert code == 0 and result["results"] == {"furnace": "confirmed"}
    assert calls == [("furnace", {"timeout": agent_module.GAS_STOP_TIMEOUT_S})]
    assert waits == [agent_module.GAS_STOP_TIMEOUT_S + agent_module.STOP_TIMEOUT_S]


def test_furnace_stop_stays_unconfirmed_when_no_path_confirms(monkeypatch):
    monkeypatch.setattr(Agent, "_direct_stop", lambda self, device, **params: "unreachable")
    agent, _ = make(
        {
            "api/dashboard/heat": (202, {"operation_id": "op"}),
            "api/console/stop/furnace": (200, {"outcome": "unconfirmed"}),
        },
        direct=True,
    )
    code, result = run_cli(["furnace", "stop"], agent)
    assert code == 3 and result["results"] == {"furnace": "unconfirmed"}


def test_gas_off_uses_the_direct_answer_when_the_console_is_down(monkeypatch):
    monkeypatch.setattr(Agent, "_direct_stop", lambda self, device, **params: "confirmed")
    agent, _ = make({"api/console/ws/process/gas-stop": Unreachable("refused")}, direct=True)
    code, result = run_cli(["furnace", "gas-off", "0"], agent)
    assert code == 0 and result["results"] == {"0": "confirmed"}


def test_a_stop_path_that_does_not_answer_in_time_is_unconfirmed():
    import threading

    gate = threading.Event()
    try:
        sent = Agent._parallel({"fast": lambda: "confirmed", "slow": gate.wait}, 0.05)
    finally:
        gate.set()
    assert sent == {"fast": "confirmed", "slow": "unconfirmed"}
    assert Agent._answered(sent["slow"]) == {"result": "no-answer"}


def test_a_broken_error_body_is_unreachable(monkeypatch):
    import urllib.error

    class Broken(urllib.error.HTTPError):
        def read(self, *args):
            raise ConnectionResetError("reset")

    http = agent_module.Http("http://127.0.0.1:1/lab/", "agent-t")

    def fail(request, timeout):
        raise Broken(request.full_url, 409, "Conflict", {}, None)

    monkeypatch.setattr(http.opener, "open", fail)
    with pytest.raises(Unreachable, match="broke off"):
        http.request("api/state")


def test_do_reports_unknown_when_the_run_post_gets_no_answer():
    routes = run_routes(["running"])
    routes["api/runs"] = Unreachable("reset")
    agent, http = make(routes)
    code, result = run_cli(["do", "slot-state"], agent)
    assert code == 3 and result["error"]["code"] == "unknown"
    assert "labctl all state" in result["error"]["message"]


def test_an_unexpected_error_still_prints_one_json_object():
    agent, _ = make({"api/console/state/robot": lambda data: 1 / 0})
    code, result = run_cli(["robot", "state"], agent)
    assert code == 3 and result["error"]["code"] == "unknown"


def test_images_go_to_a_directory_per_user(monkeypatch, tmp_path):
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(agent_module, "Path", lambda value: tmp_path / value.strip("/"))
    path = Agent._out(None, "x.jpg")
    assert path.parent.name == f"labctl-{os.getuid()}"


def test_an_image_that_cannot_be_saved_fails_without_usage(tmp_path):
    agent, _ = make({})
    url = "http://127.0.0.1:8770/api/camera/microscope/frame.jpg"
    agent.http.routes[url] = lambda data: (200, b"\xff\xd8jpeg")
    out = tmp_path / "missing" / "s.jpg"
    code, result = run_cli(["microscope", "frame", "microscope", "--out", str(out)], agent)
    assert code == 1 and result["error"]["code"] == "failed"


MISS = "Motor stopped without reaching the requested position."


def insert_state(last, *, mask=2, cooldown=0.0, position=28.2012, fault="none", **fields):
    axis = {
        "id": "insert",
        "mode": "idle",
        "fault": fault,
        "encoder": "ok",
        "cooldown": cooldown,
        "switch_mask": mask,
        "position_rotations": position,
    }
    state = {"busy": False, "locked": False, "fault": None, "reference_valid": True}
    return {**state, "stop_epoch": 4, "last_command": last, "motors": [axis], **fields}


def goto_rig(*values):
    ids = iter(["1", "2", "3"])
    return make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/state/stage": states(*values),
            "api/console/command/stage": lambda data: (202, {"command_id": next(ids)}),
        }
    )


def missed(command_id="1", **fields):
    last = {"id": command_id, "result": "failed", "message": MISS, "client": "h"}
    return insert_state(last, **fields)


def test_goto_retries_once_after_a_native_miss_and_names_the_pressed_switch():
    reached = {"id": "2", "result": "ok", "message": "Encoder position confirmed."}
    agent, http = goto_rig(
        insert_state(None),
        missed(cooldown=1.0),
        missed(cooldown=0.0),
        missed(cooldown=0.0),
        insert_state(reached, mask=0, position=0.0),
    )
    code, result = run_cli(["stage", "goto", "insert", "0", "--speed", "0.4"], agent)
    assert code == 0 and result["outcome"] == "ok" and result["command_id"] == "2"
    sent = http.sent("api/console/command/stage")
    params = {"motor": "insert", "position": 0.0, "speed": 0.4}
    assert sent == [{"action": "move_to_position", "params": params}] * 2
    assert result["retry"]["attempts"] == 2
    assert result["retry"]["first"]["switches_pressed"] == ["upper"]
    assert "upper home switch pressed" in result["notice"]
    assert "reached the target" in result["notice"]


def test_goto_retries_only_once():
    agent, http = goto_rig(insert_state(None), missed(), missed(), missed(), missed("2"))
    code, result = run_cli(["stage", "goto", "insert", "0"], agent)
    assert code == 1 and result["outcome"] == "failed"
    assert len(http.sent("api/console/command/stage")) == 2
    assert result["retry"]["attempts"] == 2 and "also failed" in result["notice"]


@pytest.mark.parametrize(
    ("after", "reason"),
    [
        (missed(stop_epoch=5), "a Stop or another command"),
        (insert_state({"id": "9", "result": "ok", "client": "x"}), "a Stop or another command"),
        (missed(fault="stall"), "fault or an unhealthy encoder"),
        (missed(reference_valid=False), "reference is not valid"),
        (missed(locked=True), "locked"),
        (missed(mask=1, position=5.0), "lower home switch is pressed in the travel direction"),
        (missed(cooldown=1.0), "did not become ready"),
    ],
)
def test_goto_sends_no_retry_when_the_axis_is_not_safe_to_resend(after, reason):
    agent, http = goto_rig(insert_state(None), missed(cooldown=1.0), after)
    code, result = run_cli(["stage", "goto", "insert", "0"], agent)
    assert code == 1 and result["outcome"] == "failed"
    assert len(http.sent("api/console/command/stage")) == 1
    assert result["retry"]["attempts"] == 1
    assert "No retry was sent" in result["notice"] and reason in result["notice"]


def test_goto_reports_no_switch_and_keeps_other_failures_send_once():
    other = {"id": "1", "result": "stopped", "message": "Stopped by request.", "client": "h"}
    agent, http = goto_rig(insert_state(None), insert_state(other, mask=0))
    code, result = run_cli(["stage", "goto", "insert", "0"], agent)
    assert code == 1 and result["outcome"] == "stopped" and "retry" not in result
    assert len(http.sent("api/console/command/stage")) == 1
    # An explicit `stage call` is never resent.
    agent, http = goto_rig(insert_state(None), missed(mask=0))
    params = ["motor=insert", "position=0", "speed=0.25"]
    code, result = run_cli(["stage", "call", "move_to_position", *params], agent)
    assert code == 1 and "retry" not in result
    assert len(http.sent("api/console/command/stage")) == 1


def test_goto_notice_says_when_no_switch_was_pressed():
    reached = {"id": "2", "result": "ok", "message": "Encoder position confirmed."}
    agent, _ = goto_rig(insert_state(None), missed(mask=0), insert_state(reached, mask=0))
    code, result = run_cli(["stage", "goto", "insert", "10"], agent)
    assert code == 0 and "no home switch was pressed" in result["notice"]
