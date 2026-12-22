#!/usr/bin/python3
"""Deploy origin/main to the furnace service: fast-forward /opt/mg400, restart mg400-furnace once.

Author: Mark.

Usage: sudo -n /opt/mg400/scripts/bench/furnace_deploy.py --title TEXT --purpose TEXT [--dry-run]

Checks: mg400-furnace runs from /opt/mg400; /opt/mg400 has no changed files; origin/main
fast-forwards HEAD; the range changes no file that needs deploy/install.py; the furnace
is stopped, unlocked, without fault or sequence, its lease is free, all gas targets are 0
and no valve is open. The furnace check runs again after the switch, right before the
restart. If it fails then, the script switches back.

Steps: `git fetch origin`; `git switch --detach <origin/main>`; `labctl restart furnace`
(never --force); verify a new instance, unlocked, no fault, controller link connected and an
advancing `sample_time`; append the entry to Mark's backend log. The script never connects
the gas port: the restart closes it, and it stays closed. Web 8080 and test 8082 are not
restarted.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib as b  # noqa: E402

NAME = "furnace_deploy"
UNIT = "mg400-furnace.service"
VERIFY_S = 90


def build_parser():
    parser = b.parser(NAME, __doc__.splitlines()[0])
    parser.add_argument("--title", type=b.one_line(80), required=True, help="log entry title")
    parser.add_argument("--purpose", type=b.one_line(400), required=True, help="log purpose")
    return parser


def idle(bench):
    state = b.read_furnace_direct(bench)
    problems = b.furnace_problems(state)
    if problems:
        raise b.Refused("furnace not idle: " + "; ".join(problems))
    bench.say("furnace idle: " + b.furnace_summary(state))
    return state


def body(bench):
    args = bench.args
    unit = b.check_unit(bench, UNIT)
    plan = b.plan_update(bench)
    before = idle(bench)
    bench.result["before"] = b.furnace_summary(before)
    if bench.dry_run:
        if plan["new"] != plan["old"]:
            b.switch(bench, plan["new"])
        b.restart(bench, "furnace")
        return bench.finish("dry-run", "checks passed; nothing changed", plan=plan["prs"])
    if plan["new"] != plan["old"]:
        b.switch(bench, plan["new"])
    try:
        before = idle(bench)
    except b.Refused:
        if plan["new"] != plan["old"]:
            b.switch(bench, plan["old"])
        raise
    restarted_at = b.ny_now()
    if not b.restart(bench, "furnace"):
        if plan["new"] != plan["old"]:
            b.switch(bench, plan["old"])
        raise b.Refused(
            f"labctl restart furnace refused; {b.CHECKOUT} switched back to {plan['old'][:7]}"
        )
    seen = {}

    def ready():
        state = b.read_furnace_direct(bench)
        if not isinstance(state, dict) or state.get("instance") in (None, before.get("instance")):
            return None
        link = state.get("controller_link") or {}
        ok = (
            state.get("locked") is False
            and state.get("fault") is None
            and link.get("state") == "connected"
            and state.get("sample_time") is not None
        )
        previous = seen.get(state["instance"])
        seen[state["instance"]] = state.get("sample_time")
        if ok and previous is not None and state["sample_time"] > previous:
            return state
        return None

    after = b.wait_until(ready, VERIFY_S)
    new_unit = b.unit_info(bench, UNIT)
    if not after:
        raise b.Unsafe(
            f"after the restart, no new unlocked furnace instance with a connected link and fresh "
            f"readings in {VERIFY_S} s. Read `labctl furnace state`. Recovery: "
            f"`sudo git -C {b.CHECKOUT} switch --detach {plan['old'][:7]}`, "
            "then `labctl restart furnace`"
        )
    link = after.get("controller_link") or {}
    bench.say("after: " + b.furnace_summary(after))
    flow = before.get("flow") or {}
    bullets = b.deploy_bullets(
        plan,
        "Shared service `mg400-furnace` only. Web (8080) and 8082 were not restarted.",
        args.purpose,
        (
            f"Deployment: furnace {before.get('run_state')} at "
            f"{before.get('pv_c', before.get('pv'))} C, "
            "idle, unlocked, lease free, gas targets 0, no valve open. "
            f"`/opt/mg400` fast-forwarded from `{plan['old'][:7]}` to `{plan['new'][:7]}`. "
            f"`labctl restart furnace` at {restarted_at.strftime('%H:%M:%S')} EST: instance "
            f"`{before.get('instance')}` changed to `{after.get('instance')}` "
            f"(PID {new_unit.get('MainPID')}). "
            f"Unlocked, no error, `controller_link` connected (`{link.get('device')}`), "
            "`sample_time` advancing."
        ),
        [
            "The restart closed the gas port. Not reconnected."
            if flow.get("connected")
            else "The gas port was not connected before the restart. Not connected."
        ],
        f"`sudo git -C /opt/mg400 switch --detach {plan['old'][:7]}`, "
        "then `labctl restart furnace` "
        "with the furnace stopped.",
        bench,
    )
    b.append_mark_log(bench, f"furnace service: {args.title} deployed", bullets)
    return bench.finish(
        "ok",
        f"furnace runs {plan['new'][:7]}",
        instance=[before.get("instance"), after.get("instance")],
        pid=[unit.get("MainPID"), new_unit.get("MainPID")],
    )


if __name__ == "__main__":
    raise SystemExit(b.main(NAME, build_parser, body, kind="deployments"))
