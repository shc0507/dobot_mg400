#!/usr/bin/python3
"""Supervised furnace heat run: 1 native sequence step with a watchdog, a stop and cooling reads.

Author: Mark.

Usage: sudo -n /opt/mg400/scripts/bench/heat_run.py --target 100 --ramp 15 --hold 5
       [--margin 10] [--cool-min 5] [--session NAME] [--dry-run]

Sends no gas command. Checks before the first command: target and ramp within the native
caps that `labctl furnace describe` gives; furnace stopped, unlocked, no fault, no sequence,
lease free, all gas targets 0 and valves closed; controller link connected; PV below target.

Steps: take; `labctl furnace sequence - --start` with 1 step; poll the state every 2 s.
Watchdog (1 `labctl furnace stop` and end): fault or lock; controller link not connected;
3 failed state reads in a row; PV above target + margin; a rise over 60 s faster than
max(2 x ramp, ramp + 5) C/min; the sequence stops or fails; no hold by
1.5 x the ramp time + 15 min; no completion by hold + 15 min after the hold starts.
At the end, 1 `labctl furnace stop` also after native completion, release, then a PV read
every 10 s for the cooling minutes.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib as b  # noqa: E402

NAME = "heat_run"
POLL_S = 2
COOL_POLL_S = 10
MISSES = 3
SLOPE_WINDOW_S = 60


def build_parser():
    parser = b.parser(NAME, __doc__.splitlines()[0])
    b.add_session(parser, NAME)
    parser.add_argument("--target", type=b.number(0, 1000, " C"), required=True, help="C")
    parser.add_argument("--ramp", type=b.number(0.1, 100, " C/min"), required=True, help="C/min")
    parser.add_argument("--hold", type=b.number(0, 1440, " min"), required=True, help="minutes")
    parser.add_argument(
        "--margin", type=b.number(2, 50, " C"), default=10.0, help="stop above target + margin C"
    )
    parser.add_argument(
        "--cool-min", type=b.number(0, 60, " min"), default=5.0, help="cooling read minutes"
    )
    return parser


def native_caps(bench):
    rc, data = bench.lab("furnace", "describe")
    try:
        props = data["commands"]["apply_setpoint"]["params"]["properties"]
        return float(props["temperature_c"]["maximum"]), float(
            props["ramp_rate_c_per_min"]["maximum"]
        )
    except (KeyError, TypeError, ValueError):
        raise b.Refused(f"furnace describe gave no caps: {data.get('error')}") from None


def body(bench):
    args = bench.args
    max_c, max_ramp = native_caps(bench)
    bench.say(f"native caps {max_c:g} C, {max_ramp:g} C/min")
    if args.target > max_c or args.ramp > max_ramp:
        raise b.Refused(
            f"target {args.target:g} C / ramp {args.ramp:g} C/min is above the native caps"
        )
    rc, data = bench.lab("furnace", "state")
    state = data.get("state")
    if rc != 0 or not isinstance(state, dict):
        raise b.Refused(f"furnace state read failed: {data.get('error')}")
    bench.say("before: " + b.furnace_summary(state))
    problems = b.furnace_problems(state)
    if (
        state.get("connected") is not True
        or (state.get("controller_link") or {}).get("state") != "connected"
    ):
        problems.append("controller link not connected")
    pv0 = state.get("pv_c")
    if not isinstance(pv0, (int, float)):
        problems.append(f"PV {pv0} unknown")
    elif pv0 >= args.target:
        problems.append(f"PV {pv0} C is not below the target {args.target:g} C")
    if problems:
        raise b.Refused("; ".join(problems))
    sequence = {
        "steps": [
            {
                "temperature_c": args.target,
                "ramp_rate_c_per_min": args.ramp,
                "hold_minutes": args.hold,
            }
        ]
    }
    reach_s = (args.target - pv0) / args.ramp * 60 * 1.5 + 900
    slope_limit = max(2 * args.ramp, args.ramp + 5)
    bench.result.update(
        sequence=sequence, pv0=pv0, reach_limit_s=round(reach_s), slope_limit=slope_limit
    )
    if bench.dry_run:
        bench.lab("furnace", "take", changes=True)
        bench.lab("furnace", "sequence", "-", "--start", stdin=json.dumps(sequence), changes=True)
        bench.lab("furnace", "stop", session=False, changes=True)
        return bench.finish("dry-run", "checks passed; nothing sent")
    rc, data = bench.lab("furnace", "take", changes=True)
    if rc != 0 or not data.get("ok"):
        raise b.Refused(f"take refused: {data.get('error')}")
    rc, data = bench.lab(
        "furnace", "sequence", "-", "--start", stdin=json.dumps(sequence), changes=True
    )
    if rc != 0 or not data.get("ok"):
        b.release(bench, "furnace")
        raise b.Refused(f"start_sequence refused: {data.get('error') or data.get('message')}")
    bench.say(f"START PV0 {pv0} C")
    try:
        reason = watch(bench, args, reach_s, slope_limit)
    except KeyboardInterrupt as error:
        reason = f"interrupted ({error})"
    except Exception as error:  # Stop the heat on any error.
        reason = f"error {error!r}"
    safe = b.furnace_stop(bench, reason or "end of run")
    b.release(bench, "furnace")
    cool(bench, args.cool_min)
    if not safe:
        raise b.Unsafe(f"{reason or 'run complete'}; the furnace stop is not confirmed")
    if reason:
        raise b.Stopped(f"{reason}; furnace stop confirmed")
    return bench.finish("ok", "run complete; furnace stop confirmed")


def watch(bench, args, reach_s, slope_limit):
    """Poll until the sequence completes. Return None, or the reason to stop."""
    samples = []
    start = b.clock()
    misses, seen_running, holding_at, reached = 0, False, None, False
    while True:
        b.sleep(POLL_S)
        t = b.clock() - start
        rc, data = bench.lab("furnace", "state", timeout=30)
        state = data.get("state")
        if rc != 0 or not isinstance(state, dict):
            misses += 1
            bench.say(f"state read failed {misses}: {data.get('error')}")
            if misses >= MISSES:
                return f"state unavailable {MISSES} times"
            continue
        misses = 0
        sequence = state.get("sequence") or {}
        phase, pv = sequence.get("phase"), state.get("pv_c")
        link = (state.get("controller_link") or {}).get("state")
        bench.say(
            f"t={t:.0f}s PV {pv} SV {state.get('sv')} run {state.get('run_state')} phase {phase} "
            f"hold left {sequence.get('hold_remaining_seconds')}"
        )
        if state.get("fault") or state.get("locked"):
            return f"fault {state.get('fault')} locked {state.get('locked')}"
        if state.get("connected") is not True or link != "connected":
            return f"controller link {link}"
        if phase in ("ramping", "holding"):
            seen_running = True
        if phase in ("stopped", "failed"):
            return f"sequence phase {phase}"
        if seen_running and phase in ("complete", "idle"):
            bench.say(f"COMPLETE PV {pv} t={t:.0f}s")
            bench.result.update(completed_s=round(t), reached=reached)
            return None
        if not isinstance(pv, (int, float)):
            continue
        samples.append((t, pv))
        if pv > args.target + args.margin:
            return f"PV {pv} C above target {args.target:g} + {args.margin:g} C"
        older = [s for s in samples if t - s[0] >= SLOPE_WINDOW_S]
        if older:
            t1, pv1 = older[-1]
            slope = (pv - pv1) / (t - t1) * 60
            if slope > slope_limit:
                return f"rise {slope:.1f} C/min over {t - t1:.0f} s, limit {slope_limit:g}"
        if not reached and pv >= args.target - 1:
            reached = True
            bench.say(f"TARGET PV {pv} t={t:.0f}s")
        if holding_at is None and phase == "holding":
            holding_at = t
            bench.say(f"HOLDING PV {pv} t={t:.0f}s")
        if holding_at is None and t > reach_s:
            return f"no hold after {reach_s:.0f} s"
        if holding_at is not None and t - holding_at > args.hold * 60 + 900:
            return "no completion 15 min after the hold time"


def cool(bench, minutes):
    """Read PV every 10 s without a lease."""
    end = b.clock() + minutes * 60
    last = None
    while b.clock() < end:
        b.sleep(COOL_POLL_S)
        rc, data = bench.lab("furnace", "state", session=False, timeout=30)
        state = data.get("state") or {}
        last = state.get("pv_c")
        bench.say(
            f"cooling PV {last} run {state.get('run_state')} "
            f"phase {(state.get('sequence') or {}).get('phase')}"
        )
    bench.result["cooling_pv"] = last


if __name__ == "__main__":
    raise SystemExit(b.main(NAME, build_parser, body))
