import itertools
import logging
import threading
import time
from unittest.mock import Mock

import pytest
from helpers import Feed, PanelControl, block_network, wait_for

from mg400.controller_link import LinkState
from mg400.controller_ownership import ControllerOwnership
from mg400.feedback import Feedback
from mg400.joint_control import JointControl, PreparationRejectedError, TargetRejectedError
from mg400.web_control import RobotPanelState

pytestmark = pytest.mark.usefixtures("isolated_controller_locks")


@pytest.fixture
def rig(monkeypatch):
    block_network(monkeypatch)
    feed = Feed()
    controls = []

    def factory(*args, **kwargs):
        control = PanelControl(*args, **kwargs)
        controls.append(control)
        return control

    state = RobotPanelState("robot.test", connection_factory=feed, control_factory=factory)
    yield state, feed, controls
    for control in controls:
        control.release_move.set()
        control.release_pose.set()
    feed.read.set()
    state.close()


def connect(state):
    state.command({"action": "start_sync"}, "browser-a")
    wait_for(lambda: state.snapshot()["feedback_fresh"])


def execute(state, **extra):
    return state.command(
        {
            "action": "execute",
            "targets": {"x": 250, "y": 0, "z": 30, "r": 0, **extra},
        },
        "browser-a",
    )


@pytest.mark.parametrize("action", ["start_sync", "disable"])
def test_another_panel_cannot_connect_or_disable(rig, action):
    state, feed, controls = rig
    connect(state)
    other_feed = Feed()
    other = RobotPanelState(
        "robot.test", connection_factory=other_feed, control_factory=PanelControl
    )
    try:
        with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
            other.command({"action": action}, "browser-b")
        assert other_feed.connections == 0
        assert other._control.calls == []
        assert not other.snapshot()["syncing"]
        assert not other.snapshot()["locked"]
    finally:
        other.close()


@pytest.mark.parametrize("failure", [None, ConnectionError("Robot is offline")])
def test_stop_without_the_lock_sends_reset_and_stays_unconfirmed(rig, failure):
    state, feed, controls = rig
    connect(state)
    other_feed = Feed()
    other_controls = []

    def factory(*args, **kwargs):
        control = PanelControl(*args, **kwargs)
        control.failure = failure
        other_controls.append(control)
        return control

    other = RobotPanelState("robot.test", connection_factory=other_feed, control_factory=factory)
    try:
        for _ in range(2):
            # Each request sends again, like a stop that holds the lock.
            assert other.stop("browser-b", wait_s=1)["stop"] == "unconfirmed"
        wait_for(lambda: not other.snapshot()["busy"])
        assert [control.calls for control in other_controls] == [[], ["send_stop"], ["send_stop"]]
        snapshot = other.snapshot()
        assert snapshot["stop_unconfirmed"] and snapshot["locked"]
        assert not snapshot["syncing"] and other_feed.connections == 0
        assert snapshot["last_command"]["action"] == "stop"
        assert snapshot["last_command"]["result"] == "failed"
        expected = "Robot is offline" if failure else "ResetRobot() is sent without the robot lock"
        assert expected in snapshot["message"]
        assert "physical emergency stop" in snapshot["message"]
        with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
            other.command({"action": "disable"}, "browser-b")
        # The lock holder keeps its session.
        assert state.snapshot()["syncing"] and not state.snapshot()["locked"]
        assert all("send_stop" not in control.calls for control in controls)
    finally:
        other.close()


def test_stops_without_the_lock_send_one_at_a_time(rig):
    state, feed, controls = rig
    connect(state)
    active, overlap = [], []
    gate = threading.Event()

    class GatedControl(PanelControl):
        def send_stop(self):
            active.append(self)
            overlap.append(len(active))
            gate.wait(2)
            active.remove(self)
            super().send_stop()

    other = RobotPanelState("robot.test", connection_factory=Feed(), control_factory=GatedControl)
    try:
        # The direct and console paths of one labctl stop arrive together.
        other.stop("browser-b")
        other.stop("browser-c")
        wait_for(lambda: overlap == [1])
        time.sleep(0.05)
        assert overlap == [1]
        gate.set()
        wait_for(lambda: not other.snapshot()["busy"])
        assert overlap == [1, 1]
    finally:
        gate.set()
        other.close()


