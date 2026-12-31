"""The console tool against a stand-in labctl: the calls, how they are built, and their verdicts."""

from __future__ import annotations

import argparse
import getpass
import json
import stat
import sys

import pytest
from tools.console import (
    GROUPS,
    SESSION,
    VALUE_OPTIONS,
    NotSent,
    build,
    call,
    classify,
    judge,
    session_name,
    wait_limit,
)

from orchestrator import agent, agent_cli


@pytest.fixture(autouse=True)
def the_installed_labctl(monkeypatch):
    """The shell of a development workspace can name another labctl."""
    monkeypatch.delenv("QUMUS_FURNACE_LABCTL", raising=False)


def test_the_tool_knows_the_groups_and_options_of_this_labctl():
    values, flags = set(), set()

    def walk(parser):
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for child in action.choices.values():
                    walk(child)
            else:
                (flags if action.nargs == 0 else values).update(action.option_strings)

    parser = agent_cli._parser()
    walk(parser)
    groups = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert set(groups.choices) == set(GROUPS)
    assert {option for option in values if option.startswith("--")} == VALUE_OPTIONS
    assert not flags & VALUE_OPTIONS


def test_the_session_names_the_user_and_is_valid_for_labctl():
    # Calls with the same session share control, so 2 users must not get the same name.
    name = session_name({})
    assert name == f"furnace-agent-{getpass.getuser()}" and agent.SESSION.fullmatch(name)
    assert session_name({"QUMUS_FURNACE_SESSION": "second"}) == "second"


def test_reads_stops_and_actions_are_told_apart():
    assert classify(["furnace", "state"]) == "read"
    assert classify(["all", "state"]) == "read"
    assert classify(["camera", "still", "camera1"]) == "read"
    assert classify(["furnace", "take"]) == "control"
    assert classify(["all", "release"]) == "control"
    assert classify(["furnace", "stop"]) == "stop"
    assert classify(["furnace", "gas-off", "0"]) == "stop"
    assert classify(["all", "stop"]) == "stop"
    assert classify(["furnace", "sequence", "plan.json", "--start"]) == "act"
    assert classify(["robot", "move", "1", "2", "3", "4", "--speed", "10"]) == "act"


@pytest.mark.parametrize(
    "args", [["restart", "furnace"], ["update"], ["furnace", "state", "--session", "main"], []]
)
def test_what_the_tool_does_not_wrap_is_not_sent(args):
    with pytest.raises(NotSent):
        classify(args)
    out = call(args)
    assert out["verdict"] == "refused" and "Nothing was sent" in out["reason"]


def test_labctls_own_commands_go_through_as_they_are():
    # the Console keeps the limits (caps, leases, locks, the collision check); the tool adds none
    assert classify(["furnace", "acknowledge"]) == "act"
    assert classify(["robot", "move", "1", "2", "3", "4", "--no-collision-check"]) == "act"
    cmd, _ = build(["stage", "calibrate", "top"], "act")
    assert cmd == [
        "sudo",
        "-n",
        "labctl",
        "stage",
        "calibrate",
        "top",
        "--session",
        SESSION,
    ]


def test_the_installed_console_is_called_through_sudo_with_the_fixed_session(tmp_path):
    cmd, stdin = build(["furnace", "state"], "read")
    assert (
        cmd == ["sudo", "-n", "labctl", "furnace", "state", "--session", SESSION] and stdin is None
    )
    cmd, _ = build(["furnace", "stop"], "stop")  # a stop needs no control and no session
    assert cmd == ["sudo", "-n", "labctl", "furnace", "stop"]
    plan = tmp_path / "plan.json"
    plan.write_text(
        '{"steps": [{"temperature_c": 100, "ramp_rate_c_per_min": 10, "hold_minutes": 5}]}'
    )
    cmd, stdin = build(["furnace", "sequence", str(plan), "--start"], "act")
    assert cmd[:6] == ["sudo", "-n", "labctl", "furnace", "sequence", "-"] and "--start" in cmd
    assert (
        json.loads(stdin)["steps"][0]["temperature_c"] == 100
    )  # the service user cannot read a home folder
    with pytest.raises(NotSent):
        build(["furnace", "sequence", str(tmp_path / "missing.json"), "--start"], "act")


