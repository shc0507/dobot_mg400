"""Command lines of scripts/bench/chip_transfer.py, pick_check.py and arm_status.py.

Output: each device call as a line ``> labctl ...``, progress lines, and 1 JSON object as the
last line. Exit codes: 0 done, 1 refused (nothing changed), 2 usage, 3 stopped with the safe
state read back, 4 stopped and the safe state not verified (a person must look).

--dry-run reads the live state only (robot, stage, furnace), then runs the whole sequence on
the simulator from that state and prints the moves it would send. --sim needs no device.
"""

import argparse
import datetime
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config, preflight, sim
from .bench import LabctlBench
from .stop import EXIT_OK, EXIT_REFUSED, EXIT_UNSAFE, Stop
from .transfer import Options, StateStore, Transfer, execute

NEW_YORK = ZoneInfo("America/New_York")


def stamp():
    return datetime.datetime.now(NEW_YORK).strftime("%Y%m%dT%H%M%S%z")


def result_dir(cfg, name, sub=""):
    root = Path(cfg.paths.get("runs") or config.ROOT / "work" / "bench-runs")
    path = root / name / (stamp() + sub)
    path.mkdir(parents=True, exist_ok=True)
    _chown(path)
    return path


def _chown(path):
    """Files written under sudo belong to the user who ran sudo."""
    uid, gid = os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")
    if os.geteuid() != 0 or not uid:
        return
    for item in [path, *Path(path).rglob("*")]:
        try:
            os.chown(item, int(uid), int(gid or uid))
        except OSError:
            pass


def common(parser, name):
    parser.add_argument("--session", default=f"bench-{name}", help="labctl session (lease holder)")
    parser.add_argument(
        "--config", default=None, help="TOML file (default config/chip_transfer.toml)"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="read the live state, simulate the sequence, send nothing",
    )
    mode.add_argument("--sim", action="store_true", help="simulated bench only, no device request")


def emit(summary):
    print(json.dumps(summary, default=str), flush=True)


def live_seed(cfg, session):
    """Read-only live state for a dry run: pose, enable state, stage, furnace."""
    bench = LabctlBench(session, echo=lambda text: None)
    robot = bench.state()
    stage, _ = bench.stage_state()
    return robot, stage, bench.furnace()


def sim_bench(cfg, args, echo, seed=None):
    bench = sim.SimBench(cfg, echo=echo)
    if seed:
        robot, stage, furnace = seed
        bench.controller.pose = tuple(robot["actual"])
        bench.stage.update(stage)
        bench.furnace_state = dict(furnace)
        if robot.get("enabled"):
            bench.controller.update(mode=5)
    return bench


def build(cfg, args, name, out):
    """(bench, tray, trench, calls file) for a real, dry or simulated run."""
    if args.sim or args.dry_run:
        seed = live_seed(cfg, args.session) if args.dry_run else None
        bench = sim_bench(cfg, args, print, seed)
        tray = sim.SimTray(bench)
        chip = sim.trench_chip(cfg) if getattr(args, "cmd", None) == "to-tray" else None
        return bench, tray, sim.SimTrench(bench, cfg, chip=chip), None
    from vision import wrist_camera

    from .perception import TrayVision, load_trench_camera

    calls = open(out / "calls.jsonl", "a")
    bench = LabctlBench(args.session, echo=print, calls=calls)
    tray = TrayVision(bench, cfg, wrist_camera.load())
    trench = load_trench_camera(cfg, bench) if name == "chip_transfer" else None
    return bench, tray, trench, calls


def finish_summary(bench, summary):
    if getattr(bench, "simulated", False):
        summary["simulated"] = bench.summary()
        summary["joint_guard_problems"] = [
            {"move": i, "problem": p} for i, p in sim.joint_guard_problems(bench)
        ]
    return summary


