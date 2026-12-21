"""Classify a Chip Transfer incident using the original signed Account."""

import json
import math
import re

_PROMPT = (
    "Review one stopped chip transfer. Select exactly one action from choices. "
    'Return only JSON {"choice":"review","solution":"one short sentence"}. '
    "Summarize the observed problem and the proposed remedy in under 200 characters. "
    "Do not claim success, give motion instructions, or invent measurements. "
    "review leaves the equipment for operator inspection. Choose review for uncertain "
    "identity, a possible grip loss, conflicting observations, or unclear evidence. "
    "recheck takes one stationary image of the crucible with no pickup. "
    "resume runs the original single-use alignment recovery with motion. Choose it "
    "only for a recoverable alignment error when the cup and chip location agree. "
    "The Console executes your selection automatically. You cannot override device checks."
)
_MESSAGES = {
    "review": "The evidence needs operator review. Check the image and chip location.",
    "recheck": "Check the crucible with one stationary image.",
    "resume": "Use the original alignment recovery once with the same chip.",
}
_PHASES = ("tray_pick", "trench_reference", "carry_stage_out", "place", "recover", "drop")
_CODES = (
    "SERVO",
    "CUP_READING",
    "HELD_READING",
    "NO_CHIP",
    "NO_TRENCH_CHIP",
    "PRECHECK_NO_TRENCH_CHIP",
    "CAMERA_MOVED",
    "CAMERA_VIEW",
    "TRENCH_DETECT",
)
_MEASUREMENTS = {
    "stage_x_rot",
    "stage_y_rot",
    "insert_rot",
    "arm_x_mm",
    "arm_y_mm",
    "arm_z_mm",
    "arm_r_deg",
    "pressure_hpa",
    "furnace_c",
}


def _decision(text, choices):
    """A model response cannot supply action parameters, URLs or credentials."""
    if not isinstance(text, str) or len(text) > 1024:
        return None

    def unique_fields(fields):
        if len(fields) != len(dict(fields)):
            raise ValueError("Ambiguous answer.")
        return dict(fields)

    try:
        reply = json.loads(text, object_pairs_hook=unique_fields)
    except (TypeError, ValueError):
        return None
    if not isinstance(reply, dict) or set(reply) != {"choice", "solution"}:
        return None
    choice, solution = reply["choice"], reply["solution"]
    if choice not in choices or not isinstance(solution, str):
        return None
    solution = " ".join(solution.split())
    if (
        not solution
        or len(solution) > 240
        or not solution.isprintable()
        or re.search(r"(?i)(?:gw-|sk-|bearer\s|https?://|[<>]|[\w-]{40,})", solution)
    ):
        return None
    return choice, solution


def begin(service) -> dict:
    """Pin advice to the original signer. Keep session_id on the server."""
    private = {}
    try:
        status = service.agent_api.status()
        session = status["session"] or {}
        simulated = status["simulated"]
        if session.get("provider") == "claude_code":
            if session.get("personal_access"):
                # A recovery worker has no Flask request. Pin the initiating browser
                # without saving its proof in the transfer record or in the prompt.
                private["browser"] = service.agent_api.browser()
            else:
                session = {}
    except Exception:
        # Account availability must not prevent an operator from managing a transfer.
        session = {}
        simulated = False
    return {
        **private,
        "active": bool(session),
        "session_id": session.get("id"),
        "signer": session.get("user_name"),
        "expires_at": session.get("expires_at"),
        "simulated": simulated,
    }


def _operator(message):
    return {"source": "operator", "choice": "review", "message": message}


def _observations(evidence):
    """Only send fixed fields. Exclude images, free text and identifiers."""
    choices = ["review"]
    if evidence.get("recheck_allowed") is True:
        choices.append("recheck")
    held, location = evidence.get("held"), evidence.get("chip_at")
    # A permitted action can still be a poor recommendation when the evidence conflicts.
    if evidence.get("resume_allowed") is True and (
        (held is True and location == "cup") or (held is False and location == "trench")
    ):
        choices.append("resume")
    fields = {"choices": choices}
    for name, allowed in (
        ("code", _CODES),
        ("phase", _PHASES),
        ("chip_at", ("tray", "trench", "cup")),
        ("direction", ("in", "out")),
    ):
        value = evidence.get(name)
        fields[name] = value if value in allowed else "unknown"
    fields["held"] = held if isinstance(held, bool) else None
    if evidence.get("triage"):
        for key, pattern in (("code", r"[A-Z][A-Z_0-9]{0,48}"), ("phase", r"[a-z_]{1,40}")):
            value = evidence.get(key)
            if isinstance(value, str) and re.fullmatch(pattern, value):
                fields[key] = value
        fields["measurements"] = {
            k: round(v, 5)
            for k, v in (evidence.get("snapshot") or {}).items()
            if k in _MEASUREMENTS and type(v) in (int, float) and math.isfinite(v)
        }
        fields["outcome"] = evidence["outcome"]
        fields["prior_corrections"] = [
            k for k in evidence.get("corrections", ()) if k in ("extract_insert", "prepare_stage")
        ]
    return fields


def advise(service, session: dict, origin: str, evidence: dict) -> dict:
    """Run once on a worker. Discard the result if the transfer has changed."""
    facts = _observations(evidence)
    if evidence.get("outcome", "stopped") not in ("stopped", "unknown"):
        return _operator(_MESSAGES["review"])
    if evidence.get("outcome") == "unknown":
        facts["choices"] = ["review"]
    if len(facts["choices"]) == 1 and not evidence.get("triage"):
        return _operator(_MESSAGES["review"])
    if not session.get("session_id"):
        return _operator("No signed Account session at the start. Review the transfer manually.")
    try:
        if session["simulated"] or getattr(service, "demo", False):
            # Equipment previews can have a live Account for connection tests.
            if service.agent_api.active_session_id() != session["session_id"]:
                return _operator(
                    "The original Account session ended. Review the transfer manually."
                )
            choice = facts["choices"][-1]
            return {"source": "simulation", "choice": choice, "message": _MESSAGES[choice]}
        result = service.agent_api.complete(
            session_id=session["session_id"],
            operation="chip_transfer.review",
            origin=str(origin),
            **({"browser": session["browser"]} if "browser" in session else {}),
            messages=[
                {"role": "system", "content": _PROMPT},
                {"role": "user", "content": json.dumps(facts)},
            ],
        )
        decision = _decision(result.get("text"), facts["choices"])
    except Exception:
        # Never surface provider errors or retry under another signer.
        return _operator("Agent advice is unavailable. Review the transfer manually.")
    usage = (result.get("input_tokens"), result.get("output_tokens"))
    metering = dict(
        tokens=sum(usage) if all(type(n) is int and n >= 0 for n in usage) else None,
        cost=result.get("cost_usd"),
    )
    if decision is None:
        return {**_operator("Invalid agent response. Review the transfer manually."), **metering}
    choice, solution = decision
    return {"source": "agent", "choice": choice, "message": solution, **metering}