def test_a_url_must_name_a_simulator_on_this_host():
    cmd, _ = build(["furnace", "state", "--url", "http://127.0.0.1:18772/lab/"], "read")
    assert cmd[0] != "sudo" and cmd[-2:] == ["--session", SESSION]
    for url in (
        "http://100.64.0.1:8080/lab/",
        "http://127.0.0.1:8772/lab/",
        "http://127.0.0.1:8080/lab/",
    ):
        with pytest.raises(NotSent):
            build(["furnace", "state", "--url", url], "read")


FURNACE = {
    "connected": True,
    "pv_c": 25.0,
    "sv": 100.0,
    "run_state": "RUN",
    "target_c": 100.0,
    "fault": None,
    "locked": False,
    "controller_link": {"state": "connected"},
    "sequence": {"phase": "ramping", "running": True, "current_index": 0, "steps": [{}]},
    "flow": {
        "connected": True,
        "gas_box": {"state": "answering"},
        "gas_channels": [
            {
                "channel_index": 0,
                "channel_number": 1,
                "gas_name": "O2",
                "readback": "unverified",
                "actual_percent": None,
                "target_percent": 10.0,
            }
        ],
        "gas_valves": [{"channel_index": 0, "open": True, "verified": True}],
    },
}


def ok(action, **more):
    return {
        "ok": True,
        "device": "furnace",
        "action": action,
        "outcome": "ok",
        "state": FURNACE,
        **more,
    }


def test_verdicts_follow_what_was_read_back():
    v = lambda args, rc, data, kind="act": judge(args, kind, rc, data, "")["verdict"]  # noqa: E731
    assert (
        v(["furnace", "state"], 0, {"ok": True, "device": "furnace", "state": FURNACE}, "read")
        == "confirmed"
    )
    assert v(["furnace", "sequence", "-", "--start"], 0, ok("start_sequence")) == "confirmed"
    assert v(["furnace", "setpoint", "100", "--ramp", "10"], 0, ok("apply_setpoint")) == "confirmed"
    assert (
        v(["furnace", "setpoint", "150", "--ramp", "10"], 0, ok("apply_setpoint")) == "unconfirmed"
    )
    # no flow reading: never confirmed, and not taken as zero flow
    gas = judge(["furnace", "gas", "0", "10"], "act", 0, ok("set_gas_flow"), "")
    assert gas["verdict"] == "unconfirmed" and "does not mean the flow is zero" in gas["reason"]
    assert (
        v(["furnace", "valve", "0", "open"], 0, ok("set_gas_valve")) == "confirmed"
    )  # the relay echo
    assert v(["furnace", "valve", "0", "close"], 0, ok("set_gas_valve")) == "unconfirmed"
    assert (
        v(
            ["robot", "vacuum", "suck"],
            0,
            {
                "ok": True,
                "device": "robot",
                "action": "vacuum",
                "outcome": "ok",
                "state": {"vacuum": {"suck": True}},
            },
        )
        == "unconfirmed"
    )
    assert (
        v(
            ["furnace", "gas", "0", "10", "--no-wait"],
            0,
            {"ok": True, "action": "set_gas_flow", "outcome": "accepted", "command_id": "7"},
        )
        == "unconfirmed"
    )
    refused = {
        "ok": False,
        "outcome": "refused",
        "error": {"code": "not_controlled", "message": "Take control"},
        "hint": "labctl furnace take",
    }
    assert v(["furnace", "gas", "0", "10"], 1, refused) == "refused"
    assert (
        v(
            ["furnace", "gas", "0", "10"],
            1,
            {"ok": False, "outcome": "rejected", "error": {"code": "rejected"}},
        )
        == "refused"
    )
    assert (
        v(
            ["furnace", "gas", "0", "10"],
            1,
            {"ok": False, "outcome": "failed", "error": {"code": "failed"}},
        )
        == "failed"
    )
    assert (
        v(
            ["furnace", "gas", "0", "10"],
            1,
            {"ok": False, "outcome": "stopped", "error": {"code": "stopped"}},
        )
        == "failed"
    )
    assert (
        v(
            ["furnace", "gas", "0", "10"],
            3,
            {"ok": False, "outcome": "unknown", "error": {"code": "timeout"}},
        )
        == "error"
    )
    assert (
        v(
            ["furnace", "state"],
            1,
            {"ok": False, "outcome": "refused", "error": {"code": "unreachable"}},
            "read",
        )
        == "error"
    )
    assert (
        v(
            ["furnace", "wait"],
            130,
            {"ok": False, "outcome": "interrupted", "error": {"code": "interrupted"}},
            "read",
        )
        == "error"
    )
    assert v(["furnace", "state"], 1, None, "read") == "error"


