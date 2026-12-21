"""Bench entrypoints in scripts/bench/: checks, watchdogs, close paths and deploy steps.

No device, service or git command runs: subprocess.run, HTTP reads, the clock and sleep
are replaced. Each test drives a script's main() with a fake labctl.
"""

import copy
import datetime
import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parents[1] / "scripts" / "bench"
sys.path.insert(0, str(BENCH))
b = importlib.import_module("benchlib")
gas_run = importlib.import_module("gas_run")
gas_check = importlib.import_module("gas_check")
heat_run = importlib.import_module("heat_run")
status = importlib.import_module("status")
furnace_deploy = importlib.import_module("furnace_deploy")
web_deploy = importlib.import_module("web_deploy")

OLD, NEW = "a" * 40, "b" * 40


def furnace(**changes):
    state = dict(
        instance="i-old",
        connected=True,
        controller_link={"state": "connected", "device": "/dev/ttyUSB1"},
        locked=False,
        fault=None,
        error=None,
        control_mode="STOPPED",
        run_state="STOP/COOLING",
        pv_c=22.0,
        sv=None,
        sample_time=100.0,
        lease={"holder": None},
        sequence={"running": False, "phase": "idle", "hold_remaining_seconds": None},
        flow={
            "connected": True,
            "fault": None,
            "gas_box": {"state": "answering"},
            "link_counts": {"mfc": [1, 1, 0]},
            "gas_channels": [
                dict(
                    channel_index=i,
                    channel_number=i + 1,
                    target_percent=0.0,
                    actual_percent=0.1,
                    actual_sccm=0.5,
                    controller_status="N",
                    readback="measured",
                    error=None,
                    full_scale_sccm=500.0,
                    full_scale_source="RFS",
                    min_setpoint_percent=2.0,
                )
                for i in range(3)
            ],
            "gas_valves": [
                dict(channel_index=i, channel_number=i + 1, open=False, verified=True)
                for i in range(3)
            ],
        },
    )
    state.update(changes)
    return state


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Fake:
    """Answers labctl, git and systemctl calls; records every call."""

    def __init__(self):
        self.calls = []
        self.state = furnace()
        self.gas = {"set": None, "valve": False}
        self.gas_flow = None  # flow % reported while open; None follows the setpoint
        self.echo = True
        self.stop_result = "confirmed"
        self.heat = None  # callable(state, count) for heat runs
        self.state_reads = 0
        self.git = {"HEAD": OLD, "origin": NEW, "diff": "src/furnace/service.py\n"}
        self.units = {}
        self.all_state = {"ok": True, "devices": {}, "control": [], "run": None}

    def verbs(self):
        out = []
        for argv, _ in self.calls:
            if argv[0] != b.LABCTL:
                out.append(" ".join(argv[:4]))
                continue
            words = argv[1:]
            if "--session" in words:
                at = words.index("--session")
                words = words[:at] + words[at + 2 :]
            out.append(" ".join(words))
        return out

    def __call__(self, argv, capture_output, text, timeout, input, check):
        self.calls.append((argv, input))
        rc, out = self.answer(argv, input)
        text_out = out if isinstance(out, str) else json.dumps(out) + "\n"
        return subprocess.CompletedProcess(argv, rc, text_out, "")

    def gas_state(self):
        state = copy.deepcopy(self.state)
        channel, valve = state["flow"]["gas_channels"][0], state["flow"]["gas_valves"][0]
        if self.gas["set"] is not None:
            channel["target_percent"] = self.gas["set"]
            flow = self.gas_flow if self.gas_flow is not None else self.gas["set"]
            channel["actual_percent"] = flow if self.gas["valve"] else 0.0
        valve["open"] = self.gas["valve"]
        valve["verified"] = self.echo
        return state

    def answer(self, argv, stdin):
        if argv[0] == "git":
            return self.git_answer(argv[3:])
        if argv[0] == "systemctl":
            unit = argv[2]
            info = dict(
                Id=unit,
                ActiveState="active",
                MainPID="10",
                WorkingDirectory="/opt/mg400",
                DropInPaths="",
            )
            info.update(self.units.get(unit, {}))
            return 0, "".join(f"{k}={v}\n" for k, v in info.items())
        args = [a for a in argv[1:] if a not in ("--session",) and not a.startswith("bench-")]
        device, verb = args[0], args[1]
        if device == "restart":
            return 0, "restarted\n"
        if device == "all" and verb == "state":
            return 0, self.all_state
        if verb == "stop":
            ok = self.stop_result == "confirmed"
            return (0 if ok else 3), {"ok": ok, "results": {"furnace": self.stop_result}}
        if verb == "gas-off":
            return 3, {"ok": False, "results": {"gas 1": "unconfirmed"}}
        if verb in ("take", "release"):
            return 0, {"ok": True}
        if verb == "describe":
            props = {"temperature_c": {"maximum": 1000}, "ramp_rate_c_per_min": {"maximum": 100}}
            return 0, {
                "ok": True,
                "commands": {"apply_setpoint": {"params": {"properties": props}}},
            }
        if verb == "sequence":
            self.sequence = json.loads(stdin)
            return 0, {"ok": True}
        if verb == "state":
            self.state_reads += 1
            if self.heat:
                self.heat(self.state, self.state_reads)
            return 0, {"ok": True, "state": self.gas_state(), "mine": False}
        if verb == "call":
            action = args[2]
            params = dict(p.split("=", 1) for p in args[3:])
            if action == "set_gas_flow":
                self.gas["set"] = float(params["flow_percent"])
                self.gas["valve"] = self.gas["set"] > 0
            if action == "set_gas_valve" and params["open"] == "false":
                self.gas["valve"] = False
            return 0, {"ok": True, "state": self.gas_state()}
        raise AssertionError(argv)

    def git_answer(self, args):
        if args[:1] == ["rev-parse"]:
            return 0, (self.git["HEAD"] if args[1] == "HEAD" else self.git["origin"]) + "\n"
        if args[:1] == ["status"] or args[:1] == ["fetch"] or args[:1] == ["merge-base"]:
            return 0, ""
        if args[:1] == ["diff"]:
            return 0, self.git["diff"]
        if args[:1] == ["log"]:
            return 0, "Merge pull request #530 from someone/claude/bench-entry\n"
        if args[:1] == ["switch"]:
            self.git["HEAD"] = args[-1]
            return 0, ""
        raise AssertionError(args)