# ---------------------------------------------------------------- chip_transfer.py
def chip_transfer_main(argv=None):
    parser = argparse.ArgumentParser(
        prog="chip_transfer.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("cmd", choices=["to-crucible", "to-tray", "resume", "finish", "status"])
    parser.add_argument("--chip", default=None, help="to-crucible: X,Y of the tray chip to carry")
    parser.add_argument(
        "--trench-chip",
        choices=["ours", "foreign"],
        default=None,
        help="to-tray: the owner says whose chip lies in the trench",
    )
    parser.add_argument(
        "--foreign-owner", default="unknown", help="name recorded with a chip that is not ours"
    )
    parser.add_argument(
        "--finish", action="store_true", help="the work is over: disable and release at the end"
    )
    parser.add_argument(
        "--y-bias", type=float, default=None, help="place target, mm +Y of the trench centre"
    )
    parser.add_argument("--release-z", type=float, default=None, help="trench release flange Z")
    parser.add_argument(
        "--always-register", action="store_true", help="wrist registration at every stage-out"
    )
    parser.add_argument(
        "--no-auto-camcal",
        action="store_true",
        help="stop on a camera4 turn instead of correcting it",
    )
    parser.add_argument(
        "--no-thin-drag", action="store_true", help="no drag of a thin chip near a trench wall"
    )
    parser.add_argument(
        "--no-foreign-removal",
        action="store_true",
        help="to-crucible: stop when another chip lies in the trench",
    )
    parser.add_argument(
        "--back-to-tray",
        action="store_true",
        help="resume: a held chip at the trench hover goes back to the tray",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="to-tray: run although the state says the chip is on the tray",
    )
    common(parser, "chip_transfer")
    args = parser.parse_args(argv)
    try:
        cfg = config.load(args.config)
    except (OSError, config.ConfigError) as error:
        emit({"ok": False, "outcome": "refused", "stop": {"code": "CONFIG", "message": str(error)}})
        return EXIT_REFUSED
    store = StateStore(
        cfg.paths.get("state")
        or config.ROOT / "work" / "bench-runs" / "chip_transfer" / "state.json"
    )
    if args.sim or args.dry_run:
        from .transfer import MemoryStore

        store = MemoryStore(
            store.load()
            if args.dry_run
            else {"chip_at": "tray" if args.cmd != "to-tray" else "trench"}
        )
    if args.cmd == "status":
        bench = sim.SimBench(cfg) if args.sim else LabctlBench(args.session, echo=lambda t: None)
        report = preflight.status(bench, cfg, store.load())
        emit({"ok": report["robot"] is not None, "outcome": "status", **report})
        return EXIT_OK if report["robot"] is not None else EXIT_UNSAFE
    out = result_dir(
        cfg, "chip_transfer", "_" + args.cmd + ("_dry" if args.dry_run or args.sim else "")
    )
    if args.cmd == "finish":
        return _finish(cfg, args, store, out)
    try:
        options = Options(
            cfg,
            chip=tuple(float(v) for v in args.chip.split(",")) if args.chip else None,
            trench_chip=args.trench_chip,
            foreign_owner=args.foreign_owner,
            finish=args.finish,
            always_register=args.always_register,
            auto_camcal=not args.no_auto_camcal,
            thin_drag=not args.no_thin_drag,
            foreign_removal=not args.no_foreign_removal,
            back_to_tray=args.back_to_tray,
            force=args.force,
            **({"y_bias": args.y_bias} if args.y_bias is not None else {}),
            **({"release_z": args.release_z} if args.release_z is not None else {}),
        )
        bench, tray, trench, calls = build(cfg, args, "chip_transfer", out)
    except Stop as stop:
        emit(
            {
                "ok": False,
                "outcome": "refused",
                "result_dir": str(out),
                "stop": {"code": stop.code, "message": stop.message},
            }
        )
        return EXIT_REFUSED
    run = Transfer(cfg, bench, tray, trench, store, out, options)
    code, summary = execute(run, args.cmd)
    if calls:
        calls.close()
    _chown(out)
    emit(finish_summary(bench, summary))
    return code


def _finish(cfg, args, store, out):
    """The work is over: disable and release the robot once."""
    if args.sim or args.dry_run:
        emit(
            {
                "ok": True,
                "outcome": "done",
                "cmd": "finish",
                "would_send": ["robot disable", "robot release"],
            }
        )
        return EXIT_OK
    bench = LabctlBench(args.session, echo=print)
    state = store.load()
    if "cup" in (state.get("chip_at"), state.get("foreign_at")):
        emit(
            {
                "ok": False,
                "outcome": "refused",
                "stop": {"code": "HELD", "message": "a chip is on the cup"},
            }
        )
        return EXIT_REFUSED
    replies = {"disable": bench.robot("disable"), "release": bench.release("robot")}
    state.pop("kept_enabled", None)
    store.save(state)
    ok = all(r.get("ok") for r in replies.values())
    emit(
        {
            "ok": ok,
            "outcome": "done" if ok else "stopped",
            "cmd": "finish",
            "result_dir": str(out),
            "replies": replies,
        }
    )
    return EXIT_OK if ok else EXIT_UNSAFE


# ---------------------------------------------------------------- pick_check.py
def pick_check_main(argv=None):
    from . import pick_check
    from .transfer import MemoryStore

    parser = argparse.ArgumentParser(
        prog="pick_check.py",
        description=pick_check.__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--count", type=int, default=None, help="number of picks (default [pick_check] count)"
    )
    parser.add_argument(
        "--finish", action="store_true", help="disable and release the robot at the end"
    )
    common(parser, "pick_check")
    args = parser.parse_args(argv)
    try:
        cfg = config.load(args.config)
    except (OSError, config.ConfigError) as error:
        emit({"ok": False, "outcome": "refused", "stop": {"code": "CONFIG", "message": str(error)}})
        return EXIT_REFUSED
    count = args.count or int(cfg.pick_check.get("count", 10))
    if not 1 <= count <= 50:
        parser.error("--count outside 1..50")
    out = result_dir(cfg, "pick_check", "_dry" if args.dry_run or args.sim else "")
    shared = StateStore(cfg.paths.get("state") or out / "state.json")
    # The check reads the chip record (foreign chips, a held chip) and never changes it.
    store = MemoryStore(shared.load() if not args.sim else None)
    try:
        bench, tray, _, calls = build(cfg, args, "pick_check", out)
        if args.sim or args.dry_run:
            tray = sim.SimTray(
                bench,
                [
                    {"xy": [-20.0, -260.0], "size": [3.4, 12.0], "yaw_deg": 10.0},
                    {"xy": [10.0, -300.0], "size": [3.3, 13.0], "yaw_deg": -15.0},
                ],
            )
    except Stop as stop:
        emit(
            {
                "ok": False,
                "outcome": "refused",
                "stop": {"code": stop.code, "message": stop.message},
            }
        )
        return EXIT_REFUSED
    run = pick_check.PickCheck(cfg, bench, tray, None, store, out, Options(cfg, finish=args.finish))
    code, summary = execute(run, "pick-check", pick_check.body(count, out / "STOP"))
    if calls:
        calls.close()
    _chown(out)
    emit(finish_summary(bench, summary))
    return code


# ---------------------------------------------------------------- arm_status.py
def arm_status_main(argv=None):
    parser = argparse.ArgumentParser(prog="arm_status.py", description=preflight.__doc__)
    parser.add_argument("--session", default="bench-arm-status")
    parser.add_argument("--config", default=None)
    parser.add_argument("--sim", action="store_true", help="simulated bench, no device request")
    args = parser.parse_args(argv)
    try:
        cfg = config.load(args.config)
    except (OSError, config.ConfigError) as error:
        emit({"ok": False, "outcome": "refused", "stop": {"code": "CONFIG", "message": str(error)}})
        return EXIT_REFUSED
    store = StateStore(
        cfg.paths.get("state")
        or config.ROOT / "work" / "bench-runs" / "chip_transfer" / "state.json"
    )
    bench = sim.SimBench(cfg) if args.sim else LabctlBench(args.session, echo=lambda t: None)
    try:
        chip = store.load()
    except (OSError, ValueError):
        chip = {}
    report = preflight.status(bench, cfg, chip)
    emit({"ok": report["robot"] is not None, "outcome": "status", **report})
    return EXIT_OK if report["robot"] is not None else EXIT_UNSAFE


def entry(main):
    """Run main with the repository src on the path; exit with its code."""
    sys.exit(main())
