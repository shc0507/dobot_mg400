import time

import pytest

from mg400 import suction

CLIENT = "browser-a"

pytestmark = pytest.mark.usefixtures("isolated_controller_locks")


def vacuum(rig, operation):
    return rig.state.command({"action": "vacuum", "operation": operation}, CLIENT)


def test_steps_never_set_both_outputs_high():
    for steps in suction.STEPS.values():
        levels = {suction.PRESSURE_DO: 0, suction.VACUUM_DO: 0}
        for step in steps:
            if step[0] != "wait":
                levels[step[0]] = step[1]
                assert not all(levels.values())
        assert levels[suction.PRESSURE_DO] == 0


@pytest.mark.parametrize(
    ("index", "status"), [(0, 1), (17, 0), (1, 2), (True, 1), ("1", 0), (1.0, 1)]
)
def test_command_text_rejects_invalid_outputs(index, status):
    with pytest.raises(ValueError):
        suction.command_text(index, status)


def test_decode_state_reads_measured_bits():
    assert suction.decode_state(None, None) == {"suck": None, "blow": None, "held": None}
    held = 1 << (suction.GRIP_DI - 1)
    assert suction.decode_state(0b10, held) == {"suck": True, "blow": False, "held": True}
    others = ~held & 0xFFFF
    assert suction.decode_state(0b10, others) == {"suck": True, "blow": False, "held": False}
    assert suction.decode_state(0b01, 0) == {"suck": False, "blow": True, "held": False}
    assert suction.decode_state(0b01, None) == {"suck": False, "blow": True, "held": None}


def test_decode_state_without_a_switch(monkeypatch):
    monkeypatch.setattr(suction, "GRIP_DI", None)
    assert suction.decode_state(0b10, 0xFFFF) == {"suck": True, "blow": False, "held": None}


@pytest.mark.parametrize("mode", [4, 5])
def test_vacuum_actions_send_ordered_dashboard_outputs(make_sim_rig, mode):
    rig = make_sim_rig()
    rig.controller.update(mode=mode)
    rig.command("start_sync")
    rig.wait(lambda s: s["feedback_fresh"] and s["robot_mode"] == mode)
    expected = {
        "suck": (["DOExecute(1,0)", "DOExecute(2,1)"], {"suck": True, "blow": False}),
        "release": (
            ["DOExecute(2,0)", "DOExecute(1,1)", "DOExecute(1,0)"],
            {"suck": False, "blow": False},
        ),
        "off": (["DOExecute(2,0)", "DOExecute(1,0)"], {"suck": False, "blow": False}),
    }
    for operation in ("suck", "release", "suck", "off"):
        mark = rig.controller.mark()
        vacuum(rig, operation)
        rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == "vacuum")
        assert rig.snapshot()["last_command"]["result"] == "ok", rig.describe()
        sent, state = expected[operation]
        assert [t for t in rig.controller.sent(mark) if t.startswith("DO")] == sent
        # The simulator's vacuum switch follows suction.
        assert rig.snapshot()["vacuum"] == {**state, "held": state["suck"]}
    assert rig.controller.motion() == []
    assert not rig.snapshot()["locked"]


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "vacuum"},
        {"action": "vacuum", "operation": "on"},
        {"action": "vacuum", "operation": 1},
        {"action": "vacuum", "operation": "suck", "extra": True},
    ],
)
def test_invalid_vacuum_request_sends_nothing(make_sim_rig, payload):
    rig = make_sim_rig()
    rig.connect()
    mark = rig.controller.mark()
    with pytest.raises(ValueError):
        rig.state.command(payload, CLIENT)
    assert rig.controller.sent(mark) == []


def test_vacuum_rejects_moving_robot(make_sim_rig):
    rig = make_sim_rig()
    rig.connect()
    rig.controller.update(mode=7)
    rig.wait(lambda s: s["robot_mode"] == 7)
    mark = rig.controller.mark()
    with pytest.raises(RuntimeError, match="must be idle"):
        vacuum(rig, "suck")
    assert rig.controller.sent(mark) == []


def test_vacuum_requires_the_lease_owner(make_sim_rig):
    rig = make_sim_rig()
    rig.connect()
    with pytest.raises(PermissionError):
        rig.state.command({"action": "vacuum", "operation": "suck"}, "browser-b")


def test_stop_sends_no_output_command(make_sim_rig):
    rig = make_sim_rig()
    rig.connect()
    vacuum(rig, "suck")
    rig.wait(lambda s: not s["busy"] and s["vacuum"]["suck"])
    mark = rig.controller.mark()
    rig.command("stop")
    rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == "stop")
    assert not any(t.startswith("DO") for t in rig.controller.sent(mark))
    assert rig.snapshot()["vacuum"]["suck"]


def test_describe_lists_the_vacuum_command(make_sim_rig):
    rig = make_sim_rig()
    schema = rig.state.describe()["commands"]["vacuum"]
    assert "suck" in str(schema) and "release" in str(schema)


