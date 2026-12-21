#!/usr/bin/python3
"""Supervised gas flow steps on 1 channel of a stopped furnace, then close and verify zero.

Author: Mark.

Usage: sudo -n /opt/mg400/scripts/bench/gas_run.py --gas 1 --step 50sccm:60 [--step 10%:30 ...]
       [--session NAME] [--dry-run]

A step is FLOW:SECONDS. FLOW is sccm (`50sccm`) or percent of full scale (`10%`).
Only connected gases are accepted (Gas 1, O2). The flow cap is 200 sccm and 40 % of full
scale. Each step lasts 5 to 1800 s; all steps together at most 3600 s.

Checks before the first command: furnace stopped, unlocked, no fault, no sequence, lease
free, gas port connected, relay board answering, all gas targets 0 and valves closed.
After `take`, the channel must read a measured flow within +/-2 %.

Watchdog, every 3 s: a failed call, a fault or lock, a furnace that is no longer stopped,
a flow that is not measured, an MFC status other than N, A or Z, a flow more than 10 points
above the setpoint, or a flow that collapses after it reached half the setpoint. Then the
script closes the channel at once.

Close: `set_gas_flow 0`, then `set_gas_valve open=false` with the relay echo. If a close
call fails, 1 `labctl furnace gas-off CHANNEL`. Then the flow must read within +/-2 % for
2 reads in a row within 60 s. Release the lease.
"""

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib as b  # noqa: E402

NAME = "gas_run"
CAP_SCCM = 200.0
CAP_PERCENT = 40.0
STEP_S = (5, 1800)
TOTAL_S = 3600
MAX_STEPS = 10
POLL_S = 3
OVER_POINTS = 10.0
ZERO_WAIT_S = 60
STEP = re.compile(r"^(\d+(?:\.\d+)?)(sccm|%):(\d+)$")


def step_arg(text):
    match = STEP.fullmatch(text.strip())
    if not match:
        raise argparse.ArgumentTypeError("use FLOW:SECONDS, for example 50sccm:60 or 10%:30")
    value, unit, seconds = float(match.group(1)), match.group(2), int(match.group(3))
    if not STEP_S[0] <= seconds <= STEP_S[1]:
        raise argparse.ArgumentTypeError(
            f"step time {seconds} s is not in {STEP_S[0]} to {STEP_S[1]} s"
        )
    if value <= 0:
        raise argparse.ArgumentTypeError("flow must be above 0; the script closes at the end")
    if unit == "sccm" and value > CAP_SCCM:
        raise argparse.ArgumentTypeError(f"{value:g} sccm is above the {CAP_SCCM:g} sccm cap")
    if unit == "%" and value > CAP_PERCENT:
        raise argparse.ArgumentTypeError(f"{value:g} % is above the {CAP_PERCENT:g} % cap")
    return dict(value=value, unit=unit, seconds=seconds, text=text)


def build_parser():
    parser = b.parser(NAME, __doc__.splitlines()[0])
    b.add_session(parser, NAME)
    parser.add_argument("--gas", type=int, choices=(1, 2, 3), required=True, help="Gas 1 to 3")
    parser.add_argument("--step", type=step_arg, action="append", required=True)
    return parser


def to_percent(step, channel):
    """Setpoint in percent of full scale, and in sccm when the full scale is known."""
    scale = channel.get("full_scale_sccm")
    if step["unit"] == "%":
        percent = step["value"]
        sccm = percent * scale / 100 if scale else None
    else:
        if not scale:
            raise b.Refused(f"{step['text']}: the full scale is unknown, give the flow in %")
        sccm = step["value"]
        percent = sccm / scale * 100
    if percent > CAP_PERCENT or (sccm is not None and sccm > CAP_SCCM):
        raise b.Refused(
            f"{step['text']}: {percent:.2f} % / {sccm} sccm is above the cap "
            f"({CAP_PERCENT:g} %, {CAP_SCCM:g} sccm)"
        )
    minimum = channel.get("min_setpoint_percent") or 0
    if percent < minimum:
        raise b.Refused(f"{step['text']}: {percent:.2f} % is below the MFC minimum {minimum} %")
    return round(percent, 2), (round(sccm, 2) if sccm is not None else None)


