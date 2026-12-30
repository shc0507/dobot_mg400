"""labctl transfer moves and the stall explanation, with a fake Console."""

import pytest
from test_agent_cli import beat, make, run_cli, states

from orchestrator.agent import Unreachable, stall_notice

BASE = "api/console/ws/sample-transfer/"


def stage(position=0.0, fault="none", **fields):
    return {
        "busy": False,
        "motors": [
            {"id": "insert", "position_rotations": position, "fault": fault, "mode": "idle"}
        ],
        **fields,
    }


def operation(status, *, settling=False, identifier="op", message=""):
    return {
        "operation": {
            "id": identifier,
            "status": status,
            "settling": settling,
            "message": message,
        },
        "position": {"x": 1.0, "y": 2.0, "insert": 28.16},
    }


def console(*results, mine=False, stages=None, start=None):
    replies = list(results)
    return make(
        {
            "api/console/heartbeat": beat(*([{"device": "stage"}] if mine else [])),
            "api/console/control/stage/take": (200, {"control": {}}),
            "api/console/control/stage/release": (200, {"result": "released"}),
            "api/console/state/stage": states(*(stages or [stage()])),
            "api/console/stop/stage": (200, {"outcome": "confirmed"}),
            BASE + "move": start or (202, operation("moving", settling=True)),
            BASE + "stage/move": start or (202, operation("moving", settling=True)),
            BASE + "state": lambda data: (
                200,
                replies.pop(0) if len(replies) > 1 else replies[0],
            ),
        }
    )


@pytest.mark.parametrize(
    "verb,route,target",
    [
        ("insert", "move", "fully_in"),
        ("extract", "move", "fully_out"),
        ("microscope", "stage/move", "microscope"),
    ],
)
def test_transfer_sends_1_console_move_and_waits_for_it(verb, route, target):
    agent, http = console(operation("moving", settling=True), operation("completed"))
    code, result = run_cli(["transfer", verb], agent)
    assert code == 0 and result["outcome"] == "ok"
    assert result["position_rotations"]["insert"] == 28.16
    assert http.sent(BASE + route) == [{"target": target}]
    assert len(http.sent("api/console/control/stage/release")) == 1


def test_transfer_keeps_a_stage_that_was_already_taken():
    agent, http = console(operation("completed"), mine=True)
    assert run_cli(["transfer", "insert"], agent)[0] == 0
    assert not http.sent("api/console/control/stage/take")
    assert not http.sent("api/console/control/stage/release")


def test_a_stalled_insert_that_never_moved_names_the_motor_power():
    agent, _ = console(
        operation("failed", message="Stage motion stopped before the target."),
        stages=[stage(0.0), stage(0.001, "stall")],
    )
    code, result = run_cli(["transfer", "insert"], agent)
    assert code == 1 and "motor power" in result["notice"]
    assert result["notice"].endswith("labctl stage clear-fault insert")


@pytest.mark.parametrize(
    "before,after",
    [
        (stage(0.0), stage(3.0, "stall")),  # It moved: something blocks it.
        (stage(0.0), stage(0.0, "tracking")),
        (stage(0.0, "stall"), stage(0.0, "stall")),  # An old fault, not this move.
        (stage(0.0), None),
        (None, stage(0.0, "stall")),
    ],
)
def test_other_faults_do_not_blame_the_motor_power(before, after):
    assert stall_notice(before, after) is None


def test_a_stalled_stage_goto_gives_the_same_notice():
    last = {"id": "c1", "action": "move_to_position", "result": "failed", "message": "stall"}
    agent, _ = make(
        {
            "api/console/heartbeat": beat({"device": "stage", "holder": "h"}),
            "api/console/state/stage": states(stage(0.0), stage(0.0, "stall", last_command=last)),
            "api/console/command/stage": (202, {"command_id": "c1"}),
        }
    )
    code, result = run_cli(["stage", "goto", "insert", "28.1"], agent)
    assert code == 1 and "motor power" in result["notice"]


def test_a_refused_move_is_not_repeated():
    agent, http = console(
        operation("completed"), start=(400, {"error": "Calibrate Insert in Motion."})
    )
    code, result = run_cli(["transfer", "insert"], agent)
    assert code == 2 and result["error"]["message"] == "Calibrate Insert in Motion."
    assert len(http.sent(BASE + "move")) == 1


@pytest.mark.parametrize("lost", [False, True])
def test_a_failed_read_before_the_move_releases_the_stage(lost):
    agent, http = console(operation("completed"))

    def read(data):
        if lost:
            raise Unreachable("No reply from the Console.")
        return 500, {"error": "The stage state could not be read."}

    http.routes["api/console/state/stage"] = read
    code, result = run_cli(["transfer", "insert"], agent)
    assert code != 0 and result["outcome"] == "refused"
    assert not http.sent(BASE + "move")
    assert len(http.sent("api/console/control/stage/release")) == 1


def test_a_replaced_move_is_unknown_and_keeps_the_stage():
    agent, http = console(operation("moving", settling=True, identifier="other"))
    code, result = run_cli(["transfer", "extract"], agent)
    assert code == 3 and result["outcome"] == "unknown"
    assert not http.sent("api/console/control/stage/release")


def test_interrupt_stops_the_stage():
    agent, http = console(operation("moving", settling=True))

    def interrupt(data):
        raise KeyboardInterrupt

    http.routes[BASE + "state"] = interrupt
    code, result = run_cli(["transfer", "insert"], agent)
    assert code == 130 and result["stop"]["results"] == {"stage": "confirmed"}
    assert len(http.sent("api/console/stop/stage")) == 1
