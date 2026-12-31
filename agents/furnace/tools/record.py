"""Write the record of one firing into runs/: one JSON file with the columns of the lab's ``experiment`` table,
so a lab database can take it as it is. Record first, then report.

    python3 -m tools.record --material hBN --sequence plan.json --verdict confirmed \\
        --peak-c 201.4 --reached-hold --ended-as complete --started 1797977467 --ended 1797981100 \\
        --evidence "Console furnace sequence started_at 1797977467" --evidence "bench run .../heat_run/20261222-1702" \\
        --sample chip-0042 --console-chip C-17 [--task TASK_ID] [--note "..."]

``--sequence`` is the file given to ``labctl furnace sequence`` (steps, end_gas, end_gas_until_c). ``evidence``
holds pointers only (a Console run id, a bench result folder, a recording id): the Console keeps its own data.
A firing that was not seen to reach its hold is not ``confirmed``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from .answer import VERDICTS, answer

RUNS = Path(__file__).resolve().parent.parent / "runs"
ENDED = ("complete", "stopped", "fault", "manual", "unknown")


def record(args: argparse.Namespace, runs: Path = RUNS) -> dict:
    did = "write the experiment record of one firing"
    try:
        plan = json.loads(Path(args.sequence).read_text(encoding="utf-8"))
        steps = plan["steps"]
        assert isinstance(steps, list) and steps
    except (OSError, ValueError, KeyError, AssertionError, TypeError) as exc:
        return answer(
            "refused", did, reason=f"the sequence file {args.sequence} cannot be used: {exc!r}"
        )
    if args.verdict == "confirmed" and not (
        args.reached_hold and args.ended_as == "complete" and args.evidence
    ):
        return answer(
            "refused",
            did,
            reason="a firing is confirmed only when it was read to reach its hold and to "
            "end complete, with evidence; otherwise it is failed or unconfirmed",
        )
    started = args.started or time.time()
    row = {
        "station": "furnace",
        **({"task": args.task} if args.task else {}),
        "material": args.material,
        "params": {
            "steps": steps,
            "end_gas": plan.get("end_gas"),
            "end_gas_until_c": plan.get("end_gas_until_c"),
        },
        "result": {
            "peak_c": args.peak_c,
            "reached_hold": bool(args.reached_hold),
            "ended": args.ended_as,
        },
        "verdict": args.verdict,
        "evidence": list(args.evidence or []),
        "started": started,
        "ended": args.ended,
        "data": {
            "sample": args.sample,
            "console_chip": args.console_chip,
            **({"note": args.note} if args.note else {}),
        },
    }
    runs.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", args.material or "firing").strip("-").lower() or "firing"
    path = runs / f"{time.strftime('%Y%m%d-%H%M%S', time.gmtime(started))}-{slug}.json"
    if path.exists():
        return answer(
            "refused", did, reason=f"{path.name} exists already; a record is not overwritten"
        )
    path.write_text(json.dumps(row, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return answer("confirmed", did, evidence=f"runs/{path.name}", row=row)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python3 -m tools.record", description=__doc__.splitlines()[0]
    )
    ap.add_argument("--material", required=True)
    ap.add_argument("--sequence", required=True, help="the sequence file that was started")
    ap.add_argument("--verdict", required=True, choices=VERDICTS)
    ap.add_argument("--peak-c", type=float, default=None, help="the highest PV read")
    ap.add_argument(
        "--reached-hold", action="store_true", help="sequence.phase was read as holding"
    )
    ap.add_argument(
        "--ended-as", required=True, choices=ENDED, help="the sequence phase at the end"
    )
    ap.add_argument("--started", type=float, default=None, help="Unix time (sequence.started_at)")
    ap.add_argument("--ended", type=float, default=None, help="Unix time")
    ap.add_argument("--evidence", action="append", help="a pointer; repeat for more")
    ap.add_argument("--sample", default=None, help="the lab's chip id")
    ap.add_argument("--console-chip", default=None, help="the Console's chip_id")
    ap.add_argument("--task", default=None)
    ap.add_argument("--note", default=None)
    out = record(ap.parse_args(argv))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["verdict"] == "confirmed" else 1


if __name__ == "__main__":
    sys.exit(main())
