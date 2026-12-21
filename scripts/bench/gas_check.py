#!/usr/bin/python3
"""Gas box check that opens no gas: connect, no-change closes, full scale and flow reads.

Author: Mark.

Usage: sudo -n /opt/mg400/scripts/bench/gas_check.py [--session NAME] [--dry-run]

Steps: refuse if a gas target is above 0, a valve is open or another client holds the
furnace; take the furnace; `connect_flow` (probes the relay board and reads RFS full
scale); `set_gas_valve open=false` on Gas 1 to 3, which changes nothing and checks the
relay echo; `inspect_gas_flow` on Gas 1 to 3; read the link counts; release.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib as b  # noqa: E402

NAME = "gas_check"


def build_parser():
    parser = b.parser(NAME, __doc__.splitlines()[0])
    b.add_session(parser, NAME)
    return parser


def body(bench):
    rc, data = bench.lab("furnace", "state")
    state = data.get("state")
    if rc != 0 or not isinstance(state, dict):
        raise b.Refused(f"furnace state read failed: {data.get('error')}")
    bench.say("before: " + b.furnace_summary(state))
    problems = b.gas_problems(state)
    holder = (state.get("lease") or {}).get("holder")
    if holder and not data.get("mine"):
        problems.append(f"lease held by {holder}")
    if state.get("fault") is not None:
        problems.append(f"fault {state.get('fault')}")
    if problems:
        raise b.Refused("gas check refused: " + "; ".join(problems))
    plan = [
        "take",
        "call connect_flow",
        *(f"call set_gas_valve channel_index={i} open=false" for i in range(3)),
        *(f"call inspect_gas_flow channel_index={i}" for i in range(3)),
        "state",
        "release",
    ]
    if bench.dry_run:
        for step in plan:
            bench.lab("furnace", *step.split(), changes=True)
        return bench.finish("dry-run", "checks passed; nothing sent", plan=plan)
    rc, data = bench.lab("furnace", "take", changes=True)
    if rc != 0 or not data.get("ok"):
        raise b.Refused(f"take refused: {data.get('error')}")
    channels, failures = {}, []
    try:
        rc, data = bench.lab("furnace", "call", "connect_flow", changes=True)
        if rc != 0 or not data.get("ok"):
            failures.append(f"connect_flow: {data.get('error')}")
        for index in range(3):
            clock0 = b.clock()
            rc, data = bench.lab(
                "furnace",
                "call",
                "set_gas_valve",
                f"channel_index={index}",
                "open=false",
                changes=True,
            )
            _, valve = b.gas_channel(data.get("state"), index)
            echo = rc == 0 and data.get("ok") is True and valve.get("verified") is True
            channels[index + 1] = dict(
                close_ok=rc == 0 and data.get("ok") is True,
                echo=valve.get("verified"),
                open=valve.get("open"),
                close_s=round(b.clock() - clock0, 2),
            )
            if not echo:
                failures.append(
                    f"Gas {index + 1} close: echo {valve.get('verified')} {data.get('error') or ''}"
                )
        for index in range(3):
            rc, data = bench.lab("furnace", "call", "inspect_gas_flow", f"channel_index={index}")
            channel, _ = b.gas_channel(data.get("state"), index)
            channels[index + 1].update(
                read_ok=rc == 0 and data.get("ok") is True,
                flow_percent=channel.get("actual_percent"),
                flow_sccm=channel.get("actual_sccm"),
                status=channel.get("controller_status"),
                readback=channel.get("readback"),
                full_scale_sccm=channel.get("full_scale_sccm"),
                full_scale_source=channel.get("full_scale_source"),
                error=channel.get("error") or (data.get("error") if rc else None),
            )
        rc, data = bench.lab("furnace", "state")
        state = data.get("state") or {}
        bench.write_json("state_after.json", data)
        for line in b.gas_summary(state):
            bench.say(line)
    finally:
        b.release(bench, "furnace")
    flow = state.get("flow") or {}
    extra = dict(
        channels=channels,
        gas_box=(flow.get("gas_box") or {}).get("state"),
        link_counts=flow.get("link_counts"),
        connected=flow.get("connected"),
    )
    if failures:
        return bench.finish("failed", "; ".join(failures), **extra)
    return bench.finish("ok", "every close echoed; no gas opened", **extra)


if __name__ == "__main__":
    raise SystemExit(b.main(NAME, build_parser, body))