def test_a_stop_is_confirmed_only_by_its_readback():
    def v(results, rc=0):
        answer = {"ok": rc == 0, "results": results}
        return judge(["all", "stop"], "stop", rc, answer, "")["verdict"]

    assert v({"furnace": "confirmed"}) == "confirmed"
    assert (
        v({"robot": "confirmed", "stage": "confirmed", "microscope": "not-configured"})
        == "confirmed"
    )
    assert v({"robot": "not-configured"}) == "unconfirmed"
    assert v({"furnace": "unconfirmed"}, 3) == "unconfirmed"
    assert v({"robot": "confirmed", "stage": "pending"}, 3) == "unconfirmed"
    assert v({"robot": "confirmed", "stage": "unreachable"}, 3) == "error"
    assert v({}, 3) == "error"


def test_one_call_is_sent_once_and_answered_in_the_common_form(tmp_path, monkeypatch):
    log = tmp_path / "calls.jsonl"
    fake = tmp_path / "labctl"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "call = json.dumps({'argv': sys.argv[1:], 'stdin': sys.stdin.read()})\n"
        f"open({str(log)!r}, 'a').write(call + '\\n')\n"
        f"print({json.dumps(ok('start_sequence'))!r})\n"
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("QUMUS_FURNACE_LABCTL", str(fake))
    plan = tmp_path / "plan.json"
    plan.write_text(
        '{"steps": [{"temperature_c": 100, "ramp_rate_c_per_min": 10, "hold_minutes": 5}]}'
    )
    out = call(["furnace", "sequence", str(plan), "--start"])
    sent = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(sent) == 1  # once, no retry
    assert sent[0]["argv"] == ["furnace", "sequence", "-", "--start", "--session", SESSION]
    assert json.loads(sent[0]["stdin"]) == out["sequence"]
    assert (
        out["verdict"] == "confirmed" and out["kind"] == "act" and "not that it ran" in out["note"]
    )
    dry = call(["furnace", "sequence", str(plan), "--start"], dry_run=True)
    assert (
        dry["dry_run"] and "sudo" not in dry["command"] and len(log.read_text().splitlines()) == 1
    )  # nothing sent


FIND = ["search", "find", "--reference", "flake 7", "--to", "50x"]
STEPS = [
    {"step": "focus", "lens": "5x", "seconds": 60.1},
    {
        "step": "search",
        "lens": "5x",
        "method": "full_window",
        "status": "completed",
        "found": True,
        "score": 98.6,
        "threshold": 60,
        "views": 36,
        "seconds": 170.0,
    },
    {"step": "offset", "lens": "20x", "status": "completed"},
    {
        "step": "search",
        "lens": "20x",
        "method": "match_current_view",
        "status": "completed",
        "found": False,
        "score": None,
        "threshold": 60,
        "views": 1,
        "seconds": 5.0,
    },
]


def test_a_feature_search_is_1_call_that_the_tool_waits_for():
    assert classify(FIND) == "act" and classify(["transfer", "microscope"]) == "act"
    assert classify(["search", "state"]) == classify(["search", "report", "--lens", "5x"]) == "read"
    assert classify(["search", "stop"]) == "stop"
    cmd, stdin = build(FIND, "act")
    assert cmd == ["sudo", "-n", "labctl", *FIND, "--session", SESSION] and stdin is None
    assert (
        wait_limit(FIND) > 5 * 1860 and wait_limit(["transfer", "insert"]) > 630
    )  # labctl ends by itself first


