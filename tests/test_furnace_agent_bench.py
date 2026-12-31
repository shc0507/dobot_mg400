"""tools.bench: one bench script of the Console, one verdict. A fake script stands in."""

from __future__ import annotations

import json
import sys
import tomllib

import pytest
from tools.bench import SETTINGS, build, run
from tools.console import SESSION


@pytest.fixture
def script(tmp_path, monkeypatch):
    """A stand-in for the bench scripts: it writes down its arguments and answers as told."""
    log, say = tmp_path / "calls.txt", tmp_path / "say.json"
    fake = tmp_path / "fake.py"
    fake.write_text(
        "import json, sys\n"
        f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        f"say = json.load(open({str(say)!r}))\n"
        "print('> labctl robot move 1 2 3 4')\n"
        "print(json.dumps(say['line'])) if say['line'] is not None else None\n"
        "sys.exit(say['exit'])\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("QUMUS_FURNACE_BENCH", f"{sys.executable} {fake} {{name}}")
    monkeypatch.delenv("QUMUS2_FURNACE_SIM", raising=False)

    def answer(line, exit_code=0):
        say.write_text(json.dumps({"line": line, "exit": exit_code}), encoding="utf-8")

    return answer, log


def test_the_settings_copy_differs_only_in_the_held_width():
    root = SETTINGS.parents[3]
    installed = tomllib.loads((root / "config" / "chip_transfer.toml").read_text(encoding="utf-8"))
    copy = tomllib.loads(SETTINGS.read_text(encoding="utf-8"))
    changed = {
        (section, key): (values[key], copy[section][key])
        for section, values in installed.items()
        if isinstance(values, dict)
        for key in values
        if copy[section][key] != values[key]
    }
    assert list(changed.values()) == [([2.9, 4.3], [2.8, 4.3])]
    for (section, key), (value, _) in changed.items():
        copy[section][key] = value
    assert copy == installed


def test_the_scripts_end_is_the_verdict(script):
    answer, log = script
    answer(
        {
            "ok": True,
            "outcome": "done",
            "cmd": "to-crucible",
            "chip_at": "trench",
            "result_dir": "/x",
        }
    )
    out = run("chip_transfer", ["to-crucible"])
    assert out["verdict"] == "confirmed" and out["evidence"] == [
        "the script ended done; chip at trench"
    ]
    assert out["to"].startswith("the installed Console") and out["steps"] == [
        "> labctl robot move 1 2 3 4"
    ]
    assert log.read_text().splitlines() == [
        f"chip_transfer to-crucible --config {SETTINGS} --session {SESSION}"
    ]  # run once

    answer(
        {
            "ok": False,
            "outcome": "refused",
            "stop": {"code": "PRECHECK_FURNACE_HOT", "message": "the furnace reads 80 C"},
        },
        1,
    )
    assert (
        run("chip_transfer", ["to-tray"])["verdict"],
        run("chip_transfer", ["to-tray"])["reason"],
    ) == ("refused", "the furnace reads 80 C")
    answer(
        {
            "ok": False,
            "outcome": "stopped",
            "stop": {"code": "YAW", "message": "the chip turned", "resume_allowed": True},
        },
        3,
    )
    stopped = run("chip_transfer", ["to-crucible"])
    assert stopped["verdict"] == "failed" and stopped["output"]["stop"]["resume_allowed"] is True
    answer({"ok": False, "outcome": "stopped", "stop": {"code": "X", "message": "no readback"}}, 4)
    assert (
        run("chip_transfer", ["to-crucible"])["verdict"] == "error"
    )  # the safe state is not verified
    answer(None, 1)
    assert run("arm_status", [])["verdict"] == "error"  # no answer is not a result


def test_a_dry_run_is_never_confirmed(script):
    answer, _ = script
    answer(
        {
            "script": "heat_run",
            "dry_run": True,
            "ok": True,
            "outcome": "dry-run",
            "message": "checks passed",
        }
    )
    dry = run("heat_run", ["--target", "80", "--ramp", "10", "--hold", "1", "--dry-run"])
    assert (
        dry["verdict"] == "unconfirmed" and dry["dry_run"] and "nothing was sent" in dry["reason"]
    )
    answer(
        {
            "ok": False,
            "outcome": "stopped",
            "simulated": {"arm_moves": 7},
            "stop": {"code": "CAMERA_BUMPED", "message": "walls moved"},
        },
        3,
    )
    assert run("chip_transfer", ["to-crucible", "--dry-run"])["verdict"] == "refused"


def test_in_a_simulation_nothing_reaches_the_real_bench(script, monkeypatch):
    answer, log = script
    answer({"ok": True, "outcome": "done", "chip_at": "trench", "simulated": {"arm_moves": 20}})
    out = run("chip_transfer", ["to-crucible"], sim=True)
    assert out["verdict"] == "confirmed" and out["to"] == "the script's simulator"
    monkeypatch.setenv("QUMUS2_FURNACE_SIM", "1")  # the environment asks for the simulator
    run("pick_check", ["--count", "2"])
    assert log.read_text().splitlines() == [
        f"chip_transfer to-crucible --config {SETTINGS} --sim --session {SESSION}",
        f"pick_check --count 2 --sim --session {SESSION}",
    ]
    refused = run("heat_run", ["--target", "80", "--ramp", "10", "--hold", "1"])
    assert refused["verdict"] == "refused" and "no simulator" in refused["reason"]
    assert len(log.read_text().splitlines()) == 2  # the heating script was not started
    answer(
        {
            "ok": True,
            "outcome": "done",
            "cmd": "finish",
            "would_send": ["robot disable", "robot release"],
        }
    )
    listed = run("chip_transfer", ["finish"])  # the simulator of ``finish`` does nothing
    assert listed["verdict"] == "unconfirmed" and listed["output"]["would_send"] == [
        "robot disable",
        "robot release",
    ]
    assert build("arm_status", [], True)[-1].endswith("arm_status") and "--sim" not in build(
        "chip_transfer", ["status"], True
    )
    assert "--dry-run" in build(
        "gas_run", ["--dry-run"], True
    )  # these read the real bench and send nothing
    assert run("web_deploy", [])["verdict"] == "refused"  # not a script of this tool


def test_the_installed_copy_is_what_runs(monkeypatch):
    monkeypatch.delenv("QUMUS_FURNACE_BENCH", raising=False)
    assert build("chip_transfer", ["finish"], False) == [
        "sudo",
        "-n",
        "/opt/mg400/scripts/bench/chip_transfer.py",
        "finish",
        "--config",
        str(SETTINGS),
        "--session",
        SESSION,
    ]
    assert SETTINGS.exists()  # the station's copy of the settings
    assert "--config" not in build("pick_check", [], False)  # only the transfer gets it
    given = build("chip_transfer", ["to-tray", "--config", "/tmp/other.toml"], False)
    assert given.count("--config") == 1 and "/tmp/other.toml" in given  # a given one stays
    assert "--chip=-17,-246" in build("chip_transfer", ["to-crucible", "--chip", "-17,-246"], False)
    assert build("chip_transfer", ["to-crucible", "--dry-run"], False)[3:5] == [
        "to-crucible",
        "--dry-run",
    ]  # an option is no value
    own = build("chip_transfer", ["to-tray", "--session", "other"], False)
    assert (
        own.count("--session") == 1 and own[own.index("--session") + 1] == "other"
    )  # a given one stays
    assert build("arm_status", [], False) == [
        "sudo",
        "-n",
        "/opt/mg400/scripts/bench/arm_status.py",
    ]  # it holds nothing


def test_a_wrong_command_line_is_a_refusal_and_says_how_to_write_a_negative_value(
    script, tmp_path, monkeypatch
):
    import sys as _sys

    fake = tmp_path / "usage.py"  # as argparse does: the usage on stderr, exit 2, no JSON line
    fake.write_text(
        "import sys\n"
        "sys.stderr.write('usage: chip_transfer.py ...\\n'\n"
        "    'error: argument --chip: expected one argument\\n')\n"
        "sys.exit(2)\n"
    )
    monkeypatch.setenv("QUMUS_FURNACE_BENCH", f"{_sys.executable} {fake} {{name}}")
    out = run("chip_transfer", ["to-crucible", "--chip", "-17,-246"])
    assert (
        out["verdict"] == "refused"
        and "expected one argument" in out["reason"]
        and "--chip=-17,-246" in out["check"]
    )


def test_a_place_the_script_could_not_measure_is_not_confirmed(script, tmp_path):
    answer, _ = script
    answer(
        {
            "ok": True,
            "outcome": "done",
            "cmd": "to-crucible",
            "chip_at": "trench",
            "result": {"placed": {"after_lift_status": "not valid: gap to rim +Y -0.09 mm < 0"}},
        }
    )
    out = run("chip_transfer", ["to-crucible"])
    assert (
        out["verdict"] == "unconfirmed"
        and "gap to rim" in out["reason"]
        and "t_pl_after_overlay.jpg" in out["check"]
    )
    (tmp_path / "result.json").write_text(
        json.dumps({"result": {"placed": {"after_lift_status": "not valid: width"}}})
    )
    answer(
        {
            "ok": True,
            "outcome": "done",
            "cmd": "resume",
            "chip_at": "trench",
            "result": {},
            "result_dir": str(tmp_path),
        }
    )
    assert (
        run("chip_transfer", ["resume"])["verdict"] == "unconfirmed"
    )  # resume keeps it in its result folder
    answer(
        {
            "ok": True,
            "outcome": "done",
            "cmd": "to-crucible",
            "chip_at": "trench",
            "result": {"placed": {"after_lift_status": "ok"}},
        }
    )
    assert run("chip_transfer", ["to-crucible"])["verdict"] == "confirmed"
    answer({"ok": True, "outcome": "done", "cmd": "to-tray", "chip_at": "tray", "result": {}})
    assert (
        run("chip_transfer", ["to-tray"])["verdict"] == "confirmed"
    )  # nothing was put into the trench