def reading(data, index):
    state = data.get("state") or {}
    channel, valve = b.gas_channel(state, index)
    flow = state.get("flow") or {}
    return dict(
        ok=data.get("ok") is True,
        error=data.get("error"),
        flow=channel.get("actual_percent"),
        sccm=channel.get("actual_sccm"),
        status=channel.get("controller_status"),
        readback=channel.get("readback"),
        ch_error=channel.get("error"),
        valve_open=valve.get("open"),
        echo=valve.get("verified"),
        fault=state.get("fault"),
        locked=state.get("locked"),
        flow_fault=flow.get("fault"),
        mode=state.get("control_mode"),
        pv=state.get("pv_c"),
    )


def problem(r, setpoint=None):
    if not r["ok"]:
        return f"call failed: {r['error']}"
    if r["fault"] or r["locked"] or r["flow_fault"]:
        return f"fault {r['fault']} locked {r['locked']} flow fault {r['flow_fault']}"
    if r["mode"] not in ("STOPPED", None):
        return f"furnace mode {r['mode']}"
    if r["ch_error"] or r["readback"] != "measured" or r["flow"] is None:
        return f"flow not measured: readback {r['readback']} error {r['ch_error']}"
    if r["status"] not in b.GOOD_MFC_STATUS:
        return f"MFC status {r['status']}"
    if setpoint is not None and r["flow"] > setpoint + OVER_POINTS:
        return f"flow {r['flow']} % is more than {OVER_POINTS:g} points above {setpoint} %"
    return None


def body(bench):
    args = bench.args
    index = args.gas - 1
    if args.gas not in b.GAS_CONNECTED:
        raise b.Refused(f"{b.GAS_NAMES[args.gas]} has no cylinder")
    if len(args.step) > MAX_STEPS:
        raise b.Refused(f"at most {MAX_STEPS} steps")
    if sum(s["seconds"] for s in args.step) > TOTAL_S:
        raise b.Refused(f"the steps last more than {TOTAL_S} s together")
    rc, data = bench.lab("furnace", "state")
    state = data.get("state")
    if rc != 0 or not isinstance(state, dict):
        raise b.Refused(f"furnace state read failed: {data.get('error')}")
    bench.say("before: " + b.furnace_summary(state))
    for line in b.gas_summary(state):
        bench.say(line)
    problems = b.furnace_problems(state)
    flow = state.get("flow") or {}
    if flow.get("connected") is not True:
        problems.append("gas port not connected: run gas_check.py first")
    if (flow.get("gas_box") or {}).get("state") != "answering":
        problems.append(f"gas box {(flow.get('gas_box') or {}).get('state')}, not answering")
    if problems:
        raise b.Refused("; ".join(problems))
    channel, _ = b.gas_channel(state, index)
    steps = []
    for step in args.step:
        percent, sccm = to_percent(step, channel)
        steps.append(dict(percent=percent, sccm=sccm, seconds=step["seconds"]))
    bench.result.update(gas=args.gas, steps=steps)
    bench.say(
        f"{b.GAS_NAMES[args.gas]} plan: "
        + ", ".join(f"{s['percent']} % ({s['sccm']} sccm) {s['seconds']} s" for s in steps)
    )
    if bench.dry_run:
        bench.lab("furnace", "take", changes=True)
        for s in steps:
            bench.lab(
                "furnace",
                "call",
                "set_gas_flow",
                f"channel_index={index}",
                f"flow_percent={s['percent']}",
                changes=True,
            )
        close_calls(bench, index)
        bench.lab("furnace", "release", changes=True)
        return bench.finish("dry-run", "checks passed; nothing sent")
    rc, data = bench.lab("furnace", "take", changes=True)
    if rc != 0 or not data.get("ok"):
        raise b.Refused(f"take refused: {data.get('error')}")
    rows = []
    try:
        rc, data = bench.lab("furnace", "call", "inspect_gas_flow", f"channel_index={index}")
        r = reading(data, index)
        rows.append(dict(phase="before", **r))
        why = problem(r) or (
            None if abs(r["flow"]) <= b.FLOW_ZERO_PERCENT else f"flow {r['flow']} % before opening"
        )
        if r["valve_open"] is True:
            why = why or "valve open before the run"
        if why:
            raise b.Refused(f"pre-read: {why}")
        reason = run_steps(bench, index, steps, rows)
    except KeyboardInterrupt as error:
        reason = f"interrupted ({error})"
    except b.Refused:
        b.release(bench, "furnace")
        raise
    except Exception as error:  # Close the gas on any error.
        reason = f"error {error!r}"
    try:
        safe, detail = close(bench, index, rows)
    finally:
        b.release(bench, "furnace")
        bench.write_json("reads.json", rows)
    bench.result.update(close=detail)
    if not safe:
        raise b.Unsafe(f"{reason or 'steps done'}; close not verified: {detail}")
    if reason:
        raise b.Stopped(f"{reason}; closed: {detail}")
    return bench.finish("ok", f"steps done; closed: {detail}")


