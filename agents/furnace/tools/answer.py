"""How every tool answers: what it did, the verdict, the evidence. The same form as the exfoliation station's
tools, so the hub and the project database read both alike.

    confirmed    a reading shows the aim was reached (name the reading in ``evidence``)
    failed       a reading shows it was not
    unconfirmed  the command was carried out, but nothing read back says whether the aim was reached
    refused      a limit, a lease, a lock or a check did not allow it; nothing was sent to the instrument
    error        something broke on the way (no answer, a lost reply): the state may be unknown

A command without a readback answers ``unconfirmed``, never ``confirmed``. ``check`` says how to find out.
"""

from __future__ import annotations

VERDICTS = ("confirmed", "failed", "unconfirmed", "refused", "error")


def answer(verdict: str, did: str, evidence=None, check: str | None = None, **data) -> dict:
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    out = {"verdict": verdict, "did": did}
    if evidence:
        out["evidence"] = evidence if isinstance(evidence, list) else [evidence]
    if check:
        out["check"] = check
    out.update(data)
    return out