@pytest.fixture
def fake(monkeypatch, tmp_path):
    fake = Fake()
    clock = Clock()
    monkeypatch.setattr(b.subprocess, "run", fake)
    monkeypatch.setattr(b, "clock", clock)
    monkeypatch.setattr(b, "sleep", clock.sleep)
    monkeypatch.setattr(b, "REQUIRE_ROOT", False)
    monkeypatch.setattr(b, "WORK_ROOT", tmp_path / "work")
    monkeypatch.setattr(b, "MARK_LOG_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir()
    fake.clock, fake.tmp = clock, tmp_path
    return fake


def run(module, argv, capsys):
    code = b.main(
        module.NAME,
        module.build_parser,
        module.body,
        argv=argv,
        kind="deployments" if module.NAME.endswith("deploy") else "investigations",
    )
    last = capsys.readouterr().out.strip().splitlines()[-1]
    return code, json.loads(last)


# Shared checks ------------------------------------------------------------------


def test_furnace_problems_lists_each_reason():
    assert b.furnace_problems(furnace()) == []
    state = furnace(locked=True, lease={"holder": "agent-x"})
    state["flow"]["gas_valves"][1]["open"] = True
    state["flow"]["gas_channels"][0]["target_percent"] = 5
    state["sequence"] = {"running": True, "phase": "holding"}
    text = "; ".join(b.furnace_problems(state))
    for part in ("locked", "agent-x", "Gas 2 valve open", "Gas 1 target 5", "holding"):
        assert part in text


def test_unknown_gas_target_and_valve_pass():
    state = furnace()
    state["flow"]["gas_channels"][0]["target_percent"] = None
    state["flow"]["gas_valves"][0]["open"] = None
    assert b.gas_problems(state) == []


def test_not_root_is_refused(monkeypatch, capsys):
    monkeypatch.setattr(b, "REQUIRE_ROOT", True)
    monkeypatch.setattr(b.os, "geteuid", lambda: 1000)
    code = b.main(status.NAME, status.build_parser, status.body, argv=[])
    assert code == 1
    assert "sudo -n /opt/mg400/scripts/bench/status.py" in capsys.readouterr().out


def test_mark_log_path_covers_the_file_date_and_the_next_day(tmp_path):
    (tmp_path / "2026-12-18.en.md").write_text("x")
    (tmp_path / "2026-12-21.en.md").write_text("x")
    day = datetime.date(2026, 12, 22)
    assert b.mark_log_path(day, tmp_path).name == "2026-12-21.en.md"
    assert b.mark_log_path(day + datetime.timedelta(days=1), tmp_path).name == "2026-12-23.en.md"


# Status and gas check -------------------------------------------------------------


def test_status_reads_only(fake, capsys):
    fake.all_state["devices"] = {"furnace": furnace(), "robot": {"busy": False}, "stage": {}}
    code, result = run(status, [], capsys)
    assert code == 0 and result["outcome"] == "ok"
    sent = [v for v in fake.verbs() if v.split()[1:2] in (["take"], ["call"], ["restart"])]
    assert sent == []


def test_gas_check_closes_without_change_and_releases(fake, capsys):
    code, result = run(gas_check, [], capsys)
    assert code == 0, result
    verbs = fake.verbs()
    assert verbs[1] == "furnace take" and verbs[-1] == "furnace release"
    assert verbs.count("furnace call set_gas_valve channel_index=0 open=false") == 1
    assert not any("set_gas_flow" in v for v in verbs)
    assert result["channels"]["1"]["echo"] is True


def test_gas_check_refuses_when_a_valve_is_open(fake, capsys):
    fake.state["flow"]["gas_valves"][0]["open"] = True
    fake.gas["valve"] = True
    code, result = run(gas_check, [], capsys)
    assert code == 1 and "valve open" in result["message"]
    assert "furnace take" not in fake.verbs()


# Gas run ------------------------------------------------------------------------


@pytest.mark.parametrize("step", ["101%:60", "0sccm:60", "50sccm:4", "50sccm:1801", "5:60"])
def test_gas_step_outside_the_caps_is_a_usage_error(fake, step):
    with pytest.raises(SystemExit) as error:
        gas_run.build_parser().parse_args(["--gas", "1", "--step", step])
    assert error.value.code == 2


@pytest.mark.parametrize(
    "step, reason", [("501sccm:10", "above 100 %"), ("9sccm:10", "below the minimum 2 %")]
)
def test_gas_setpoint_outside_full_scale_is_refused_before_take(fake, capsys, step, reason):
    code, result = run(gas_run, ["--gas", "1", "--step", step], capsys)
    assert code == 1 and reason in result["message"]
    assert "furnace take" not in fake.verbs()


def test_gas_full_scale_is_accepted(fake, capsys):
    argv = ["--gas", "1", "--step", "500sccm:10", "--step", "100%:10", "--dry-run"]
    code, result = run(gas_run, argv, capsys)
    assert code == 0, result
    assert [s["percent"] for s in result["steps"]] == [100.0, 100.0]


def test_gas_without_cylinder_is_refused(fake, capsys):
    code, result = run(gas_run, ["--gas", "2", "--step", "10%:10"], capsys)
    assert code == 1 and "no cylinder" in result["message"]
    assert fake.calls == []


def test_gas_run_steps_close_and_release(fake, capsys):
    code, result = run(gas_run, ["--gas", "1", "--step", "50sccm:9", "--step", "4%:6"], capsys)
    assert code == 0, result
    verbs = fake.verbs()
    assert "furnace call set_gas_flow channel_index=0 flow_percent=10.0" in verbs
    assert "furnace call set_gas_flow channel_index=0 flow_percent=4.0" in verbs
    close = verbs.index("furnace call set_gas_flow channel_index=0 flow_percent=0")
    assert verbs[close + 1] == "furnace call set_gas_valve channel_index=0 open=false"
    assert verbs[-1] == "furnace release"
    assert result["steps"][0] == {"percent": 10.0, "sccm": 50.0, "seconds": 9}


def test_gas_run_over_flow_closes_and_stops(fake, capsys):
    fake.gas_flow = 25.0
    code, result = run(gas_run, ["--gas", "1", "--step", "10%:30"], capsys)
    assert code == 3 and "points above" in result["message"]
    verbs = fake.verbs()
    assert "furnace call set_gas_valve channel_index=0 open=false" in verbs
    assert verbs[-1] == "furnace release"


def test_gas_run_without_echo_sends_gas_off_and_reports_unsafe(fake, capsys):
    original = fake.answer

    def no_echo_on_close(argv, stdin):
        rc, out = original(argv, stdin)
        if "open=false" in argv:
            out["state"]["flow"]["gas_valves"][0]["verified"] = False
        return rc, out

    fake.answer = no_echo_on_close
    code, result = run(gas_run, ["--gas", "1", "--step", "10%:6"], capsys)
    assert code == 4 and "close not verified" in result["message"]
    assert "furnace gas-off 0" in fake.verbs()


def test_gas_run_dry_run_sends_nothing(fake, capsys):
    code, result = run(gas_run, ["--gas", "1", "--step", "50sccm:60", "--dry-run"], capsys)
    assert code == 0 and result["outcome"] == "dry-run"
    assert fake.verbs() == ["furnace state"]


def test_gas_run_refuses_without_gas_port(fake, capsys):
    fake.state["flow"]["connected"] = False
    code, result = run(gas_run, ["--gas", "1", "--step", "10%:6"], capsys)
    assert code == 1 and "gas_check.py" in result["message"]


# Heat run -----------------------------------------------------------------------


def heating(rate_per_read, target, hold_reads=3):
    """A furnace that ramps by rate_per_read each state read, holds, then completes."""
    progress = {"holding": 0}

    def step(state, count):
        if count == 1:
            return
        seq = state["sequence"]
        state["control_mode"] = "SEQUENCE"
        state["sample_time"] += 2
        if seq["phase"] in ("idle", "ramping"):
            state["pv_c"] = min(target, state["pv_c"] + rate_per_read)
            seq.update(running=True, phase="holding" if state["pv_c"] >= target else "ramping")
        elif seq["phase"] == "holding":
            progress["holding"] += 1
            if progress["holding"] >= hold_reads:
                seq.update(running=False, phase="complete")

    return step


def test_heat_run_completes_stops_once_and_releases(fake, capsys):
    fake.heat = heating(0.4, 30)
    code, result = run(
        heat_run, ["--target", "30", "--ramp", "15", "--hold", "1", "--cool-min", "0.5"], capsys
    )
    assert code == 0, result
    verbs = fake.verbs()
    assert fake.sequence == {
        "steps": [{"temperature_c": 30.0, "ramp_rate_c_per_min": 15.0, "hold_minutes": 1.0}]
    }
    assert verbs.count("furnace stop") == 1
    assert verbs.index("furnace stop") < verbs.index("furnace release")
    assert result["cooling_pv"] == 30


def test_heat_run_overshoot_stops(fake, capsys):
    def overshoot(state, count):
        if count > 1:
            state["sequence"].update(running=True, phase="ramping")
            state["pv_c"] = 50.0

    fake.heat = overshoot
    code, result = run(
        heat_run, ["--target", "30", "--ramp", "15", "--hold", "1", "--cool-min", "0"], capsys
    )
    assert code == 3 and "above target" in result["message"]
    assert fake.verbs().count("furnace stop") == 1


def test_heat_run_fast_rise_stops(fake, capsys):
    fake.heat = heating(5, 200)  # 5 C per 2 s read = 150 C/min against a 10 C/min ramp
    code, result = run(
        heat_run, ["--target", "200", "--ramp", "10", "--hold", "1", "--cool-min", "0"], capsys
    )
    assert code == 3 and "rise" in result["message"]


def test_heat_run_link_loss_with_unconfirmed_stop_is_unsafe(fake, capsys):
    def lost(state, count):
        if count > 2:
            state["controller_link"] = {"state": "lost"}

    fake.heat = lost
    fake.stop_result = "unconfirmed"
    code, result = run(
        heat_run, ["--target", "30", "--ramp", "15", "--hold", "1", "--cool-min", "0"], capsys
    )
    assert code == 4 and "not confirmed" in result["message"]


def test_heat_run_refuses_hot_furnace_and_sends_nothing(fake, capsys):
    fake.state["pv_c"] = 40.0
    code, result = run(heat_run, ["--target", "30", "--ramp", "15", "--hold", "1"], capsys)
    assert code == 1 and "not below the target" in result["message"]
    assert "furnace take" not in fake.verbs()


def test_heat_run_target_above_native_cap_is_a_usage_error(fake):
    with pytest.raises(SystemExit):
        heat_run.build_parser().parse_args(["--target", "1200", "--ramp", "5", "--hold", "1"])


# Deploy -------------------------------------------------------------------------


@pytest.fixture
def furnace_restart(fake, monkeypatch):
    reads = {"n": 0}

    def http_json(url, timeout=3):
        reads["n"] += 1
        if fake.git["HEAD"] == NEW and any("restart" in v for v in fake.verbs()):
            return furnace(instance="i-new", sample_time=100.0 + reads["n"])
        return furnace()

    monkeypatch.setattr(b, "http_json", http_json)
    return reads


def test_furnace_deploy_switches_restarts_verifies_and_logs(fake, furnace_restart, capsys):
    argv = ["--title", "bench entrypoints", "--purpose", "Fixed bench scripts."]
    code, result = run(furnace_deploy, argv, capsys)
    assert code == 0, result
    verbs = fake.verbs()
    assert ["git", "-C", "/opt/mg400", "switch", "--quiet", "--detach", NEW] in [
        c for c, _ in fake.calls
    ]
    assert "restart furnace" in verbs and not any("--force" in v for v in verbs)
    log = (fake.tmp / "logs").glob("*.en.md")
    text = next(log).read_text()
    assert "Author: Mark. Branch `main`, commit `bbbbbbb` (PR #530 `claude/bench-entry`)" in text
    assert "instance `i-old` changed to `i-new`" in text
    assert f"switch --detach {OLD[:7]}" in text


def test_furnace_deploy_refuses_install_changes(fake, furnace_restart, capsys):
    fake.git["diff"] = "uv.lock\nsrc/x.py\n"
    code, result = run(furnace_deploy, ["--title", "t", "--purpose", "p"], capsys)
    assert code == 1 and "uv.lock" in result["message"]
    assert fake.git["HEAD"] == OLD and "restart furnace" not in fake.verbs()


def test_furnace_deploy_refuses_a_busy_furnace(fake, monkeypatch, capsys):
    monkeypatch.setattr(b, "http_json", lambda url, timeout=3: furnace(lease={"holder": "agent-y"}))
    code, result = run(furnace_deploy, ["--title", "t", "--purpose", "p"], capsys)
    assert code == 1 and "agent-y" in result["message"]
    assert fake.git["HEAD"] == OLD


def test_furnace_deploy_without_new_instance_is_unsafe(fake, monkeypatch, capsys):
    monkeypatch.setattr(b, "http_json", lambda url, timeout=3: furnace())
    code, result = run(furnace_deploy, ["--title", "t", "--purpose", "p"], capsys)
    assert code == 4 and "Recovery" in result["message"]


def test_furnace_deploy_dry_run_changes_nothing(fake, furnace_restart, capsys):
    code, result = run(furnace_deploy, ["--title", "t", "--purpose", "p", "--dry-run"], capsys)
    assert code == 0 and result["outcome"] == "dry-run"
    assert fake.git["HEAD"] == OLD and "restart furnace" not in fake.verbs()
    assert list((fake.tmp / "logs").iterdir()) == []


def test_web_deploy_refuses_a_held_device(fake, capsys):
    fake.all_state["control"] = [{"device": "robot", "holder": "agent-chip"}]
    code, result = run(web_deploy, ["--title", "t", "--purpose", "p"], capsys)
    assert code == 1 and "agent-chip" in result["message"]
    assert fake.git["HEAD"] == OLD


def test_web_deploy_restarts_orch_and_checks_8082(fake, monkeypatch, capsys):
    def after_restart(argv, stdin):
        if argv[:3] == [b.LABCTL, "restart", "orch"]:
            fake.units["mg400-orchestrator.service"] = {"MainPID": "22"}
        return Fake.answer(fake, argv, stdin)

    fake.answer = after_restart
    monkeypatch.setattr(b, "http_status", lambda url, timeout=3: 200)
    monkeypatch.setattr(b, "http_json", lambda url, timeout=3: {"console": {"commit": NEW[:7]}})
    code, result = run(web_deploy, ["--title", "t", "--purpose", "p"], capsys)
    assert code == 0, result
    assert result["pid"] == ["10", "22"]
    text = next((fake.tmp / "logs").glob("*.en.md")).read_text()
    assert "`mg400-twin-test` (PID 10) were not restarted" in text
