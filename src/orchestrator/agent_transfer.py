"""labctl transfer: the Console's Sample Transfer moves to its saved positions."""

from labkit.errors import ServiceError

from .agent import POLL_S, Unreachable, code_for, failure, stall_notice

ROUTE = "ws/sample-transfer/"
MOVES = {
    "insert": ("move", "fully_in"),
    "extract": ("move", "fully_out"),
    "microscope": ("stage/move", "microscope"),
}
# The Console ends a move without a result after 600 s.
MOVE_S = 630.0


def transfer(agent, action):
    """Move the stage once and wait for the measured result. Release it if this call took it."""
    route, target = MOVES[action]
    info = {"action": action}
    taken = False
    try:
        if not any(item.get("device") == "stage" for item in agent.beat()):
            control = agent.take("stage")
            if not control.get("ok"):
                return {**control, **info}
            taken = True
        before = agent._read("stage", fresh=True).get("state") or {}
        result = _move(agent, route, target, before, info)
    except KeyboardInterrupt:
        result = failure(
            "interrupted", "Interrupted; the device stop was sent.", device="stage", **info
        )
        result["stop"] = agent.stop("stage")
    except Unreachable as error:
        # Only a read before the move can end here. The move reports its own lost replies.
        result = failure("unreachable", str(error), device="stage", **info)
    except ServiceError as error:
        code = code_for(error.status, error.message)
        result = failure(
            code, error.message, outcome="refused", status=error.status, device="stage", **info
        )
    if taken and result.get("outcome") not in {"unknown", "interrupted"}:
        released = agent.release("stage")
        if not released.get("ok"):
            result["release_unconfirmed"] = ["stage"]
    return result


def _move(agent, route, target, before, info):
    try:
        status, body = agent._post(ROUTE + route, {"target": target})
    except Unreachable as error:
        return failure("unknown", str(error), device="stage", **info)
    if status != 202:
        message = body.get("error", "The move was refused.")
        code = "unknown" if status >= 500 else code_for(status, message)
        return failure(code, message, status=status, device="stage", **info)
    identifier = body["operation"]["id"]
    deadline = agent.clock() + MOVE_S
    while True:
        agent.sleep(POLL_S)
        try:
            agent.beat()
            status, body = agent._get(ROUTE + "state")
        except (Unreachable, ServiceError):
            status = None
        if status == 200:
            operation = body["operation"]
            if operation.get("id") != identifier:
                return failure(
                    "unknown", "Another stage move replaced this move.", device="stage", **info
                )
            if not operation["settling"]:
                break
        if agent.clock() >= deadline:
            message = f"No result within {MOVE_S:g} s."
            return failure("timeout", message, device="stage", **info)
    report = {
        "device": "stage",
        **info,
        "position_rotations": body["position"],
        "message": operation["message"],
    }
    if operation["status"] == "completed":
        return {"ok": True, **report, "outcome": "ok"}
    outcome = "stopped" if operation["status"] == "stopped" else "failed"
    result = failure(outcome, operation["message"], outcome=outcome, device="stage", **info)
    try:
        after = agent._read("stage", fresh=True).get("state")
    except (Unreachable, ServiceError):
        after = None
    notice = stall_notice(before, after)
    return {**report, **result, **({"notice": notice} if notice else {})}