def test_a_feature_search_is_confirmed_only_when_the_last_lens_found_it():
    done = {
        "ok": True,
        "outcome": "ok",
        "action": "find",
        "found": True,
        "lens": "5x",
        "steps": STEPS[:2],
    }
    out = judge(FIND, "act", 0, done, "")
    assert (
        out["verdict"] == "confirmed"
        and "score 98.6" in out["evidence"][1]
        and out["output"] == done
    )
    missing = {
        "ok": False,
        "outcome": "failed",
        "found": False,
        "steps": STEPS,
        "error": {"code": "not_found", "message": "The feature was not found at 20x."},
    }
    out = judge(FIND, "act", 1, missing, "")
    assert (
        out["verdict"] == "failed"
        and "not found at 20x" in out["reason"]
        and out["check"].endswith("search state")
    )
    unknown = {
        "ok": False,
        "outcome": "unknown",
        "error": {"code": "timeout", "message": "No result."},
    }
    assert judge(FIND, "act", 3, unknown, "")["verdict"] == "error"
    offset = {"ok": True, "outcome": "ok", "action": "offset", "steps": STEPS[2:3]}
    assert (
        judge(["search", "offset", "--lens", "20x"], "act", 0, offset, "")["verdict"] == "confirmed"
    )
    focus = {"ok": True, "outcome": "ok", "action": "focus", "lens": "5x", "steps": STEPS[:1]}
    assert judge(["search", "focus", "--to", "5x"], "act", 0, focus, "")["verdict"] == "confirmed"
    state = {"ok": True, "runs": {"5x": STEPS[1]}}
    assert "36 pictures" in judge(["search", "state"], "read", 0, state, "")["evidence"][0]
    moved = {
        "ok": True,
        "outcome": "ok",
        "action": "microscope",
        "position_rotations": {"x": 2.4312, "y": 2.3342},
    }
    assert "2.4312" in judge(["transfer", "microscope"], "act", 0, moved, "")["evidence"][0]
    lost = judge(["transfer", "microscope"], "act", 3, unknown, "")
    assert lost["verdict"] == "error" and "tools.console all state" in lost["check"]


def test_a_picture_goes_to_labctl_on_its_standard_input(tmp_path):
    picture = tmp_path / "flake.png"
    picture.write_bytes(b"picture")
    add = ["search", "reference", "add", "flake 7", "--panel", "5x=0,0,10,10", "--image"]
    cmd, stdin = build([*add, str(picture)], "act")
    assert (
        stdin == b"picture" and cmd[cmd.index("--image") + 1] == "-"
    )  # the service user cannot read it
    cmd, stdin = build([*add, "5x=" + str(picture)], "act")
    assert stdin is None and "5x=" + str(picture) in cmd  # 1 picture for each lens: as given
    with pytest.raises(NotSent):
        build([*add, str(tmp_path / "missing.png")], "act")
    dry = call([*add, str(picture)], dry_run=True)
    assert dry["dry_run"] and "sequence" not in dry


def test_a_lens_change_is_confirmed_by_the_turret_not_by_the_answer():
    from tools.console import readback

    at = {
        "objective_id": 2,
        "fault": None,
        "turret_encoder": {
            "position_rotations": 1.8589,
            "target_rotations": 1.8596,
            "moving": False,
            "healthy": True,
        },
    }
    ok = readback(
        ["microscope", "objective", "2"], {"action": "select_objective", "state": at}, None
    )
    assert ok["verdict"] == "confirmed" and "lens 2" in ok["evidence"]
    still = readback(
        ["microscope", "objective", "2"],
        {"action": "select_objective", "state": {**at, "objective_id": 0}},
        None,
    )
    moving = readback(
        ["microscope", "objective", "2"],
        {
            "action": "select_objective",
            "state": {**at, "turret_encoder": {**at["turret_encoder"], "moving": True}},
        },
        None,
    )
    assert (
        still["verdict"] == "unconfirmed"
        and moving["verdict"] == "unconfirmed"
        and "lens 2 was asked for" in still["reason"]
    )