@pytest.fixture
def long_blow(monkeypatch):
    """Make the release pulse last 5 s, so a stop arrives while DO1 is on."""
    import mg400.joint_control as joint_control

    steps = dict(joint_control.VACUUM_STEPS)
    steps["release"] = tuple(
        ("wait", 5.0) if step[0] == "wait" else step for step in steps["release"]
    )
    monkeypatch.setattr(joint_control, "VACUUM_STEPS", steps)


@pytest.mark.parametrize("action", ["stop", "disable"])
def test_stop_during_the_blow_pulse_clears_only_the_blow_output(make_sim_rig, long_blow, action):
    rig = make_sim_rig()
    rig.connect()
    vacuum(rig, "release")
    rig.wait(lambda s: s["vacuum"]["blow"] is True)
    mark = rig.controller.mark()
    started = time.monotonic()
    rig.command(action)
    rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == action)
    # The stop does not wait for the 5 s pulse to end.
    assert time.monotonic() - started < 3
    assert rig.snapshot()["last_command"]["result"] in {"ok", "stopped"}
    assert rig.snapshot()["vacuum"] == {"suck": False, "blow": False, "held": False}
    sent = rig.controller.sent(mark)
    # The stop and the interrupted vacuum worker can both clear DO1; nothing touches DO2.
    outputs = [text for text in sent if text.startswith("DO")]
    assert outputs and set(outputs) == {"DOExecute(1,0)"}
    first = "ResetRobot()" if action == "stop" else "DisableRobot()"
    assert sent.index(first) < sent.index("DOExecute(1,0)")


def test_stop_clears_a_measured_blow_and_keeps_suction(make_sim_rig):
    rig = make_sim_rig()
    rig.connect()
    rig.controller.update(digital_outputs=0b11)
    rig.wait(lambda s: s["vacuum"]["blow"] is True)
    mark = rig.controller.mark()
    rig.command("stop")
    rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == "stop")
    assert [t for t in rig.controller.sent(mark) if t.startswith("DO")] == ["DOExecute(1,0)"]
    rig.wait(lambda s: s["vacuum"]["blow"] is False)
    assert rig.snapshot()["vacuum"]["suck"] is True


def test_stop_while_sucking_sends_no_output_command(make_sim_rig):
    rig = make_sim_rig()
    rig.connect()
    vacuum(rig, "suck")
    rig.wait(lambda s: not s["busy"] and s["vacuum"]["suck"])
    mark = rig.controller.mark()
    rig.command("disable")
    rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == "disable")
    assert not any(t.startswith("DO") for t in rig.controller.sent(mark))
    assert rig.snapshot()["vacuum"]["suck"] is True


@pytest.mark.parametrize(("seconds", "pulse"), [(None, 0.3), (0.05, 0.05), (0.001, 0.02), (5, 0.3)])
def test_blow_seconds_defaults_and_clamps(seconds, pulse):
    assert suction.blow_seconds(seconds) == pytest.approx(pulse)


@pytest.mark.parametrize("seconds", ["0.1", True, float("nan")])
def test_blow_seconds_rejects_non_numbers(seconds):
    with pytest.raises(ValueError):
        suction.blow_seconds(seconds)


def test_release_with_seconds_sends_the_same_outputs_for_a_short_pulse(make_sim_rig, monkeypatch):
    import mg400.joint_control as joint_control

    held = []
    plain = joint_control.JointControl._hold_outputs

    def record(self, seconds, modes):
        held.append(seconds)
        return plain(self, seconds, modes)

    monkeypatch.setattr(joint_control.JointControl, "_hold_outputs", record)
    rig = make_sim_rig()
    rig.connect()
    mark = rig.controller.mark()
    rig.state.command({"action": "vacuum", "operation": "release", "seconds": 0.03}, CLIENT)
    rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == "vacuum")
    assert rig.snapshot()["last_command"]["result"] == "ok", rig.describe()
    assert [t for t in rig.controller.sent(mark) if t.startswith("DO")] == [
        "DOExecute(2,0)",
        "DOExecute(1,1)",
        "DOExecute(1,0)",
    ]
    assert held == [pytest.approx(0.03)]
    assert rig.snapshot()["vacuum"]["blow"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "vacuum", "operation": "suck", "seconds": 0.05},
        {"action": "vacuum", "operation": "off", "seconds": 0.05},
        {"action": "vacuum", "operation": "release", "seconds": "0.05"},
    ],
)
def test_seconds_only_for_a_numeric_release(make_sim_rig, payload):
    rig = make_sim_rig()
    rig.connect()
    mark = rig.controller.mark()
    with pytest.raises(ValueError):
        rig.state.command(payload, CLIENT)
    assert rig.controller.sent(mark) == []


def test_describe_lists_the_release_seconds_range(make_sim_rig):
    rig = make_sim_rig()
    seconds = rig.state.describe()["commands"]["vacuum"]["params"]["properties"]["seconds"]
    assert (seconds["minimum"], seconds["maximum"]) == suction.BLOW_SECONDS_RANGE
