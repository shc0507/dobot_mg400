"""One bench script of the Console -> one answer in the tools' common form (tools/answer.py).

    python3 -m tools.bench arm_status
    python3 -m tools.bench chip_transfer to-crucible --dry-run
    python3 -m tools.bench chip_transfer to-crucible
    python3 -m tools.bench chip_transfer to-tray
    python3 -m tools.bench chip_transfer finish
    python3 -m tools.bench --sim chip_transfer to-crucible        the script's own simulator: nothing real moves

The bench scripts are the Console's whole operations with fixed steps (docs/bench.en.md): the chip between
the tray and the crucible's trench (``chip_transfer``, ``pick_check``), one watched heating step (``heat_run``), gas
steps (``gas_run``, ``gas_check``), and two reports that change nothing (``status``, ``arm_status``). The installed
copy is run, ``sudo -n /opt/mg400/scripts/bench/<name>.py``: it is the only one that runs on real instruments.

The tool adds no limits of its own. It starts the script once, lets it end by itself, and reads its last line:

    confirmed    the script ended ``done`` / ``ok`` / ``status`` (exit 0): it read its own result back
    unconfirmed  it ended ``done``, but its own measurement of the chip it put down is not valid: look at the picture
    refused      a check stopped it before anything changed (exit 1), or the command line was wrong (exit 2)
    failed       it stopped during the work and read back a safe state (exit 3): find the cause before a new run
    error        it stopped and the safe state is NOT verified (exit 4), or it gave no answer: read the devices
                 and look at the cameras before anything else

``chip_transfer`` gets ``--config`` with this station's copy of the Console's settings
(config/chip_transfer.held2.8.toml: the installed settings with ``held_width = [2.8, 4.3]``; the chips in use read
just under 2.9 mm wide on the cup, at the installed lower limit, and a transfer stopped with ``HELD_READING``),
unless the call names another. The copy's own line says which installed version it was made from: when the
Console's settings change, make it anew. A value that starts with a minus sign is handed on joined to its
option (``--chip -17,-246`` becomes ``--chip=-17,-246``), as the scripts need it.

The scripts that take control of a device get ``--session`` with the session of the other tools. The
Console ends a session that sends nothing for 600 s, and the end of the arm's session disables the arm; with
one session, every call of a tool (also a read, also tools.wait) keeps what the scripts hold.

With ``--sim`` (or with QUMUS2_FURNACE_SIM=1 in the environment) the script gets ``--sim``.
Only the arm scripts have a simulator; the others are refused then, except with ``--dry-run`` and the two
reports, which read the REAL bench and send nothing.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from .answer import answer
from .console import SESSION, STATION

SCRIPTS = "/opt/mg400/scripts/bench"
NAMES = ("status", "arm_status", "chip_transfer", "pick_check", "heat_run", "gas_run", "gas_check")
SIMULATED = ("chip_transfer", "pick_check")  # the scripts that have their own simulator
READS = ("status", "arm_status")  # they change nothing
HOLDERS = (
    "chip_transfer",
    "pick_check",
    "heat_run",
    "gas_run",
    "gas_check",
)  # they take control of a device
SETTINGS = (
    STATION / "config" / "chip_transfer.held2.8.toml"
)  # this station's copy, for chip_transfer


def joined(args: list[str]) -> list[str]:
    """An option followed by a value that starts with a minus sign and a digit: the two as one, with an equals
    sign. Left apart, the script takes the value for another option and prints its usage."""
    out: list[str] = []
    for a in args:
        if (
            out
            and out[-1].startswith("--")
            and "=" not in out[-1]
            and len(a) > 1
            and a[0] == "-"
            and a[1].isdigit()
        ):
            out[-1] = f"{out[-1]}={a}"
        else:
            out.append(a)
    return out


def sim_mode() -> bool:
    """QUMUS2_FURNACE_SIM=1: every tool goes to a simulator without being told."""
    return os.environ.get("QUMUS2_FURNACE_SIM") == "1"


def build(name: str, args: list[str], sim: bool) -> list[str]:
    """The command line. Raises ValueError with the reason when it is not to be run."""
    if name not in NAMES:
        raise ValueError(f"no bench script {name!r}: {', '.join(NAMES)}")
    args = joined(args)
    if name == "chip_transfer" and not any(
        a == "--config" or a.startswith("--config=") for a in args
    ):
        args = [*args, "--config", str(SETTINGS)]
    if sim and "--sim" not in args and name in SIMULATED and args[:1] != ["status"]:
        args = [*args, "--sim"]
    reads_only = name in READS or args[:1] == ["status"] or "--dry-run" in args
    if sim and "--sim" not in args and not reads_only:
        raise ValueError(
            f"{name} has no simulator and would act on the real bench; this call is for a simulation. "
            "A firing is simulated with tools.console --sim; --dry-run reads the real bench and sends nothing"
        )
    if name in HOLDERS and "--session" not in args:
        args = [*args, "--session", SESSION]
    prefix = shlex.split(os.environ.get("QUMUS_FURNACE_BENCH") or f"sudo -n {SCRIPTS}/{{name}}.py")
    return [p.replace("{name}", name) for p in prefix] + args


def placed(data: dict | None) -> dict | None:
    """What the script measured of the chip it put into the trench, when this run placed one. The last line of
    ``to-crucible`` carries it; ``resume`` leaves it in result.json of its result folder."""
    if not isinstance(data, dict) or data.get("cmd") not in ("to-crucible", "resume"):
        return None
    put = (data.get("result") or {}).get("placed")
    if not put and data.get("result_dir"):
        try:
            saved = json.loads(
                (Path(data["result_dir"]) / "result.json").read_text(encoding="utf-8")
            )
            put = (saved.get("result") or {}).get("placed")
        except (OSError, ValueError):
            put = None
    return put if isinstance(put, dict) else None


def judge(rc: int, data: dict | None, err: str, did: str, sim: bool) -> dict:
    extra = {
        "exit": rc,
        "to": "the script's simulator" if sim else "the installed Console (real instruments)",
    }
    if data is None and rc == 2:  # the script printed its usage: the command line was wrong
        return answer(
            "refused",
            did,
            reason="the script did not take this command line (nothing was run): "
            + (err.strip().splitlines() or ["no message"])[-1][-300:],
            **extra,
            check="a value that starts with a minus sign is given with an equals sign, as in --chip=-17,-246",
        )
    if data is None:
        return answer(
            "error",
            did,
            reason=f"the script gave no answer (exit {rc}): {err.strip()[-300:] or 'nothing printed'}",
            check="python3 -m tools.bench arm_status",
            **extra,
        )
    outcome, stop = data.get("outcome"), data.get("stop") or {}
    facts = {
        k: data[k]
        for k in ("outcome", "cmd", "chip_at", "result_dir", "message", "ready", "timing_s", "hold")
        if k in data
    }
    if stop:
        facts["stop"] = stop
    why = stop.get("message") or data.get("message")
    if (
        "would_send" in data
    ):  # e.g. ``finish`` with --sim or --dry-run: the script only lists the commands
        return answer(
            "unconfirmed",
            did,
            dry_run=True,
            output={**facts, "would_send": data["would_send"]},
            **extra,
            reason="the script did nothing: it only listed what it would send",
        )
    if data.get("dry_run") or (data.get("simulated") and not sim):
        return answer(
            "refused" if rc else "unconfirmed",
            did,
            dry_run=True,
            output=facts,
            **extra,
            reason=("the dry run stopped: " + str(why))
            if rc
            else "dry run: its checks passed; nothing was sent to a device",
        )
    put = placed(data)
    if rc == 0 and outcome == "done" and put and put.get("after_lift_status") not in (None, "ok"):
        return answer(
            "unconfirmed",
            did,
            output={**facts, "placed": put},
            **extra,
            reason="the script ended done, but its own measurement of the chip after the place is not valid: "
            + str(put.get("after_lift_status")),
            check="look at the trench camera picture of the place (t_pl_after_overlay.jpg in result_dir) "
            "before the crucible moves",
        )
    if rc == 0 and outcome in ("done", "ok", "status"):
        return answer(
            "confirmed",
            did,
            evidence=[
                f"the script ended {outcome}"
                + (f"; chip at {data['chip_at']}" if data.get("chip_at") else "")
            ],
            output=data if outcome == "status" else facts,
            **extra,
        )
    if rc in (1, 2):
        return answer(
            "refused", did, reason=why or f"the script refused (exit {rc})", output=facts, **extra
        )
    if rc == 3:
        return answer(
            "failed",
            did,
            reason=why or "the script stopped during the work",
            output=facts,
            **extra,
            check="the script read back a safe state; find the cause before a new run (python3 -m tools.bench arm_status)",
        )
    return answer(
        "error",
        did,
        reason=why or f"the script ended with exit {rc}",
        output=facts,
        **extra,
        check="the safe state is not verified: read the devices (python3 -m tools.bench arm_status, "
        "python3 -m tools.console all state) and look at the cameras before anything else",
    )


def run(name: str, args: list[str], sim: bool = False) -> dict:
    did = f"bench script {name} " + " ".join(args)
    sim = sim or sim_mode()
    try:
        cmd = build(name, list(args), sim)
    except ValueError as exc:
        return answer("refused", did, reason=f"{exc}. Nothing was run.")
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True
        )  # no time limit: a cut-off script stops mid-move
    except OSError as exc:
        return answer("error", did, reason=f"the script could not be started: {exc}")
    data = None
    for line in reversed(proc.stdout.splitlines()):
        if line.strip().startswith("{"):
            try:
                data = json.loads(line)
                break
            except ValueError:
                continue
    out = judge(proc.returncode, data, proc.stderr, did, "--sim" in cmd)
    out["command"] = " ".join(shlex.quote(c) for c in cmd)
    steps = [line for line in proc.stdout.splitlines() if line.startswith(("> ", "-- ", "STOPPED"))]
    if steps:
        out["steps"] = steps[-40:]
    return out


def main(argv: list[str]) -> int:
    args, sim = list(argv), False
    while args and args[0] == "--sim":
        args.pop(0)
        sim = True
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    out = run(args[0], args[1:], sim)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get("dry_run") or out["verdict"] in ("confirmed", "unconfirmed") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
