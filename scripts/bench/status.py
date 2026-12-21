#!/usr/bin/python3
"""Read-only overview of the furnace, gas, robot, stage, control leases and services.

Author: Mark.

Usage: sudo -n /opt/mg400/scripts/bench/status.py [--session NAME]

Sends no device command and takes no lease. Reads `labctl all state`, the unit state of
the Console, furnace, robot panel, stage and test Console services, and the Console commit.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib as b  # noqa: E402

NAME = "status"
UNITS = (
    "mg400-orchestrator.service",
    "mg400-furnace.service",
    "mg400-web-panel.service",
    "mg400-stage-panel.service",
    "mg400-twin-test.service",
)


def build_parser():
    parser = b.parser(NAME, __doc__.splitlines()[0])
    b.add_session(parser, NAME)
    return parser


def robot_summary(state):
    state = state or {}
    if "error" in state and len(state) == 1:
        return f"robot: {state['error']}"
    return (
        f"robot: connected {state.get('connected')}, enabled {state.get('enabled')}, "
        f"mode {state.get('robot_mode')}, busy {state.get('busy')}, alarm {state.get('alarm')}, "
        f"actual {state.get('actual')}"
    )


def stage_summary(state):
    state = state or {}
    if "error" in state and len(state) == 1:
        return f"stage: {state['error']}"
    return f"stage: connected {state.get('connected')}, busy {state.get('busy')}"


def body(bench):
    rc, data = bench.lab("all", "state", timeout=60)
    bench.write_json("all_state.json", data)
    units = {}
    for unit in UNITS:
        try:
            units[unit] = b.unit_info(bench, unit)
        except b.Refused as error:
            units[unit] = {"error": str(error)}
    console = None
    try:
        bench.say(f"> GET {b.CONSOLE_URL}api/console/state")
        console = (b.http_json(b.CONSOLE_URL + "api/console/state", timeout=5) or {}).get("console")
    except (OSError, ValueError) as error:
        bench.say(f"  Console state read failed: {error}")
    if rc != 0 or not data.get("ok"):
        return bench.finish("failed", f"labctl all state failed: {data.get('error')}", units=units)
    devices = data.get("devices") or {}
    furnace = devices.get("furnace") or {}
    bench.say("furnace: " + b.furnace_summary(furnace))
    for line in b.gas_summary(furnace):
        bench.say(line)
    bench.say(robot_summary(devices.get("robot")))
    bench.say(stage_summary(devices.get("stage")))
    control = data.get("control") or []
    for item in control:
        bench.say(f"control: {item.get('device')} held by {item.get('holder')}")
    if not control:
        bench.say("control: no device is held")
    run = data.get("run")
    bench.say(f"run: {run.get('run_id') if isinstance(run, dict) else run}")
    for unit, info in units.items():
        bench.say(f"{unit}: {info.get('ActiveState', info.get('error'))} PID {info.get('MainPID')}")
    bench.say(f"Console: {console}")
    return bench.finish(
        "ok",
        "read only; no command sent",
        furnace=b.furnace_summary(furnace),
        gas=b.gas_summary(furnace),
        problems=b.furnace_problems(furnace),
        control=control,
        run=run,
        units={u: {k: i.get(k) for k in ("ActiveState", "MainPID")} for u, i in units.items()},
        console=console,
    )


if __name__ == "__main__":
    raise SystemExit(b.main(NAME, build_parser, body))