def run_steps(bench, index, steps, rows):
    """Run the steps. Return None when done, or the reason for an early close."""
    for s in steps:
        rc, data = bench.lab(
            "furnace",
            "call",
            "set_gas_flow",
            f"channel_index={index}",
            f"flow_percent={s['percent']}",
            changes=True,
        )
        r = reading(data, index)
        rows.append(dict(phase=f"set {s['percent']}", **r))
        why = problem(r, s["percent"])
        if not why and not (r["valve_open"] is True and r["echo"] is True):
            why = f"valve open {r['valve_open']} echo {r['echo']} after the setpoint"
        if why:
            return f"at set {s['percent']} %: {why}"
        bench.say(
            f"step {s['percent']} %: flow {r['flow']} % ({r['sccm']} sccm) status {r['status']}"
        )
        start, peak = b.clock(), r["flow"]
        while b.clock() - start < s["seconds"]:
            b.sleep(POLL_S)
            rc, data = bench.lab("furnace", "call", "inspect_gas_flow", f"channel_index={index}")
            r = reading(data, index)
            rows.append(dict(phase=f"hold {s['percent']}", **r))
            why = problem(r, s["percent"])
            if (
                not why
                and s["percent"] >= 2
                and peak >= s["percent"] / 2
                and r["flow"] < s["percent"] / 5
            ):
                why = f"flow collapsed to {r['flow']} % (peak {peak} %)"
            if why:
                return f"at {s['percent']} %: {why}"
            peak = max(peak, r["flow"])
            bench.say(f"  flow {r['flow']} % ({r['sccm']} sccm) status {r['status']}")
    return None


def close_calls(bench, index):
    """Setpoint 0, then valve close. Return both (exit code, JSON) pairs."""
    flow0 = bench.lab(
        "furnace", "call", "set_gas_flow", f"channel_index={index}", "flow_percent=0", changes=True
    )
    valve = bench.lab(
        "furnace", "call", "set_gas_valve", f"channel_index={index}", "open=false", changes=True
    )
    return flow0, valve


def close(bench, index, rows):
    """Close the channel. Return (verified, detail)."""
    (rc1, data1), (rc2, data2) = close_calls(bench, index)
    a = reading(data1, index)
    rows.append(dict(phase="close flow 0", **a))
    v = reading(data2, index)
    rows.append(dict(phase="close valve", **v))
    closed = (
        rc1 == 0
        and rc2 == 0
        and a["ok"]
        and v["ok"]
        and v["valve_open"] is False
        and v["echo"] is True
    )
    detail = f"flow 0 ok {a['ok']}, valve open {v['valve_open']} echo {v['echo']}"
    if not closed:
        rc, data = bench.lab("furnace", "gas-off", str(index), session=False, timeout=90)
        results = data.get("results") or {}
        detail += f"; gas-off rc {rc} {results}"
        closed = rc == 0 and bool(results) and all(x == "confirmed" for x in results.values())
    near, deadline = 0, b.clock() + ZERO_WAIT_S
    while b.clock() < deadline:
        b.sleep(POLL_S)
        rc, data = bench.lab("furnace", "call", "inspect_gas_flow", f"channel_index={index}")
        r = reading(data, index)
        rows.append(dict(phase="after close", **r))
        near = near + 1 if (r["flow"] is not None and abs(r["flow"]) <= b.FLOW_ZERO_PERCENT) else 0
        if near >= 2:
            return closed, f"{detail}; flow {r['flow']} % ({r['sccm']} sccm)"
    return False, f"{detail}; flow not within +/-{b.FLOW_ZERO_PERCENT:g} % in {ZERO_WAIT_S} s"


if __name__ == "__main__":
    raise SystemExit(b.main(NAME, build_parser, body))
