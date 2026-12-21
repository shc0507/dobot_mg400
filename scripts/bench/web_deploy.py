#!/usr/bin/python3
"""Deploy origin/main to the main Console 8080: fast-forward /opt/mg400, restart orch once.

Author: Mark.

Usage: sudo -n /opt/mg400/scripts/bench/web_deploy.py --title TEXT --purpose TEXT [--dry-run]

Checks: mg400-orchestrator runs from /opt/mg400; /opt/mg400 has no changed files;
origin/main fast-forwards HEAD; the range changes no file that needs deploy/install.py;
`labctl all state` shows no run, no held device, a robot that is not busy and not running,
and a stage that is not busy. The device check runs again after the switch, right before
the restart. If it fails then, the script switches back.

Steps: `git fetch origin`; `git switch --detach <origin/main>`; `labctl restart orch`;
verify a new active process, `/lab/` HTTP 200 and the Console commit; check that the test
Console (mg400-twin-test, 8082) and the furnace service kept their processes; append the
entry to Mark's backend log. The robot panel service (`labctl restart web`) is not restarted.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib as b  # noqa: E402

NAME = "web_deploy"
UNIT = "mg400-orchestrator.service"
KEPT = ("mg400-twin-test.service", "mg400-furnace.service")
VERIFY_S = 300
RUNNING_MODE = 7


def build_parser():
    parser = b.parser(NAME, __doc__.splitlines()[0])
    parser.add_argument("--title", type=b.one_line(80), required=True, help="log entry title")
    parser.add_argument("--purpose", type=b.one_line(400), required=True, help="log purpose")
    b.add_session(parser, NAME)
    return parser


def idle(bench):
    rc, data = bench.lab("all", "state", timeout=60)
    if rc != 0 or not data.get("ok"):
        raise b.Refused(f"labctl all state failed: {data.get('error')}")
    devices = data.get("devices") or {}
    robot, stage = devices.get("robot") or {}, devices.get("stage") or {}
    problems = []
    if data.get("run"):
        problems.append(f"run {data['run']}")
    for item in data.get("control") or []:
        problems.append(f"{item.get('device')} held by {item.get('holder')}")
    if robot.get("busy") is True or robot.get("robot_mode") == RUNNING_MODE:
        problems.append(f"robot busy {robot.get('busy')} mode {robot.get('robot_mode')}")
    if stage.get("busy") is True:
        problems.append("stage busy")
    if problems:
        raise b.Refused("not idle: " + "; ".join(problems))
    text = (
        f"robot {'connected' if robot.get('connected') else 'disconnected'}, enabled "
        f"{robot.get('enabled')}, not busy; stage not busy; no leases, no run"
    )
    bench.say("idle: " + text)
    return text


def body(bench):
    args = bench.args
    unit = b.check_unit(bench, UNIT)
    kept = {name: b.unit_info(bench, name).get("MainPID") for name in KEPT}
    plan = b.plan_update(bench)
    text = idle(bench)
    if bench.dry_run:
        if plan["new"] != plan["old"]:
            b.switch(bench, plan["new"])
        b.restart(bench, "orch")
        return bench.finish("dry-run", "checks passed; nothing changed", plan=plan["prs"])
    if plan["new"] != plan["old"]:
        b.switch(bench, plan["new"])
    try:
        text = idle(bench)
    except b.Refused:
        if plan["new"] != plan["old"]:
            b.switch(bench, plan["old"])
        raise
    restarted_at = b.ny_now()
    if not b.restart(bench, "orch"):
        if plan["new"] != plan["old"]:
            b.switch(bench, plan["old"])
        raise b.Refused(
            f"labctl restart orch failed; {b.CHECKOUT} switched back to {plan['old'][:7]}"
        )
    commit = plan["new"][:7]
    found = {}

    def ready():
        info = b.unit_info(bench, UNIT)
        if info.get("ActiveState") != "active" or info.get("MainPID") in ("0", unit.get("MainPID")):
            return None
        if b.http_status(b.CONSOLE_URL) != 200:
            return None
        try:
            found["commit"] = (
                b.http_json(b.CONSOLE_URL + "api/console/state", timeout=5).get("console") or {}
            ).get("commit")
        except (OSError, ValueError):
            return None
        return info

    info = b.wait_until(ready, VERIFY_S, interval=3)
    changed = {
        name: pid for name, pid in kept.items() if b.unit_info(bench, name).get("MainPID") != pid
    }
    if not info or found.get("commit") != commit or changed:
        raise b.Unsafe(
            f"Console not verified: process {bool(info)}, commit {found.get('commit')} "
            f"(want {commit}), "
            f"changed processes {changed or 'none'}. Recovery: `sudo git -C {b.CHECKOUT} switch "
            f"--detach {plan['old'][:7]}`, then `labctl restart orch`"
        )
    bullets = b.deploy_bullets(
        plan,
        "Main Console 8080 only: `mg400-orchestrator` restarted. `mg400-furnace` "
        f"(PID {kept['mg400-furnace.service']}) and test 8082 `mg400-twin-test` "
        f"(PID {kept['mg400-twin-test.service']}) were not restarted.",
        args.purpose,
        (
            f"Deployment: idle before deploy (`labctl all state`): {text}. "
            f"`/opt/mg400` fast-forwarded from `{plan['old'][:7]}` to `{commit}`. "
            f"`labctl restart orch` at {restarted_at.strftime('%H:%M:%S')} EST: PID "
            f"{unit.get('MainPID')} changed to {info.get('MainPID')}. `/lab/` returns 200 and the "
            f"Console reports commit `{commit}`."
        ),
        [],
        f"`sudo git -C /opt/mg400 switch --detach {plan['old'][:7]}`, then `labctl restart orch` "
        "with the equipment idle.",
        bench,
    )
    b.append_mark_log(bench, f"main Console 8080: {args.title} deployed", bullets)
    return bench.finish(
        "ok", f"Console runs {commit}", pid=[unit.get("MainPID"), info.get("MainPID")]
    )


if __name__ == "__main__":
    raise SystemExit(b.main(NAME, build_parser, body, kind="deployments"))