def test_confirmed_disconnect_releases_ownership_after_feedback_reader_exits(rig):
    state, feed, controls = rig
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    connect(state)
    feed.read.clear()
    time.sleep(0.03)
    contender = ControllerOwnership("robot.test")
    state.command({"action": "stop_sync"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    assert not state.snapshot()["syncing"]
    assert state.snapshot()["controller_id"] is None and not state.snapshot()["locked"]
    with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
        contender.acquire()
    feed.read.set()

    def acquire_released():
        try:
            contender.acquire()
        except RuntimeError:
            return False
        return True

    try:
        wait_for(acquire_released)
        assert not state.snapshot()["syncing"]
        with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
            state.command({"action": "start_sync"}, "browser-a")
    finally:
        contender.release()
    connect(state)


def test_initial_feedback_failure_releases_ownership_for_another_panel(rig):
    state, feed, controls = rig

    def fail():
        raise ConnectionError("Robot is offline")

    feed.read_latest = fail
    state.command({"action": "start_sync"}, "browser-a")
    wait_for(lambda: "Robot is offline" in state.snapshot()["message"])
    assert not state.snapshot()["syncing"] and not state.snapshot()["locked"]
    other_feed = Feed()
    other = RobotPanelState(
        "robot.test", connection_factory=other_feed, control_factory=PanelControl
    )

    def connect_other():
        try:
            other.command({"action": "start_sync"}, "browser-b")
        except RuntimeError:
            return False
        return True

    try:
        wait_for(connect_other)
        wait_for(lambda: other.snapshot()["feedback_fresh"])
        assert controls[0].calls == []
    finally:
        other.close()


def test_stop_without_sync_sends_reset_and_reports_unconfirmed_without_a_lock(rig):
    state, feed, controls = rig
    gate = threading.Event()

    class GatedControl(PanelControl):
        def send_stop(self):
            gate.wait(2)
            super().send_stop()

    def factory(*args, **kwargs):
        control = GatedControl(*args, **kwargs)
        controls.append(control)
        return control

    state._control_factory = factory
    try:
        # The direct and console paths of one labctl stop arrive together.
        for _ in range(2):
            assert state.stop("browser-a", wait_s=0)["stop"] == "unconfirmed"
            assert not state.snapshot()["locked"]
    finally:
        gate.set()
    wait_for(lambda: not state.snapshot()["busy"])
    assert [control.calls for control in controls] == [[], ["send_stop"], ["send_stop"]]
    snapshot = state.snapshot()
    assert not snapshot["locked"] and not snapshot["stop_unconfirmed"]
    assert snapshot["fault"] is None
    assert snapshot["last_command"]["result"] == "failed"
    assert "without robot feedback" in snapshot["message"]
    contender = ControllerOwnership("robot.test")

    def acquired():
        try:
            contender.acquire()
        except RuntimeError:
            return False
        return True

    wait_for(acquired)
    contender.release()
    # The next session needs no Recover.
    connect(state)
    state.command({"action": "enable"}, "browser-a")
    wait_for(lambda: state.snapshot()["last_command"]["action"] == "enable")
    assert state.snapshot()["last_command"]["result"] == "ok"


def test_release_before_feedback_connects_sends_nothing_and_stays_unlocked(rig):
    state, feed, controls = rig

    def fail():
        raise ConnectionError("Robot is offline")

    feed.read_latest = fail
    state.acquire("console-a")
    wait_for(lambda: "Robot is offline" in state.snapshot()["message"])
    state.release("console-a")
    snapshot = state.snapshot()
    assert not snapshot["locked"] and not snapshot["stop_unconfirmed"]
    assert snapshot["lease"]["holder"] is None and not snapshot["busy"]
    assert len(controls) == 1 and controls[0].calls == []
    assert snapshot["last_command"]["action"] == "stop_sync"
    assert snapshot["last_command"]["result"] == "ok"


def test_holder_that_takes_control_again_during_its_release_keeps_the_lease(rig):
    state, feed, controls = rig
    entered, release = threading.Event(), threading.Event()

    def block():
        entered.set()
        assert release.wait(2)
        return {"ok": True}

    state.acquire("agent-a")
    wait_for(lambda: state.snapshot()["feedback_fresh"])
    controls[0].stop = block
    state.release("agent-a")
    try:
        assert entered.wait(1)
        assert state.acquire("agent-a")["holder"] == "agent-a"
    finally:
        release.set()
    wait_for(lambda: not state.snapshot()["busy"])
    assert state.renew("agent-a")["holder"] == "agent-a"
    assert state.snapshot()["syncing"]


def test_non_finite_payload_is_reported_as_unknown(rig):
    state, feed, controls = rig
    feed.sample = Feedback((1, 2, 3, 4), 5, 0, False, load_kg=float("inf"))
    connect(state)
    assert state.snapshot()["payload_kg"] is None
    feed.sample = Feedback((1, 2, 3, 4), 5, 0, False, load_kg=0.25)
    wait_for(lambda: state.snapshot()["payload_kg"] == 0.25)


def test_snapshot_reports_the_pressure_reader_and_none_without_one(rig):
    state, feed, controls = rig
    assert state.snapshot()["pressure"] is None
    reader = Mock(reading=Mock(return_value={"abs_hpa": 960.0, "gauge_hpa": -49.5}))
    assert RobotPanelState("192.0.2.1", pressure=reader).snapshot()["pressure"] == {
        "abs_hpa": 960.0,
        "gauge_hpa": -49.5,
    }


@pytest.mark.parametrize("action", ["disable"])
def test_safety_command_without_sync_retains_ownership_after_unverified_result(rig, action):
    state, feed, controls = rig
    entered, release = threading.Event(), threading.Event()

    def block():
        entered.set()
        assert release.wait(2)
        return {"ok": True}

    setattr(controls[0], action, block)
    contender = ControllerOwnership("robot.test")
    try:
        state.command({"action": action}, "browser-a")
        assert entered.wait(1)
        with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
            contender.acquire()
        assert feed.connections == 0
    finally:
        release.set()
    wait_for(lambda: not state.snapshot()["busy"])
    assert state.snapshot()["locked"] and state.snapshot()["stop_unconfirmed"]
    assert state.snapshot()["last_command"]["result"] == "failed"
    assert "physical emergency stop" in state.snapshot()["message"]
    state.close()
    with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
        contender.acquire()


def test_close_releases_ownership_after_confirmed_stop(rig):
    state, feed, controls = rig
    connect(state)
    state.close()
    contender = ControllerOwnership("robot.test")
    try:
        contender.acquire()
        assert controls[0].calls == ["stop"]
        assert controls[0].stopped
    finally:
        contender.release()


def test_close_retains_ownership_after_unconfirmed_stop(rig):
    state, feed, controls = rig
    connect(state)
    controls[0].stop_ok = False
    state.close()
    with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
        ControllerOwnership("robot.test").acquire()
    assert state.snapshot()["locked"]
    assert "unconfirmed" in state.snapshot()["message"]


def test_close_retains_ownership_while_pose_query_is_still_running(rig):
    state, feed, controls = rig
    entered, release = threading.Event(), threading.Event()

    def read_pose():
        entered.set()
        assert release.wait(3)
        return (250, 0, 30, 0)

    controls[0].read_pose = read_pose
    connect(state)
    assert entered.wait(1)
    try:
        state.close()
        with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
            ControllerOwnership("robot.test").acquire()
    finally:
        release.set()


def test_close_retains_ownership_for_backend_command_uncertainty(rig):
    state, feed, controls = rig
    connect(state)
    controls[0].feedback_retention_reason = lambda: "A controller acknowledgement is pending."
    state.close()
    with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
        ControllerOwnership("robot.test").acquire()


def test_feedback_thread_start_failure_releases_ownership(rig, monkeypatch):
    state, feed, controls = rig
    start = threading.Thread.start

    def start_thread(thread):
        if thread._target.__name__ == "_read_feedback":
            raise RuntimeError("Thread creation failed")
        return start(thread)

    monkeypatch.setattr(threading.Thread, "start", start_thread)
    with pytest.raises(RuntimeError, match="Thread creation failed"):
        state.command({"action": "start_sync"}, "browser-a")
    state.close()
    contender = ControllerOwnership("robot.test")
    try:
        contender.acquire()
        assert feed.connections == 0
        assert controls[0].calls == []
        assert not state.snapshot()["syncing"]
        assert state.snapshot()["controller_id"] is None
    finally:
        contender.release()


def test_disconnect_retains_ownership_until_active_pose_query_exits(rig):
    state, feed, controls = rig
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    control = controls[0]
    control.release_pose.clear()
    connect(state)
    assert control.pose_entered.wait(1)
    contender = ControllerOwnership("robot.test")
    state.command({"action": "stop_sync"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    assert state.snapshot()["syncing"]
    with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
        contender.acquire()
    assert not state.snapshot()["busy"]
    control.release_pose.set()
    wait_for(lambda: not state.snapshot()["syncing"])
    state.close()
    try:
        contender.acquire()
    finally:
        contender.release()


def test_sync_reads_feedback_and_pose_without_moving(rig):
    state, feed, controls = rig
    connect(state)
    wait_for(lambda: state.snapshot()["actual"] == [250, 0, 30, 0])
    assert state.snapshot()["joints"] == [1, 2, 3, 4]
    assert state.snapshot()["controller_id"] == "browser-a"
    assert controls[0].calls == []


def test_browser_identity_and_owner_are_required(rig):
    state, feed, controls = rig
    payload = {"action": "enable"}
    with pytest.raises(ValueError, match="client ID"):
        state.command({"action": "enable"})
    with pytest.raises(PermissionError, match="Start sync"):
        state.command(payload, "browser-a")
    connect(state)
    with pytest.raises(PermissionError, match="Another browser"):
        state.command({"action": "start_sync"}, "browser-b")
    with pytest.raises(PermissionError, match="Another browser"):
        state.command(payload, "browser-b")
    assert state.snapshot()["controller_id"] == "browser-a"


def test_robot_targets_have_no_demo_bounds_and_home_uses_joint_zero(rig):
    state, feed, controls = rig
    connect(state)
    execute(state, x=-500, z=-10, r=300)
    wait_for(lambda: not state.snapshot()["busy"])
    assert controls[0].calls == [("linear", (-500, 0, -10, 300))]
    state.command({"action": "home"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    assert controls[0].calls[-1] == ("joint", (0, 0, 0, 0))


@pytest.mark.parametrize(
    "change",
    [
        {"x": True},
        {"z": float("nan")},
    ],
)
def test_invalid_targets_never_reach_control(rig, change):
    state, feed, controls = rig
    connect(state)
    with pytest.raises(ValueError):
        execute(state, **change)
    assert controls[0].calls == []


def test_motion_requires_fresh_enabled_feedback(rig):
    state, feed, controls = rig
    feed.sample = Feedback((0, 0, 0, 0), 4, 0, False)
    connect(state)
    with pytest.raises(RuntimeError, match="Enable"):
        execute(state)
    with state._lock:
        state._received -= 1
        with pytest.raises(RuntimeError, match="stale"):
            state.command({"action": "enable"}, "browser-a")
    assert controls[0].calls == []


def test_blocked_motion_does_not_block_snapshot_or_other_browser_stop(rig):
    state, feed, controls = rig
    connect(state)
    control = controls[0]
    control.release_move.clear()
    execute(state)
    assert control.move_entered.wait(1)
    started = time.monotonic()
    assert state.snapshot()["busy"]
    assert state.snapshot()["actual"] == [None] * 4
    state.command({"action": "stop"}, "browser-b")
    assert time.monotonic() - started < 0.2
    assert control.stopped
    assert control.stop_entered.wait(1)
    control.release_move.set()
    wait_for(lambda: not state.snapshot()["busy"])
    assert state.snapshot()["locked"]


def test_disable_recovers_only_after_previous_operation_exits(rig):
    state, feed, controls = rig
    connect(state)
    original = controls[0]
    original.release_move.clear()
    execute(state)
    assert original.move_entered.wait(1)
    state.command({"action": "disable"}, "browser-b")
    wait_for(lambda: "stationary" in original.calls)
    assert len(controls) == 1
    assert state.snapshot()["locked"]
    original.release_move.set()
    wait_for(lambda: len(controls) == 2)
    assert not state.snapshot()["locked"]


def test_expired_lease_cannot_be_revived_by_late_heartbeat(rig):
    state, feed, controls = rig
    connect(state)
    with state._lock:
        state._heartbeat -= 4
    with pytest.raises(RuntimeError, match="Acquire the control lease"):
        state.renew("browser-a")
    snapshot = state.snapshot()
    assert snapshot["controller_id"] is None
    assert snapshot["locked"]
    assert controls[0].stop_entered.wait(1)
    state.command({"action": "start_sync"}, "browser-b")
    assert state.snapshot()["controller_id"] == "browser-b"
    assert state.snapshot()["locked"]


@pytest.mark.parametrize("revocation", ["owner", "lease"])
def test_real_control_rechecks_browser_authority_before_sending(monkeypatch, revocation):
    block_network(monkeypatch, "create_connection", "socket", "getaddrinfo")
    monkeypatch.setattr(RobotPanelState, "_watch", lambda self: None)
    feed = Feed()
    feed.sample = Feedback((0, 0, 0, 0), 4, 0, False)
    monkeypatch.setattr(JointControl, "read_pose", lambda self: (250, 0, 30, 0))
    monkeypatch.setattr(
        JointControl,
        "_preflight",
        lambda self, modes: (4, feed.sample.joints_deg),
    )
    monkeypatch.setattr(JointControl, "_wait_stable", lambda self, **kwargs: feed.sample)
    sent = []
    connected = False

    class Connection:
        def __enter__(self):
            nonlocal connected
            if not connected:
                connected = True
                with state._lock:
                    assert state._owner == "browser-a"
                    if revocation == "owner":
                        state._owner = None
                    else:
                        state._heartbeat -= state.LEASE_SECONDS + 1
            return self

        def __exit__(self, *args):
            pass

        def settimeout(self, timeout):
            pass

        def sendall(self, packet):
            self.packet = packet
            sent.append(packet)

        def recv(self, size):
            return b"0,{}," + self.packet + b";"

    monkeypatch.setattr(JointControl, "_connect", lambda self, *args: Connection())
    state = RobotPanelState("robot.test", connection_factory=feed)
    try:
        connect(state)
        state.command({"action": "enable"}, "browser-a")
        wait_for(lambda: not state.snapshot()["busy"])
        assert connected
        # The failed operation's stop and the panel's stop request each send ResetRobot().
        assert sent == [b"ResetRobot()"] * 2
        assert state.snapshot()["locked"]
        assert state._control.stopped
    finally:
        state.close()


def test_watchdog_stops_for_stale_feedback(rig):
    state, feed, controls = rig
    connect(state)
    feed.read.clear()
    with state._lock:
        state._started -= 2
    assert controls[0].stop_entered.wait(1)
    assert state.snapshot()["locked"]


def stop_feedback(feed):
    """Hold the feedback reader until the returned function resumes it."""
    gate = threading.Event()

    def read_latest():
        gate.wait()
        time.sleep(0.01)
        return feed.sample

    feed.read_latest = read_latest

    def resume():
        del feed.read_latest
        gate.set()

    return resume


@pytest.mark.parametrize(
    ("link", "message"),
    [
        (LinkState("eth1", True, "unresolved"), "Controller hung: link up, no ARP reply."),
        (LinkState("eth1", False, "unresolved"), "Controller link down: no Ethernet carrier"),
    ],
)
def test_lost_feedback_reports_the_controller_link_state(rig, link, message):
    state, feed, controls = rig
    probes = []

    def link_probe(host):
        probes.append(host)
        return link

    state._link_probe = link_probe
    connect(state)
    assert state.snapshot()["controller_link"] is None
    assert probes == []
    resume = stop_feedback(feed)
    wait_for(lambda: state.snapshot()["stop_unconfirmed"])
    wait_for(lambda: state.snapshot()["message"].startswith(message))
    snapshot = state.snapshot()
    assert snapshot["controller_link"] == link.as_dict()
    assert snapshot["fault"]["message"].startswith(message)
    assert set(probes) == {"robot.test"}
    if link.hung:
        assert "Power-cycle the controller" in state._recovery_hint()
    # Fresh feedback clears the link state.
    resume()
    wait_for(lambda: state.snapshot()["controller_link"] is None)


def test_unknown_link_state_keeps_the_stale_feedback_message(rig):
    state, feed, controls = rig
    state._link_probe = lambda host: LinkState("eth1", True, "unknown")
    connect(state)
    resume = stop_feedback(feed)
    wait_for(lambda: state.snapshot()["controller_link"] is not None)
    assert not state.snapshot()["message"].startswith("Controller")
    assert "Power-cycle" not in state._recovery_hint()
    resume()


def test_pose_reads_are_serial_with_motion(rig):
    state, feed, controls = rig
    control = controls[0]
    control.release_pose.clear()
    connect(state)
    assert control.pose_entered.wait(1)
    execute(state)
    assert not control.move_entered.wait(0.05)
    control.release_pose.set()
    assert control.move_entered.wait(1)


@pytest.mark.parametrize(
    "error",
    [
        TargetRejectedError("outside limits"),
        PreparationRejectedError("retry"),
    ],
)
def test_preparation_rejection_keeps_control_available(rig, error):
    state, feed, controls = rig
    connect(state)
    controls[0].failure = error
    execute(state)
    wait_for(lambda: not state.snapshot()["busy"])
    assert not state.snapshot()["locked"]
    assert "stop" not in controls[0].calls
    assert state.snapshot()["message"] == str(error)


def test_value_error_after_operation_starts_locks_control(rig):
    state, feed, controls = rig
    connect(state)
    controls[0].failure = ValueError("Invalid controller response")
    execute(state)
    wait_for(lambda: not state.snapshot()["busy"])
    assert state.snapshot()["locked"]
    assert "stop" in controls[0].calls


def test_stopped_control_rejects_new_commands_before_queue(rig):
    state, feed, controls = rig
    connect(state)
    controls[0].stopped = True
    with pytest.raises(RuntimeError, match="locked"):
        execute(state)
    assert controls[0].calls == []


def test_disable_disconnect_reconnect_can_enable_without_another_disable(rig):
    state, feed, controls = rig
    connect(state)
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    wait_for(lambda: state.snapshot()["robot_mode"] == 4)
    state.command({"action": "disable"}, "browser-a")
    wait_for(lambda: len(controls) == 2)
    disconnected_control = controls[1]

    state.command({"action": "stop_sync"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"] and not state.snapshot()["locked"])
    # The arm was already disabled, so no rest check: it may be moved by hand.
    assert disconnected_control.calls == ["disable"]
    assert not state.snapshot()["syncing"]
    assert not state.snapshot()["locked"]
    assert state.snapshot()["controller_id"] is None

    state._reader.join(1)
    connect(state)
    state.command({"action": "enable"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    assert controls[-1].calls == ["enable"]


def test_disabled_disconnect_keeps_feedback_and_lock_if_verification_fails(rig):
    state, feed, controls = rig
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    connect(state)

    def fail():
        raise RuntimeError("Disable acknowledgement is unknown")

    controls[0].disable = fail
    state.command({"action": "stop_sync"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    assert state.snapshot()["syncing"]
    assert state.snapshot()["locked"]
    assert "unconfirmed" in state.snapshot()["message"]
    state.command({"action": "start_sync"}, "browser-a")
    with pytest.raises(RuntimeError, match="locked"):
        state.command({"action": "enable"}, "browser-a")
    assert len(controls) == 1


@pytest.mark.parametrize("new_owner", [False, True])
def test_enabled_disconnect_keeps_feedback_until_explicit_disable(make_sim_rig, new_owner):
    rig = make_sim_rig()
    rig.connect()
    instance = rig.snapshot()["instance"]
    rig.command("stop_sync")
    rig.wait(lambda s: not s["busy"] and s["controller_id"] is None)
    snapshot = rig.snapshot()
    assert snapshot["syncing"] and snapshot["feedback_fresh"]
    assert snapshot["locked"] and not snapshot["stop_unconfirmed"]
    assert snapshot["robot_mode"] == 5 and snapshot["last_command"]["result"] == "stopped"
    rig.wait_reads(3)
    rig.wait_passes(worker=2, watchdog=2)
    assert rig.controller.sent().count("ResetRobot()") == 1
    assert "DisableRobot()" not in rig.controller.sent()
    assert rig.state._ownership.held and rig.state._reader.is_alive()
    contender = ControllerOwnership("robot.test")
    with pytest.raises(RuntimeError, match="Robot controlled by another panel"):
        contender.acquire()

    if new_owner:
        rig.state.command({"action": "start_sync"}, "browser-b")
        assert rig.snapshot()["controller_id"] == "browser-b"
        with pytest.raises(RuntimeError, match="locked"):
            rig.state.command({"action": "enable"}, "browser-b")
    rig.state.command({"action": "disable"}, "browser-b")
    rig.wait(lambda s: not s["busy"] and not s["locked"])
    snapshot = rig.snapshot()
    assert snapshot["syncing"] is new_owner
    assert snapshot["robot_mode"] == 4 and not snapshot["stop_unconfirmed"]
    assert snapshot["controller_id"] == ("browser-b" if new_owner else None)
    assert snapshot["instance"] == instance
    assert snapshot["last_command"]["action"] == "disable"
    assert snapshot["last_command"]["result"] == "ok"
    assert rig.controller.sent().count("DisableRobot()") == 1
    assert "EnableRobot(0.117,0,0,0)" not in rig.controller.sent()
    if new_owner:
        rig.wait_reads(3)
        assert rig.state._ownership.held and rig.state._reader.is_alive()
    else:
        rig.state._reader.join(1)
        rig.wait_passes(watchdog=1)
        assert not rig.state._ownership.held


@pytest.mark.parametrize("failure", ["exception", "stale"])
def test_disconnect_feedback_loss_invalidates_cached_stop_without_an_owner(
    make_sim_rig, monkeypatch, failure
):
    rig = make_sim_rig()
    rig.connect()
    rig.command("stop_sync")
    rig.wait(lambda s: not s["busy"] and s["controller_id"] is None)
    assert not rig.snapshot()["stop_unconfirmed"]
    entered, resume = threading.Event(), threading.Event()
    original = rig._feed.read_latest

    def lost_feedback():
        entered.set()
        if failure == "exception":
            raise ConnectionError("Offline fixture feedback lost")
        assert resume.wait(4)
        return original()

    monkeypatch.setattr(rig._feed, "read_latest", lost_feedback)
    try:
        assert entered.wait(1)
        if failure == "stale":
            rig.wait(lambda s: not s["feedback_fresh"])
            # A brief stale sample is not a reader failure. An explicit Stop
            # still cannot reuse its earlier verdict during that gap.
            assert not rig.state._feedback_failed
            assert not rig.snapshot()["stop_unconfirmed"]
            rig.state.command({"action": "stop"}, "browser-b")
        rig.wait(lambda s: not s["busy"] and s["stop_unconfirmed"])
        snapshot = rig.snapshot()
        assert snapshot["locked"] and snapshot["controller_id"] is None
        assert "Robot feedback is absent or stale" in snapshot["message"]
        assert rig.state._ownership.held
        assert "DisableRobot()" not in rig.controller.sent()
        # The stop after the feedback failure sends ResetRobot() again.
        assert rig.controller.sent().count("ResetRobot()") == 2
    finally:
        monkeypatch.setattr(rig._feed, "read_latest", original)
        resume.set()


def test_short_retained_feedback_gap_allows_disable_after_feedback_returns(
    make_sim_rig, monkeypatch
):
    rig = make_sim_rig()
    rig.connect()
    rig.command("stop_sync")
    rig.wait(lambda s: not s["busy"] and s["controller_id"] is None)
    entered, resumed = threading.Event(), threading.Event()
    original = rig._feed.read_latest

    def brief_gap():
        if not entered.is_set():
            entered.set()
            # Longer than the freshness window, shorter than the reader's 1 s timeout.
            time.sleep(0.4)
            resumed.set()
        return original()

    monkeypatch.setattr(rig._feed, "read_latest", brief_gap)
    assert entered.wait(1)
    rig.wait(lambda s: not s["feedback_fresh"])
    rig.wait_passes(watchdog=1)
    assert not rig.state._feedback_failed and not rig.snapshot()["stop_unconfirmed"]
    assert rig.snapshot()["locked"] and rig.state._ownership.held
    assert resumed.wait(1)
    rig.wait(lambda s: s["feedback_fresh"])
    rig.state.command({"action": "disable"}, "browser-b")
    rig.wait(lambda s: not s["busy"] and not s["syncing"] and not s["locked"])
    snapshot = rig.snapshot()
    assert not snapshot["stop_unconfirmed"] and snapshot["robot_mode"] == 4
    assert snapshot["controller_id"] is None
    assert snapshot["last_command"]["result"] == "ok"
    assert rig.controller.sent().count("ResetRobot()") == 1
    assert rig.controller.sent().count("DisableRobot()") == 1
    assert "EnableRobot(0.117,0,0,0)" not in rig.controller.sent()


@pytest.mark.parametrize("mode,error", [(7, False), (9, False), (5, True)])
def test_stop_after_a_confirmed_stop_sends_reset_again(make_sim_rig, mode, error):
    rig = make_sim_rig()
    rig.connect()
    rig.command("stop_sync")
    rig.wait(lambda s: not s["busy"] and s["controller_id"] is None)
    rig.controller.update(mode=mode, error_status=error)
    rig.wait(
        lambda s: s["feedback_fresh"] and s["robot_mode"] == mode and s["robot_error"] == error
    )
    rig.state.command({"action": "stop"}, "browser-b")
    rig.wait(lambda s: not s["busy"] and s["last_command"]["id"].endswith(":3"))
    snapshot = rig.snapshot()
    assert snapshot["locked"] and snapshot["syncing"]
    assert rig.controller.sent().count("ResetRobot()") == 2
    assert "DisableRobot()" not in rig.controller.sent()
    if mode == 7:
        # The controller stops the moving arm, so this stop is confirmed.
        assert snapshot["last_command"]["result"] == "stopped"
        assert snapshot["robot_mode"] == 5 and not snapshot["stop_unconfirmed"]
    else:
        assert snapshot["last_command"]["result"] == "failed"
        assert snapshot["stop_unconfirmed"]
        assert "Clear alarm" in snapshot["message"]


def test_stop_and_disable_after_failed_ones_reach_the_controller(make_sim_rig):
    rig = make_sim_rig()
    rig.connect()
    rig.wait(lambda s: s["feedback_fresh"] and s["robot_mode"] == 5)
    rig.controller.rejecting = True
    rig.command("stop")
    rig.wait(lambda s: not s["busy"] and s["stop_unconfirmed"])
    rig.controller.rejecting = False
    # The arm still moves after the failed stop. STOP ALL and labctl stop use state.stop().
    rig.controller.update(mode=7)
    rig.wait(lambda s: s["robot_mode"] == 7)
    assert rig.state.stop("stop-all", 3)["stop"] == "unconfirmed"
    rig.wait(lambda s: not s["busy"] and s["robot_mode"] == 5)
    assert rig.controller.sent().count("ResetRobot()") == 2
    rig.controller.rejecting = True
    rig.command("disable")
    rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == "disable")
    rig.controller.rejecting = False
    rig.command("disable")
    rig.wait(lambda s: not s["busy"] and s["robot_mode"] == 4)
    snapshot = rig.snapshot()
    # An earlier unconfirmed stop keeps the lock until Recover.
    assert snapshot["locked"] and snapshot["stop_unconfirmed"] and snapshot["recoverable"]
    assert rig.controller.sent().count("DisableRobot()") == 2


def test_same_owner_start_sync_does_not_cancel_its_pending_disconnect(rig):
    state, feed, controls = rig
    connect(state)
    entered, release = threading.Event(), threading.Event()
    control = controls[0]
    original = control.stop

    def stop():
        entered.set()
        assert release.wait(1)
        return original()

    control.stop = stop
    try:
        state.command({"action": "stop_sync"}, "browser-a")
        assert entered.wait(1)
        state.command({"action": "start_sync"}, "browser-a")
        assert state.snapshot()["controller_id"] == "browser-a"
        release.set()
        wait_for(lambda: not state.snapshot()["busy"])
        assert state.snapshot()["controller_id"] is None
        assert state.snapshot()["syncing"] and state.snapshot()["locked"]
        feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
        wait_for(lambda: state.snapshot()["robot_mode"] == 4)
        state.command({"action": "disable"}, "browser-a")
        wait_for(lambda: not state.snapshot()["busy"] and not state.snapshot()["syncing"])
        assert not state.snapshot()["locked"]
    finally:
        release.set()


def test_disabled_disconnect_still_confirms_and_closes_feedback(make_sim_rig):
    rig = make_sim_rig()
    rig.controller.update(mode=4)
    rig.command("start_sync")
    rig.wait(lambda s: s["feedback_fresh"] and s["robot_mode"] == 4)
    rig.command("stop_sync")
    rig.wait(lambda s: not s["busy"] and not s["syncing"] and not s["locked"])
    snapshot = rig.snapshot()
    assert not snapshot["stop_unconfirmed"] and snapshot["controller_id"] is None
    assert snapshot["last_command"]["action"] == "stop_sync"
    assert snapshot["last_command"]["result"] == "ok"
    assert rig.controller.sent().count("DisableRobot()") == 1


@pytest.mark.parametrize("enabled", [False, True])
def test_disable_skips_rest_check_only_for_a_disabled_arm(make_sim_rig, monkeypatch, enabled):
    rig = make_sim_rig()
    rig.controller.update(mode=5 if enabled else 4)
    rig.command("start_sync")
    rig.wait(lambda s: s["feedback_fresh"] and s["robot_mode"] == (5 if enabled else 4))
    advance, angles, done = rig.controller.advance, itertools.count(step=0.5), threading.Event()

    def move_by_hand():
        # Every feedback sample moves J1, so no thread timing can show a still arm.
        if not done.is_set():
            rig.controller.update(joints_deg=(next(angles), 0.0, 0.0, 0.0))
        return advance()

    monkeypatch.setattr(rig.controller, "advance", move_by_hand)
    try:
        rig.command("disable")
        rig.wait(lambda s: not s["busy"] and (s["stop_unconfirmed"] or not s["locked"]), timeout=10)
    finally:
        done.set()
    # Joints that move while the arm is enabled still lock control.
    assert rig.snapshot()["stop_unconfirmed"] is enabled
    assert rig.snapshot()["locked"] is enabled


def test_pending_disconnect_keeps_feedback_until_old_motion_worker_drains(rig):
    state, feed, controls = rig
    connect(state)
    control = controls[0]
    control.release_move.clear()
    execute(state)
    assert control.move_entered.wait(1)
    state.command({"action": "stop_sync"}, "browser-a")
    wait_for(lambda: state.snapshot()["controller_id"] is None)
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    wait_for(lambda: state.snapshot()["robot_mode"] == 4)
    state.command({"action": "disable"}, "browser-b")
    wait_for(lambda: "stationary" in control.calls)
    assert state.snapshot()["syncing"] and state.snapshot()["locked"]
    assert state._ownership.held and len(controls) == 1
    control.release_move.set()
    wait_for(lambda: not state.snapshot()["locked"] and not state.snapshot()["syncing"])
    assert len(controls) == 2 and not state.snapshot()["stop_unconfirmed"]


def test_stale_disabled_feedback_cannot_unlock_disconnect(rig):
    state, feed, controls = rig
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    connect(state)
    with state._lock:
        state._received -= 1
        state.command({"action": "stop_sync"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    assert controls[0].calls == ["stop"]
    assert state.snapshot()["locked"]


def test_failed_disconnect_stops_pose_queries_and_preserves_feedback_and_safety_lock(rig):
    state, feed, controls = rig
    control = controls[0]
    control.read_pose = Mock(wraps=control.read_pose)
    connect(state)
    wait_for(lambda: control.read_pose.call_count > 0)
    control.stop_ok = False
    state.command({"action": "stop_sync"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    queries_after_failure = control.read_pose.call_count
    feed.sample = Feedback((2, 3, 4, 5), 4, 0, False)
    wait_for(lambda: state.snapshot()["joints"] == [2, 3, 4, 5])
    time.sleep(0.2)
    assert control.read_pose.call_count == queries_after_failure
    assert state.snapshot()["feedback_fresh"]
    assert state.snapshot()["locked"]
    assert "unconfirmed" in state.snapshot()["message"]
    state.command({"action": "disable"}, "browser-b")
    wait_for(lambda: not state.snapshot()["busy"])
    assert control.calls == ["stop", "disable"]
    assert state.snapshot()["locked"]
    assert state.snapshot()["syncing"]
    assert len(controls) == 1
    with pytest.raises(RuntimeError, match="locked"):
        state.command({"action": "enable"}, "browser-a")


def test_confirmed_stop_suspends_pose_queries_until_disable_recovers(rig):
    state, feed, controls = rig
    control = controls[0]
    control.read_pose = Mock(wraps=control.read_pose)
    connect(state)
    wait_for(lambda: control.read_pose.call_count > 0)
    with state._lock:
        state._request_stop(reason="Robot operation failed")
    wait_for(lambda: not state.snapshot()["busy"])
    queries_after_stop = control.read_pose.call_count
    time.sleep(0.2)
    assert control.read_pose.call_count == queries_after_stop
    assert state.snapshot()["feedback_fresh"]
    assert state.snapshot()["locked"]
    state.command({"action": "disable"}, "browser-a")
    wait_for(lambda: not state.snapshot()["locked"])
    assert controls[-1].pose_entered.wait(1)


def test_stop_of_an_idle_enabled_robot_confirms_without_the_lock(rig):
    state, _, controls = rig
    connect(state)
    assert state.stop("orchestrator", wait_s=2)["stop"] == "confirmed"
    assert "stop" in controls[0].calls
    snapshot = state.snapshot()
    assert not snapshot["locked"] and not snapshot["busy"]
    assert snapshot["controller_id"] == "browser-a"
    execute(state)
    wait_for(lambda: any(call[0] == "linear" for call in controls[-1].calls))
    assert controls[-1] is not controls[0]


def test_failed_reconnect_does_not_claim_browser_lease(rig):
    state, feed, controls = rig
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    connect(state)
    feed.read.clear()
    time.sleep(0.03)
    state.command({"action": "stop_sync"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    with pytest.raises(RuntimeError, match="reader is stopping"):
        state.command({"action": "start_sync"}, "browser-b")
    assert state.snapshot()["controller_id"] is None
    feed.read.set()
    state._reader.join(1)
    state.command({"action": "start_sync"}, "browser-b")
    assert state.snapshot()["controller_id"] == "browser-b"


def test_repeated_stop_requests_share_one_worker(rig):
    state, feed, controls = rig
    connect(state)
    release = threading.Event()
    started = threading.Event()

    def stop():
        started.set()
        assert release.wait(2)
        return {"ok": True}

    controls[0].stop = stop
    try:
        state.command({"action": "stop"}, "browser-a")
        assert started.wait(1)
        for _ in range(20):
            state.command({"action": "stop"}, "browser-b")
        assert state._safety_workers == 1
        assert len(state._safety_threads) == 1
    finally:
        release.set()


def alarm_rig(rig):
    """Connect, then let the controller raise alarm 72 so the panel locks."""
    state, feed, controls = rig
    connect(state)
    feed.sample = Feedback((1, 2, 3, 4), 9, 0, True)
    wait_for(lambda: state.snapshot()["locked"] and not state.snapshot()["busy"])
    assert "stop" in controls[0].calls
    return state, feed, controls


def test_alarm_ids_are_shown_with_names_and_cleared_with_the_alarm(rig):
    state, feed, controls = alarm_rig(rig)
    wait_for(lambda: state.snapshot()["alarms"])
    assert state.snapshot()["alarms"] == [
        {
            "id": 72,
            "source": "controller",
            "description": "Parallelogram positive limit",
            "solution": "Reverse jog out of limit",
        }
    ]
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    wait_for(lambda: state.snapshot()["alarms"] is None)


def test_clear_alarm_keeps_the_lock_while_the_alarm_remains(rig):
    state, feed, controls = alarm_rig(rig)
    state.command({"action": "clear_alarm"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    snapshot = state.snapshot()
    assert "clear_alarms" in controls[0].calls
    assert snapshot["locked"]
    assert snapshot["message"] == (
        "The alarm remains: 72 Parallelogram positive limit (Reverse jog out of limit)."
    )
    assert len(controls) == 1


def test_clear_alarm_confirms_disable_and_rest_before_unlocking(rig):
    state, feed, controls = alarm_rig(rig)
    controls[0].stop_ok = False
    controls[0].alarm_ids = ((), (), (), (), (), ())

    def cleared():
        feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)

    controls[0].on_clear = cleared
    state.command({"action": "clear_alarm"}, "browser-a")
    wait_for(lambda: not state.snapshot()["locked"])
    recovery = controls[1]
    assert recovery.calls[:3] == ["send_stop", "disable", "stationary"]
    assert not state.snapshot()["stop_unconfirmed"]
    assert state.snapshot()["alarms"] is None


def test_stop_failure_during_alarm_recovery_keeps_the_lock(rig):
    state, feed, controls = alarm_rig(rig)
    controls[0].alarm_ids = ((), (), (), (), (), ())
    controls[0].on_clear = lambda: setattr(feed, "sample", Feedback((1, 2, 3, 4), 4, 0, False))
    original_factory = state._control_factory

    def factory(*args, **kwargs):
        control = original_factory(*args, **kwargs)
        control.release_disable.clear()
        control.stop_ok = False
        return control

    state._control_factory = factory
    state.command({"action": "clear_alarm"}, "browser-a")
    wait_for(lambda: len(controls) == 2 and "disable" in controls[1].calls)
    state.command({"action": "stop"}, "browser-a")
    wait_for(lambda: controls[1].stop_entered.is_set())
    wait_for(lambda: state.snapshot()["stop_unconfirmed"] and not state._safety_workers)
    controls[1].release_disable.set()
    wait_for(lambda: not state.snapshot()["busy"])
    assert state.snapshot()["locked"] and state.snapshot()["stop_unconfirmed"]


def test_clear_alarm_requires_an_alarm_and_the_controlling_browser(rig):
    state, feed, controls = rig
    connect(state)
    with pytest.raises(RuntimeError, match="no alarm"):
        state.command({"action": "clear_alarm"}, "browser-a")
    feed.sample = Feedback((1, 2, 3, 4), 9, 0, True)
    wait_for(lambda: state.snapshot()["locked"] and not state.snapshot()["busy"])
    with pytest.raises(PermissionError):
        state.command({"action": "clear_alarm"}, "browser-b")
    assert "clear_alarms" not in controls[0].calls


def latched_alarm_rig(rig):
    """The alarm makes the controller refuse the stop, so the panel latches."""
    state, feed, controls = rig
    connect(state)
    controls[0].stop_ok = False
    feed.sample = Feedback((1, 2, 3, 4), 9, 0, True)
    wait_for(lambda: state.snapshot()["stop_unconfirmed"] and not state.snapshot()["busy"])
    return state, feed, controls


def test_recover_confirms_rest_after_the_alarm_cleared_elsewhere(rig):
    state, feed, controls = latched_alarm_rig(rig)
    assert not state.snapshot()["recoverable"]
    # Collision Resume on the arm clears the alarm outside the panel.
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    wait_for(lambda: state.snapshot()["recoverable"])
    state.command({"action": "clear_alarm"}, "browser-a")
    wait_for(lambda: not state.snapshot()["locked"])
    assert "clear_alarms" not in controls[0].calls
    assert controls[1].calls[:3] == ["send_stop", "disable", "stationary"]
    snapshot = state.snapshot()
    assert not snapshot["stop_unconfirmed"] and not snapshot["recoverable"]


def test_a_stop_that_failed_without_an_alarm_warns_and_recovers(rig):
    state, feed, controls = rig
    connect(state)
    controls[0].stop_ok = False
    state.command({"action": "stop"}, "browser-a")
    wait_for(lambda: state.snapshot()["stop_unconfirmed"] and not state.snapshot()["busy"])
    snapshot = state.snapshot()
    assert snapshot["locked"] and snapshot["recoverable"]
    assert snapshot["message"].startswith("Warning: robot stop or disable is unconfirmed")
    assert "click Recover" in snapshot["message"]
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    state.command({"action": "clear_alarm"}, "browser-a")
    wait_for(lambda: not state.snapshot()["locked"])
    assert "clear_alarms" not in controls[0].calls
    assert controls[1].calls[:3] == ["send_stop", "disable", "stationary"]
    assert not state.snapshot()["stop_unconfirmed"]


def test_a_later_confirmed_stop_does_not_hide_the_unconfirmed_one(rig):
    state, feed, controls = latched_alarm_rig(rig)
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    wait_for(lambda: state.snapshot()["robot_mode"] == 4)
    controls[0].stop_ok = True
    state.command({"action": "stop"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    snapshot = state.snapshot()
    assert snapshot["stop_unconfirmed"] and snapshot["locked"]
    assert snapshot["message"] == (
        "Control stays locked: an earlier stop or disable is unconfirmed. "
        "Check the robot, then click Recover."
    )


def panel_log(caplog):
    return [record.getMessage() for record in caplog.records if record.name == "mg400.web_control"]


def test_an_unconfirmed_stop_logs_its_reason_and_the_lock(rig, caplog):
    caplog.set_level(logging.INFO, logger="mg400.web_control")
    state, feed, controls = rig
    connect(state)
    controls[0].stop_ok = False
    state.command({"action": "stop"}, "browser-a")
    wait_for(lambda: state.snapshot()["stop_unconfirmed"] and not state.snapshot()["busy"])
    # A later message must not erase the reason from the log.
    state.command({"action": "stop"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    log = panel_log(caplog)
    assert "Robot mode 5, error=False" in log
    assert "Control locked." in log
    assert "Stop or disable unconfirmed." in log
    assert any(line.startswith("Warning: robot stop or disable is unconfirmed:") for line in log)
    assert log.index("Control locked.") < log.index("Stop or disable unconfirmed.")


def test_alarms_and_mode_changes_are_logged_once(rig, caplog):
    caplog.set_level(logging.INFO, logger="mg400.web_control")
    state, feed, controls = alarm_rig(rig)
    wait_for(lambda: state.snapshot()["alarms"])
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    wait_for(lambda: state.snapshot()["alarms"] is None)
    log = panel_log(caplog)
    assert log.count("Robot mode 9, error=True") == 1
    assert log.count("Controller alarms: 72 Parallelogram positive limit") == 1
    assert log.count("Controller alarms cleared.") == 1


def test_contract_description_lists_the_commands_and_parameters(rig):
    state, _, _ = rig
    value = state.describe()
    assert value["service"] == "robot" and value["contract"] == 1
    assert value["demo"] is False
    assert value["lease_seconds"] == 3
    commands = value["commands"]
    # Take and release control are the lease routes, not commands.
    assert set(commands) == {
        "enable",
        "disable",
        "stop",
        "home",
        "execute",
        "vacuum",
        "keyboard",
        "keys",
        "clear_alarm",
    }
    assert {name for name, spec in commands.items() if spec["any_client"]} == {"stop", "disable"}
    assert commands["keyboard"]["ui_only"] is True
    assert commands["keys"]["ui_only"] is True
    target = commands["execute"]["params"]["properties"]["targets"]
    assert target["required"] == ["x", "y", "z", "r"]
    assert set(target["properties"]) == {"x", "y", "z", "r"}
    assert state.snapshot()["last_command"] is None


@pytest.mark.parametrize("action", ["start_sync", "stop_sync"])
def test_contract_commands_cannot_take_or_release_control(rig, action):
    state, _, _ = rig
    with pytest.raises(ValueError, match="api/heartbeat"):
        state.submit({"action": action}, "browser-a")
    assert state.snapshot()["controller_id"] is None


def test_contract_events_preserve_existing_journal_lines_once(rig, caplog):
    state, _, _ = rig
    caplog.set_level(logging.INFO, logger="mg400.web_control")
    assert state.events.since(0) == {
        "events": [],
        "next": 0,
        "instance": state.snapshot()["instance"],
        "oldest": 1,
        "gap": False,
        "gap_reason": None,
        "restarted": False,
    }
    with state._lock:
        state._message = "fixture state message"
        state._message = "fixture state message"
        state._locked = True
        state._fault = True
        state._kb_reason = "fixture close reason"
        state._alarms = [{"id": 72, "description": "fixture alarm"}]
    replay = state.events.since(0)
    assert [entry["message"] for entry in replay["events"]] == panel_log(caplog)
    assert replay["next"] == 5
    assert all(entry["instance"] == state.snapshot()["instance"] for entry in replay["events"])
    assert [entry["seq"] for entry in state.events.since(2)["events"]] == [3, 4, 5]
    assert panel_log(caplog).count("fixture state message") == 1
    assert all(entry["fields"] == {} for entry in replay["events"])


def test_last_command_waits_for_execution_and_is_not_hidden_by_newer_rejection(rig):
    state, _, controls = rig
    connect(state)
    previous = state.snapshot()["last_command"]
    assert previous["action"] == "start_sync" and previous["result"] == "ok"
    controls[0].release_move.clear()
    try:
        execute(state)
        assert controls[0].move_entered.wait(1)
        assert state.snapshot()["last_command"] == previous
        with pytest.raises(PermissionError):
            state.command({"action": "enable"}, "browser-b")
        rejected = state.snapshot()["last_command"]
        assert rejected["action"] == "enable" and rejected["result"] == "rejected"
        assert rejected["client"] == "browser-b"
    finally:
        controls[0].release_move.set()
    wait_for(lambda: not state.snapshot()["busy"])
    completed = state.snapshot()["last_command"]
    assert completed["action"] == "execute" and completed["result"] == "ok"
    assert completed["client"] == "browser-a"
    assert completed["id"] != previous["id"]
    assert completed["finished_at"] >= rejected["finished_at"]
    completed["result"] = "changed"
    assert state.snapshot()["last_command"]["result"] == "ok"


def test_late_canceled_worker_cannot_replace_newer_completed_stop(rig):
    state, _, controls = rig
    connect(state)
    controls[0].release_move.clear()
    try:
        execute(state)
        assert controls[0].move_entered.wait(1)
        reply = state.stop("browser-b", wait_s=1)
        assert reply["stop"] == "confirmed"
        stopped = reply["state"]["last_command"]
        assert stopped["action"] == "stop" and stopped["result"] == "stopped"
        assert stopped["client"] == "browser-b"
    finally:
        controls[0].release_move.set()
    wait_for(lambda: not state.snapshot()["busy"])
    assert state.snapshot()["last_command"] == stopped
    assert state.snapshot()["locked"]


def test_last_command_records_worker_rejection_and_unknown_failure(rig):
    state, _, controls = rig
    connect(state)
    controls[0].failure = TargetRejectedError("target rejected")
    execute(state)
    wait_for(lambda: not state.snapshot()["busy"])
    assert state.snapshot()["last_command"]["result"] == "rejected"
    assert not state.snapshot()["locked"]
    controls[0].failure = ValueError("unknown operation outcome")
    execute(state)
    wait_for(lambda: not state.snapshot()["busy"])
    result = state.snapshot()["last_command"]
    assert result["action"] == "execute" and result["result"] == "failed"
    assert "unknown operation outcome" in result["message"]
    assert state.snapshot()["locked"]


def test_contract_stop_reports_pending_then_confirmed_without_taking_control(rig):
    state, _, controls = rig
    connect(state)
    started, finish = threading.Event(), threading.Event()

    def delayed_stop():
        started.set()
        assert finish.wait(2)
        return {"ok": True}

    controls[0].stop = delayed_stop
    try:
        before = time.monotonic()
        result = state.stop("browser-b", wait_s=0.02)
        assert time.monotonic() - before < 0.5
        assert started.is_set() and result["stop"] == "pending"
        assert result["state"]["controller_id"] == "browser-a"
        waiting = []
        waiter = threading.Thread(target=lambda: waiting.append(state.stop("browser-c", wait_s=1)))
        waiter.start()
        finish.set()
        waiter.join(2)
        assert not waiter.is_alive()
        assert waiting[0]["stop"] == "confirmed"
    finally:
        finish.set()


def test_contract_stop_preserves_unconfirmed_verdict_after_later_success(rig):
    state, _, controls = rig
    connect(state)
    controls[0].stop_ok = False
    assert state.stop("browser-b", wait_s=1)["stop"] == "unconfirmed"
    wait_for(lambda: not state.snapshot()["busy"])
    controls[0].stop_ok = True
    result = state.stop("browser-c", wait_s=1)
    assert result["stop"] == "unconfirmed"
    assert result["state"]["stop_unconfirmed"] and result["state"]["locked"]


@pytest.mark.parametrize(
    "value", [-1, 15.01, 10**1000, float("nan"), float("inf"), True, "1", None]
)
def test_contract_stop_rejects_invalid_wait_before_any_stop(rig, value):
    state, _, controls = rig
    with pytest.raises(ValueError):
        state.stop("browser-a", value)
    assert controls[0].calls == []
    assert state.snapshot()["last_command"] is None


@pytest.fixture
def speed_rig(monkeypatch, request):
    block_network(monkeypatch)
    max_speed, max_acceleration = getattr(request, "param", (20, 5))
    feed = Feed()

    class SpeedControl(PanelControl):
        def move_linear(self, target, **options):
            self.calls.append(("linear", target, options))
            self._move()

    state = RobotPanelState(
        "robot.test",
        max_speed_l=max_speed,
        max_acc_l=max_acceleration,
        connection_factory=feed,
        control_factory=SpeedControl,
    )
    try:
        yield state, feed, state._control
    finally:
        state._control.release_move.set()
        state._control.release_pose.set()
        feed.read.set()
        state.close()


@pytest.mark.parametrize(
    "speed_rig,speed,acceleration",
    [((20, 5), 20, 5), ((20, 5), 3, 3), ((100, 100), 100, 100), ((1, 1), 1, 1)],
    indirect=["speed_rig"],
)
def test_execute_applies_speed_and_acceleration_caps_without_global_speed_changes(
    speed_rig, speed, acceleration
):
    state, _, control = speed_rig
    connect(state)
    state.command(
        {"action": "execute", "targets": {"x": 250, "y": 0, "z": 30, "r": 0}, "speed": speed},
        "browser-a",
    )
    wait_for(lambda: not state.snapshot()["busy"])
    assert control.calls == [
        ("linear", (250, 0, 30, 0), {"speed": speed, "acceleration": acceleration})
    ]
    assert state.snapshot()["last_command"]["result"] == "ok"
    assert not state.snapshot()["locked"]


def test_raised_caps_keep_omitted_execute_speed_and_home_calls_unchanged(speed_rig):
    state, _, control = speed_rig
    connect(state)
    execute(state)
    wait_for(lambda: not state.snapshot()["busy"])
    assert control.calls == [("linear", (250, 0, 30, 0), {})]
    state.command({"action": "home"}, "browser-a")
    wait_for(lambda: not state.snapshot()["busy"])
    assert control.calls[-1] == ("joint", (0, 0, 0, 0))


@pytest.mark.parametrize(
    "speed", [True, False, None, "1", 1.0, 0, -1, 21, 100, 10**400, float("nan"), float("inf")]
)
def test_execute_rejects_invalid_or_above_cap_speed_before_worker(speed_rig, speed):
    state, _, control = speed_rig
    connect(state)
    with pytest.raises(ValueError, match="integer between 1 and 20"):
        state.command(
            {"action": "execute", "targets": {"x": 250, "y": 0, "z": 30, "r": 0}, "speed": speed},
            "browser-a",
        )
    assert control.calls == []
    assert state._job is None and not state.snapshot()["busy"]
    assert state.snapshot()["last_command"]["result"] == "rejected"
    assert not state.snapshot()["locked"]


def test_default_cap_refuses_speed_above_one_and_ignores_request_cap_override(rig):
    state, _, controls = rig
    connect(state)
    for extra in ({"speed": 2}, {"speed": 1, "max_speed_l": 100}, {"speed": 1, "acceleration": 1}):
        with pytest.raises(ValueError):
            state.command(
                {"action": "execute", "targets": {"x": 250, "y": 0, "z": 30, "r": 0}, **extra},
                "browser-a",
            )
    assert controls[0].calls == []


def test_describe_reports_the_configured_speed_cap_and_optional_default(speed_rig):
    state, _, _ = speed_rig
    params = state.describe()["commands"]["execute"]["params"]
    assert params["required"] == ["targets"]
    assert params["properties"]["speed"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 20,
        "default": 1,
    }
    assert (
        state.describe()["commands"]["keyboard"]["params"]["properties"]["speed"]["maximum"] == 100
    )


@pytest.mark.parametrize("parameter", ["max_speed_l", "max_acc_l"])
@pytest.mark.parametrize("value", [True, None, "1", 1.0, 0, 101, 10**400, float("nan")])
def test_invalid_caps_fail_before_controller_or_thread_creation(monkeypatch, parameter, value):
    block_network(monkeypatch)
    factory = Mock(side_effect=AssertionError("Invalid cap must not construct a controller"))
    start = Mock(side_effect=AssertionError("Invalid cap must not start a worker"))
    monkeypatch.setattr(threading.Thread, "start", start)
    with pytest.raises(ValueError, match=parameter):
        RobotPanelState("robot.test", control_factory=factory, **{parameter: value})
    factory.assert_not_called()
    start.assert_not_called()


TCP_HINT = "The controller is probably not in TCP/IP mode."


def test_rejected_commands_while_disabled_at_rest_point_to_tcp_mode(make_sim_rig):
    rig = make_sim_rig()
    rig.controller.update(mode=4)
    rig.controller.rejecting = True
    rig.command("start_sync")
    # The first pose query fails with -1, and the stop that follows fails with -1 too.
    rig.wait(lambda s: s["stop_unconfirmed"] and not s["busy"] and TCP_HINT in s["message"])
    rig.command("disable")
    rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == "disable")
    snapshot = rig.snapshot()
    assert TCP_HINT in snapshot["message"]
    assert "sudo labctl mode --switch-to-tcp" in snapshot["message"]
    assert "physical emergency stop" not in snapshot["message"]
    # A rejected stop is never a confirmed stop.
    assert snapshot["locked"] and snapshot["stop_unconfirmed"]
    # The failed disable sends ResetRobot() again as its fallback stop.
    assert rig.controller.sent() == [
        "GetPose(0,0)",
        "ResetRobot()",
        "DisableRobot()",
        "ResetRobot()",
    ]


def test_an_earlier_rejection_does_not_point_to_tcp_mode(make_sim_rig):
    rig = make_sim_rig()
    rig.controller.update(mode=4)
    rig.controller.rejecting = True
    rig.command("start_sync")
    rig.wait(lambda s: s["stop_unconfirmed"] and not s["busy"] and TCP_HINT in s["message"])
    # The controller accepts commands again, for example after an alarm cleared.
    rig.controller.rejecting = False
    rig.command("stop")
    rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == "stop")
    snapshot = rig.snapshot()
    assert TCP_HINT not in snapshot["message"]
    assert "click Recover" in snapshot["message"]
    assert snapshot["locked"] and snapshot["stop_unconfirmed"]
    assert rig.controller.sent()[-1] == "ResetRobot()"


def test_rejected_commands_while_enabled_still_require_the_physical_stop(make_sim_rig):
    rig = make_sim_rig()
    rig.controller.rejecting = True
    rig.command("start_sync")
    rig.wait(lambda s: s["stop_unconfirmed"] and not s["busy"])
    rig.command("disable")
    rig.wait(lambda s: not s["busy"] and s["last_command"]["action"] == "disable")
    snapshot = rig.snapshot()
    assert "use the physical emergency stop" in snapshot["message"]
    assert "TCP/IP" not in snapshot["message"]
    assert snapshot["locked"] and snapshot["stop_unconfirmed"]


def test_a_lock_is_a_warning_and_an_unlock_and_messages_are_info():
    class Holder:
        locked = RobotPanelState._locked
        message = RobotPanelState._message

        def __init__(self):
            self.events = Mock()

    holder = Holder()
    holder.locked = False
    holder.message = ""
    holder.locked = True
    holder.locked = False
    holder.message = "Robot disable and rest are confirmed."
    assert [call.args for call in holder.events.add.call_args_list] == [
        ("warning", "Control locked."),
        ("info", "Control unlocked."),
        ("info", "Robot disable and rest are confirmed."),
    ]


def test_feedback_reader_reconnects_and_recover_unlocks_without_a_restart(
    make_sim_rig, monkeypatch
):
    monkeypatch.setattr(RobotPanelState, "RECONNECT_SECONDS", 0.05)
    rig = make_sim_rig()
    rig.connect()
    original = rig._feed.read_latest
    failures = []

    def lost_once():
        if not failures:
            failures.append(1)
            raise ConnectionError("Offline fixture feedback lost")
        return original()

    monkeypatch.setattr(rig._feed, "read_latest", lost_once)
    # The lost connection latches an unconfirmed stop, even after feedback returns.
    rig.wait(lambda s: s["stop_unconfirmed"] and s["locked"] and not s["busy"])
    rig.wait(lambda s: s["feedback_fresh"] and s["recoverable"])
    assert rig.snapshot()["syncing"]
    assert not rig.state._feedback_failed
    rig.command("clear_alarm")
    rig.wait(lambda s: not s["busy"] and not s["locked"] and not s["stop_unconfirmed"])
    snapshot = rig.snapshot()
    assert snapshot["robot_mode"] == 4 and snapshot["feedback_fresh"]
    # Later stops confirm on the reconnected feedback.
    rig.command("stop")
    rig.wait(lambda s: not s["busy"] and s["locked"])
    assert not rig.snapshot()["stop_unconfirmed"]


def test_contract_lease_expiry_disconnects_like_stop_sync(rig):
    state, feed, controls = rig
    feed.sample = Feedback((1, 2, 3, 4), 4, 0, False)
    state.acquire("agent-a")
    wait_for(lambda: state.snapshot()["connected"])
    with state._lock:
        state._heartbeat -= 4
    with pytest.raises(RuntimeError, match="Acquire"):
        state.renew("agent-a")
    wait_for(lambda: not state.snapshot()["syncing"])
    snapshot = state.snapshot()
    assert snapshot["lease"] == {"holder": None, "remaining_s": 0}
    assert not snapshot["locked"]
    assert controls[0].calls == ["disable"]


def test_contract_lease_expiry_of_an_enabled_arm_stops_and_locks(rig):
    state, feed, controls = rig
    state.acquire("agent-a")
    wait_for(lambda: state.snapshot()["connected"])
    with state._lock:
        state._heartbeat -= 4
    # The watchdog expires the lease without a request.
    wait_for(lambda: controls[0].stop_entered.is_set())
    snapshot = state.snapshot()
    assert snapshot["locked"] and snapshot["lease"]["holder"] is None
    # Feedback stays until an explicit disable, as after stop_sync.
    assert snapshot["syncing"]
