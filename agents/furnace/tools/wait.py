"""Wait for the furnace sequence to reach a phase. Read-only: it only reads ``labctl furnace state``.

    python3 -m tools.wait --until holding --timeout 3000
    python3 -m tools.wait --until complete --timeout 3000 --sim

It returns as soon as one of these is true:

    sequence.phase is the one asked for (``--until holding`` is also met by a later phase: cooling, complete)
    the furnace has a fault or is locked, or the sequence stopped or went to manual
    the controller link is lost, or the state cannot be read ``--misses`` times in a row (default 5)
    the time is up

A furnace command that has returned is not a finished firing: the sequence runs on in the furnace service, also
when no client is connected. One call waits 50 minutes at most (an agent's shell call ends after an hour), so a
long firing is followed by calling this again; each call starts from what the furnace reads then.

The verdict: confirmed = the phase was read; unconfirmed = time up, the sequence still runs (call again);
failed = fault, lock, stopped, or the sequence is not running at all; error = the state could not be read.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from .answer import answer
from .console import ME, SIM_URL, NotSent, furnace_line, labctl

PHASES = ("idle", "ramping", "holding", "cooling", "complete", "stopped", "manual", "fault")
ORDER = {
    "ramping": 1,
    "holding": 2,
    "cooling": 3,
    "complete": 4,
}  # the phases of a sequence that runs through
MAX_S = 3000.0  # 50 minutes
SEE = f"{ME} furnace state"


def read(url: str | None) -> tuple[dict | None, str]:
    """One state read: (the furnace state or None, why it is missing)."""
    try:
        rc, data, err, _ = labctl(["furnace", "state", *(["--url", url] if url else [])], "read")
    except NotSent as exc:
        return None, str(exc)
    state = (data or {}).get("state")
    if rc == 0 and isinstance(state, dict) and isinstance(state.get("sequence"), dict):
        return state, ""
    return None, ((data or {}).get("error") or {}).get(
        "message"
    ) or err.strip() or f"labctl exit {rc}"


def wait(
    until: str,
    timeout: float,
    url: str | None = None,
    poll: float = 5.0,
    misses: int = 5,
    clock=time.monotonic,
    sleep=time.sleep,
    reader=read,
) -> dict:
    did = f"wait for the furnace sequence to reach {until} (at most {timeout:g} s)"
    t0, missed, seen, state, last, first = clock(), 0, [], None, "", None
    while True:
        state_now, why = reader(url)
        waited = round(clock() - t0, 1)
        if state_now is None:
            missed, last = missed + 1, why
            if missed >= misses:
                return answer(
                    "error",
                    did,
                    reason=f"the furnace state could not be read {missed} times in a row: {last}",
                    check=f"{SEE}; the sequence may still be running",
                    waited_s=waited,
                    phases_seen=seen,
                    last_state=state and furnace_line(state),
                )
        else:
            missed, state = 0, state_now
            seq = state["sequence"]
            phase = seq.get("phase")
            first = first or phase
            if not seen or seen[-1] != phase:
                seen.append(phase)
            line = "furnace: " + furnace_line(state)
            facts = {
                "phase": phase,
                "pv_c": state.get("pv_c"),
                "sv_c": state.get("sv"),
                "waited_s": waited,
                "phases_seen": seen,
                "sequence": {
                    k: seq.get(k)
                    for k in ("current_index", "hold_remaining_seconds", "started_at", "warning")
                },
            }
            if state.get("fault") or state.get("locked") or phase == "fault":
                return answer(
                    "failed",
                    did,
                    evidence=line,
                    **facts,
                    reason="the furnace has a fault or is locked: the sequence does not go on. Unlocking "
                    "is a person's step (furnace acknowledge), after the controller shows STOP",
                )
            link = (state.get("controller_link") or {}).get("state")
            if state.get("connected") is not True or link != "connected":
                return answer(
                    "error",
                    did,
                    evidence=line,
                    **facts,
                    check=SEE,
                    reason=f"the controller link is {link}: PV, SV and the phase are the last values read, "
                    "not what the furnace does now",
                )
            if phase == until or (until in ORDER and ORDER.get(phase, 0) > ORDER[until]):
                note = (
                    None
                    if phase == until
                    else f"{until} is already over: the sequence is at {phase}"
                )
                return answer(
                    "confirmed", did, evidence=line, **facts, **({"note": note} if note else {})
                )
            if phase in ("stopped", "manual", "idle") or (
                phase == "complete" and until != "complete"
            ):
                why = {
                    "stopped": "the sequence was stopped",
                    "manual": "the furnace is under manual control",
                    "idle": "no sequence is running",
                    "complete": "the sequence is complete",
                }[phase]
                return answer(
                    "failed",
                    did,
                    evidence=line,
                    **facts,
                    reason=f"{why}: it will not reach {until}"
                    + ("" if first != phase else " (it read so at the first look)"),
                )
        if clock() - t0 >= timeout:
            if state is None:
                return answer(
                    "error",
                    did,
                    reason=f"time up and the furnace state was never read: {last}",
                    check=SEE,
                    waited_s=waited,
                )
            return answer(
                "unconfirmed",
                did,
                evidence="furnace: " + furnace_line(state),
                phase=state["sequence"].get("phase"),
                pv_c=state.get("pv_c"),
                waited_s=waited,
                phases_seen=seen,
                reason=f"time up; the sequence has not reached {until} yet and runs on without this tool",
                check=f"call again: python3 -m tools.wait --until {until}",
            )
        sleep(poll)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m tools.wait", description=__doc__.splitlines()[0])
    ap.add_argument("--until", required=True, choices=PHASES, help="the sequence phase to wait for")
    ap.add_argument(
        "--timeout", type=float, default=MAX_S, help=f"seconds, at most {MAX_S:g} (default)"
    )
    ap.add_argument("--poll", type=float, default=5.0, help="seconds between two reads (default 5)")
    ap.add_argument(
        "--misses", type=int, default=5, help="failed reads in a row before giving up (default 5)"
    )
    ap.add_argument("--sim", action="store_true", help=f"the simulated Console ({SIM_URL})")
    ap.add_argument("--url", default=None, help="a simulated Console at another address")
    args = ap.parse_args(argv)
    if not 0 < args.timeout <= MAX_S:
        ap.error(
            f"--timeout must be above 0 and at most {MAX_S:g} s; for a longer firing call the tool again"
        )
    sim = (
        args.sim or os.environ.get("QUMUS2_FURNACE_SIM") == "1"
    )  # every tool uses the simulated Console
    out = wait(
        args.until,
        args.timeout,
        args.url or (SIM_URL if sim else None),
        max(1.0, args.poll),
        max(1, args.misses),
    )
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["verdict"] in ("confirmed", "unconfirmed") else 1


if __name__ == "__main__":
    sys.exit(main())
