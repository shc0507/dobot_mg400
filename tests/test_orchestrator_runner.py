"""Fail-closed coordination with fake services and real private SQLite records."""

import copy
import json
import os
import stat
import threading
import time
from contextlib import contextmanager

import pytest

from orchestrator.clients import Borrowed, Clients
from orchestrator.recipe import validate
from orchestrator.runner import Revoked, Runner
from orchestrator.skills import Registry
from orchestrator.store import RunStore
from orchestrator.zones import ZonePlan


def until(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            pytest.fail("Timed out waiting for offline coordination")
        time.sleep(0.005)


class FakeService:
    timeout = 0.02

    def __init__(self, name="robot"):
        self.identity = "orch-test-unique"
        self.name = name
        self.events = []
        self.value = {
            "connected": True,
            "busy": False,
            "locked": False,
            "fault": None,
            "holder": self.identity,
        }
        if name == "robot":
            # The robot state also carries its own owner and feedback fields.
            self.value.update(
                mode="robot",
                instance="offline-robot-instance",
                controller_id=self.identity,
                syncing=True,
                feedback_fresh=True,
                robot_error=False,
                stop_unconfirmed=False,
            )
        self.stop_value = {"stop": "confirmed"}

    def describe(self):
        self.events.append("describe")
        return {"contract_version": 1}

    def acquire(self):
        self.events.append("acquire")

    def heartbeat(self):
        self.events.append("renew")

    def state(self):
        return copy.deepcopy(self.value)

    def owned(self, state):
        return state.get("holder") == self.identity

    def healthy(self, state):
        return state.get("connected") is True

    def command(self, action, **params):
        self.events.append(action)
        return {"ok": True}

    def run(self, action, *, timeout, **params):
        return self.command(action, **params)

    def stop(self):
        self.events.append("stop")
        return self.stop_value.copy()

    def release(self):
        self.events.append("release")

    def close(self):
        self.events.append("close")


def prepared(registry, names, *, timeout=1, on_fail="hold"):
    return validate(
        {
            "name": "offline safety",
            "version": 1,
            "params": {"chip_id": {"type": "string", "default": "chip-001"}},
            "steps": [
                {"skill": name, "params": {}, "timeout_s": timeout, "on_fail": on_fail}
                for name in names
            ],
        },
        registry,
    )


@contextmanager
def running(tmp_path, registry, names, services, *, gates=(), **kwargs):
    with RunStore(tmp_path / "runs") as store:
        runner = Runner(prepared(registry, names, **kwargs), registry, services, store)
        runner.start()
        try:
            yield runner, store
        finally:
            runner.abort()
            for gate in gates:
                gate.set()
            runner._thread.join(6)
            assert not runner._thread.is_alive(), runner.snapshot()


def settled(runner):
    until(lambda: runner.status == "held" and runner._settled)


def test_success_is_sequential_acquires_required_only_and_keeps_chip_identity(tmp_path):
    registry, service, unrelated = Registry(), FakeService(), FakeService("stage")

    def first(ctx):
        ctx.clients["robot"].command("first")
        ctx.store.event("measurement", {"value": 1})
        ctx.store.artifact("result.txt", b"result")

    def second(ctx):
        ctx.clients["robot"].command("second")

    registry.register("first", first, services=("robot",))
    registry.register("second", second, services=("robot",))
    with running(
        tmp_path, registry, ["first", "second"], {"robot": service, "stage": unrelated}
    ) as (
        runner,
        store,
    ):
        assert runner.wait() == "completed"
        assert unrelated.events == []
        assert service.events.count("acquire") == 1
        assert service.events.index("first") < service.events.index("second")
        assert service.events.index("second") < service.events.index("release")
        row = store.get(runner.run_id)
        assert [step["status"] for step in row["steps"]] == ["completed", "completed"]
        assert row["artifacts"][0]["chip_id"] == "chip-001"
        event = next(event for event in row["events"] if event["kind"] == "measurement")
        assert event["chip_id"] == "chip-001"


def lent(name="microscope"):
    service, returned = FakeService(name), []
    return service, Borrowed(service, lambda: returned.append(name)), returned


def test_successful_borrowed_run_sends_no_end_of_run_stop(tmp_path):
    # The console page keeps the devices as the run left them (focus zero, enabled arm).
    registry = Registry()
    service, borrowed, returned = lent()
    registry.register(
        "step", lambda ctx: ctx.clients["microscope"].command("move"), services=("microscope",)
    )
    with running(tmp_path, registry, ["step"], {"microscope": borrowed}) as (runner, store):
        assert runner.wait() == "completed"
        assert runner.wait_closed(3)
        assert "stop" not in service.events and "release" not in service.events
        assert returned == ["microscope"]
        assert runner.snapshot()["unconfirmed_services"] == []
        assert not [e for e in store.get(runner.run_id)["events"] if e["kind"] == "stop"]


def test_owned_successful_run_still_stops_every_service(tmp_path):
    registry, service = Registry(), FakeService("microscope")
    registry.register("step", lambda ctx: None, services=("microscope",))
    with running(tmp_path, registry, ["step"], {"microscope": service}) as (runner, _):
        assert runner.wait() == "completed"
        assert runner.wait_closed(3)
        assert "stop" in service.events and service.events[-2:] == ["release", "close"]


def test_failed_borrowed_run_still_stops_the_lent_devices(tmp_path):
    registry = Registry()
    service, borrowed, returned = lent()

    def fail(ctx):
        raise RuntimeError("step failed")

    registry.register("step", fail, services=("microscope",))
    with running(tmp_path, registry, ["step"], {"microscope": borrowed}, on_fail="abort") as (
        runner,
        _,
    ):
        until(lambda: runner.status == "aborted")
        assert runner.wait_closed(3)
        assert "stop" in service.events and "release" not in service.events
        assert returned == ["microscope"]


def test_aborted_borrowed_run_still_stops_the_lent_devices(tmp_path):
    registry, entered = Registry(), threading.Event()
    service, borrowed, returned = lent()
    finish = threading.Event()

    def step(ctx):
        entered.set()
        finish.wait()

    registry.register("step", step, services=("microscope",))
    with running(tmp_path, registry, ["step"], {"microscope": borrowed}, gates=(finish,)) as (
        runner,
        _,
    ):
        assert entered.wait(1)
        runner.abort()
        finish.set()
        until(lambda: runner.status == "aborted")
        assert runner.wait_closed(3)
        assert "stop" in service.events and returned == ["microscope"]


def test_resume_requires_manual_completion_and_fresh_stop_after_repair(tmp_path):
    registry, service = Registry(), FakeService()
    service.stop_value = {"stop": "unconfirmed"}
    calls = []

    def failed(ctx):
        calls.append("failed")
        raise RuntimeError("manual repair required")

    def after(ctx):
        calls.append("after")

    registry.register("failed", failed, services=("robot",))
    registry.register("after", after, services=("robot",))
    with running(tmp_path, registry, ["failed", "after"], {"robot": service}) as (runner, store):
        settled(runner)
        assert calls == ["failed"] and "release" not in service.events
        with pytest.raises(ValueError):
            runner.resume(note="I inspected it")
        with pytest.raises(ValueError):
            runner.resume(manually_completed=True, note=" ")
        with pytest.raises(RuntimeError, match="confirmed stop"):
            runner.resume(manually_completed=True, note="manual repair completed")
        before = service.events.count("stop")
        service.stop_value = {"stop": "confirmed"}
        runner.resume(manually_completed=True, note="failed operation completed manually")
        until(lambda: runner.status == "completed")
        assert service.events.count("stop") > before
        assert calls == ["failed", "after"]
        row = store.get(runner.run_id)
        assert row["steps"][0]["status"] == "manually_completed"
        resolution = next(e for e in row["events"] if e["kind"] == "manual-resolution")
        assert json.loads(resolution["data_json"])["note"] == "failed operation completed manually"


@pytest.mark.parametrize(
    "change",
    [
        lambda state: state.pop("busy"),
        lambda state: state.update(busy=None),
        lambda state: state.update(locked=0),
        lambda state: state.pop("robot_error"),
        lambda state: state.update(fault="unknown outcome"),
        lambda state: state.update(holder="other"),
        lambda state: state.update(instance="replacement"),
        lambda state: state.update(stop_unconfirmed=True),
    ],
)
def test_resume_refuses_missing_or_unsafe_state(tmp_path, change):
    registry, service = Registry(), FakeService()

    def failed(ctx):
        raise RuntimeError("failed")

    registry.register("failed", failed, services=("robot",))
    with running(tmp_path, registry, ["failed"], {"robot": service}) as (runner, store):
        settled(runner)
        change(service.value)
        with pytest.raises(RuntimeError, match="manual recovery"):
            runner.resume(manually_completed=True, note="manual completion declared")
        assert runner.status == "held" and "release" not in service.events


def test_timeout_revokes_late_client_and_store_calls_before_release(tmp_path):
    registry, service = Registry(), FakeService()
    entered, finish = threading.Event(), threading.Event()
    rejected = []

    def blocked(ctx):
        entered.set()
        finish.wait()
        for operation in (
            lambda: ctx.clients["robot"].command("late-motion"),
            lambda: ctx.store.event("late-event", {}),
            lambda: ctx.store.artifact("late.txt", b"late"),
            lambda: ctx.store.sample("chip-001", {}),
        ):
            try:
                operation()
            except Revoked:
                rejected.append(True)

    registry.register("blocked", blocked, services=("robot",))
    with running(
        tmp_path, registry, ["blocked"], {"robot": service}, timeout=0.04, gates=(finish,)
    ) as (runner, store):
        assert entered.wait(1)
        assert runner.wait() == "held"
        runner.abort()
        assert runner.status not in {"completed", "aborted"}
        assert "release" not in service.events
        finish.set()
        until(lambda: runner.status == "aborted")
        assert len(rejected) == 4 and "late-motion" not in service.events
        assert store.get(runner.run_id)["artifacts"] == []
        assert service.events[-2:] == ["release", "close"]


@pytest.mark.parametrize("skill_returns", [False, True])
def test_inflight_helper_drains_and_is_stopped_before_any_next_step(tmp_path, skill_returns):
    registry, service = Registry(), FakeService()
    entered, finish = threading.Event(), threading.Event()
    helpers = []

    def slow_command(action, **params):
        entered.set()
        finish.wait()
        service.events.append("late-write")

    service.command = slow_command

    def recovery_stop(expected_instance):
        assert finish.is_set()
        assert expected_instance == service.value["instance"]
        service.events.append("recovery-stop")
        return service.stop_value.copy()

    service.recovery_stop = recovery_stop

    def helper(ctx):
        try:
            ctx.clients["robot"].command("write")
        except Revoked:
            pass

    def first(ctx):
        if skill_returns:
            worker = threading.Thread(target=helper, args=(ctx,))
            helpers.append(worker)
            worker.start()
            assert entered.wait(1)
        else:
            helper(ctx)

    def next_step(ctx):
        service.events.append("next-step")

    registry.register("first", first, services=("robot",))
    registry.register("next", next_step, services=("robot",))
    # The step deadline starts before the skill thread runs. It must outlast
    # thread startup on a loaded runner so that the command reaches the service.
    with running(
        tmp_path, registry, ["first", "next"], {"robot": service}, timeout=0.5, gates=(finish,)
    ) as (runner, store):
        assert entered.wait(1)
        assert runner.wait() == "held"
        with pytest.raises(RuntimeError, match="finish before recovery"):
            runner.resume(manually_completed=True, note="not yet safe")
        assert "recovery-stop" not in service.events
        assert "next-step" not in service.events and "release" not in service.events
        finish.set()
        for worker in helpers:
            worker.join(1)
        settled(runner)
        # A held run keeps renewing its lease after the final stop.
        before_recovery = [event for event in tuple(service.events) if event != "renew"]
        assert before_recovery.index("late-write") < len(before_recovery) - 1
        assert before_recovery[-1] == "stop"
        assert "next-step" not in before_recovery and "release" not in before_recovery
        runner.resume(manually_completed=True, note="late operation inspected and completed")
        until(lambda: runner.status == "completed")
        assert (
            service.events.index("late-write")
            < service.events.index("recovery-stop")
            < service.events.index("next-step")
        )
        assert service.events.count("recovery-stop") == 1


def test_hung_stop_does_not_block_another_services_final_stop(tmp_path):
    registry, a, b = Registry(), FakeService("a"), FakeService("b")
    finish_stop, finish_write, entered = threading.Event(), threading.Event(), threading.Event()

    def stop_a():
        a.events.append("stop")
        finish_stop.wait()
        return {"stop": "confirmed"}

    def late_write(action, **params):
        entered.set()
        finish_write.wait()
        b.events.append("late-write")

    a.stop, b.command = stop_a, late_write

    def blocked(ctx):
        ctx.clients["b"].command("write")

    registry.register("blocked", blocked, services=("a", "b"))
    with running(
        tmp_path,
        registry,
        ["blocked"],
        {"a": a, "b": b},
        # The step deadline starts before the skill thread runs. It must outlast
        # thread startup on a loaded runner so that the skill reaches the write.
        timeout=0.5,
        gates=(finish_stop, finish_write),
    ) as (runner, store):
        assert entered.wait(1)
        assert runner.wait() == "held"
        finish_write.set()
        until(lambda: "late-write" in b.events and b.events[-1] == "stop")
        assert not finish_stop.is_set()
        assert "release" not in a.events and "release" not in b.events
        runner.abort()
        finish_stop.set()
        until(lambda: runner.status == "aborted")


@pytest.mark.parametrize("failure_method", ["event", "status", "step"])
def test_audit_failure_never_releases_under_a_live_worker(tmp_path, monkeypatch, failure_method):
    registry, service = Registry(), FakeService()
    entered, finish = threading.Event(), threading.Event()

    def blocked(ctx):
        entered.set()
        finish.wait()
        service.events.append("worker-drained")

    registry.register("blocked", blocked, services=("robot",))
    with running(
        tmp_path, registry, ["blocked"], {"robot": service}, timeout=0.1, gates=(finish,)
    ) as (runner, store):
        assert entered.wait(1)

        def full(*args, **kwargs):
            raise OSError("audit disk full")

        monkeypatch.setattr(store, failure_method, full)
        until(lambda: runner.persistence_error is not None)
        assert runner.snapshot()["persistence_error"] == "audit disk full"
        assert "release" not in service.events and runner.status != "aborted"
        finish.set()
        until(lambda: runner.status == "aborted")
        assert service.events.index("worker-drained") < service.events.index("release")
        assert "stop" in service.events[service.events.index("worker-drained") + 1 :]


def test_completion_audit_failure_cannot_report_success(tmp_path, monkeypatch):
    registry, service = Registry(), FakeService()
    entered, finish = threading.Event(), threading.Event()

    def step(ctx):
        entered.set()
        finish.wait()

    registry.register("step", step, services=("robot",))
    with running(tmp_path, registry, ["step"], {"robot": service}, gates=(finish,)) as (
        runner,
        store,
    ):
        assert entered.wait(1)
        original = store.status

        def status(run_id, value, detail=""):
            if value == "completed":
                raise OSError("completion record failed")
            return original(run_id, value, detail)

        monkeypatch.setattr(store, "status", status)
        finish.set()
        until(lambda: runner.status == "aborted")
        assert runner.snapshot()["persistence_error"] == "completion record failed"


def test_abort_reports_unconfirmed_stop_even_with_prior_step_and_audit_errors(
    tmp_path, monkeypatch
):
    registry, service = Registry(), FakeService()

    def fail(ctx):
        raise RuntimeError("initial step error")

    service.stop_value = {"stop": "pending"}
    service.value.update(locked=True, fault="unknown outcome")
    registry.register("fail", fail, services=("robot",))
    with running(tmp_path, registry, ["fail"], {"robot": service}) as (runner, store):
        settled(runner)
        monkeypatch.setattr(store, "event", lambda *a, **k: (_ for _ in ()).throw(OSError("full")))
        runner.abort()
        until(lambda: runner.status == "aborted")
        snapshot = runner.snapshot()
        assert snapshot["unconfirmed_services"] == ["robot"]
        assert snapshot["stops"]["robot"]["stop"] == "pending"
        assert snapshot["persistence_error"] == "full" and "release" in service.events
        assert service.value["locked"] is True and service.value["fault"] == "unknown outcome"
        with pytest.raises(RuntimeError, match="held run"):
            runner.resume(manually_completed=True, note="cannot resume abort")


@pytest.mark.parametrize("method", ["run", "command"])
@pytest.mark.parametrize("action", ["start_sync", "stop_sync", "clear_alarm", "disable"])
def test_skills_cannot_change_ownership_or_clear_manual_recovery_locks(tmp_path, method, action):
    registry, service = Registry(), FakeService()

    def unsafe(ctx):
        getattr(ctx.clients["robot"], method)(action)

    registry.register("unsafe", unsafe, services=("robot",))
    with running(tmp_path, registry, ["unsafe"], {"robot": service}) as (runner, store):
        settled(runner)
        assert action not in service.events
        assert "Skills cannot change ownership" in runner.snapshot()["detail"]


def test_abort_before_start_cannot_acquire_or_run_a_skill_and_recipe_is_snapshotted(tmp_path):
    registry, service, calls = Registry(), FakeService(), []

    def step(ctx):
        calls.append(True)

    registry.register("step", step, services=("robot",))
    recipe = prepared(registry, ["step"])
    with RunStore(tmp_path / "runs") as store:
        runner = Runner(recipe, registry, {"robot": service}, store)
        recipe.params["chip_id"] = "changed-after-validation"
        assert runner.recipe.params["chip_id"] == "chip-001"
        runner.abort()
        runner.start()
        assert runner.wait() == "aborted"
        runner._thread.join(1)
        assert not calls and "acquire" not in service.events


@pytest.mark.parametrize("failure", ["construct", "start"])
def test_one_stop_thread_failure_does_not_skip_other_services(monkeypatch, failure):
    services = {name: FakeService(name) for name in ("a", "b")}
    pool = Clients(services)
    pool.acquired = ["a", "b"]
    original = threading.Thread

    def thread(*args, **kwargs):
        if kwargs.get("name") == "orch-stop-a":
            if failure == "construct":
                raise RuntimeError("cannot construct thread")
            worker = original(*args, **kwargs)
            worker.start = lambda: (_ for _ in ()).throw(RuntimeError("cannot start thread"))
            return worker
        return original(*args, **kwargs)

    monkeypatch.setattr(threading, "Thread", thread)
    round_id = pool.stop_all()
    assert pool.round_done(round_id)
    assert pool.stop_snapshot()["a"]["stop"] == "unconfirmed"
    assert pool.stop_snapshot()["b"]["stop"] == "confirmed"
    assert services["b"].events == ["stop"]


def test_abort_between_steps_cannot_publish_fresh_authority(tmp_path, monkeypatch):
    registry, service, calls = Registry(), FakeService(), []
    at_next, release_next = threading.Event(), threading.Event()

    def first(ctx):
        calls.append("first")

    def second(ctx):
        ctx.clients["robot"].command("forbidden-after-abort")
        calls.append("second")

    registry.register("first", first, services=("robot",))
    registry.register("second", second, services=("robot",))
    original = Runner._step

    def step(self, prepared_step):
        if prepared_step.skill == "second":
            at_next.set()
            release_next.wait()
        return original(self, prepared_step)

    monkeypatch.setattr(Runner, "_step", step)
    with running(
        tmp_path, registry, ["first", "second"], {"robot": service}, gates=(release_next,)
    ) as (runner, store):
        assert at_next.wait(1)
        runner.abort()
        release_next.set()
        until(lambda: runner.status == "aborted")
        assert calls == ["first"] and "forbidden-after-abort" not in service.events


def test_runner_thread_start_failure_is_terminal_and_never_acquires(tmp_path, monkeypatch):
    registry, service = Registry(), FakeService()

    def step(ctx):
        pytest.fail("Unstarted run dispatched a skill")

    registry.register("step", step, services=("robot",))
    with RunStore(tmp_path / "runs") as store:
        runner = Runner(prepared(registry, ["step"]), registry, {"robot": service}, store)

        def fail_start(worker):
            raise RuntimeError("thread resources exhausted")

        monkeypatch.setattr(threading.Thread, "start", fail_start)
        with pytest.raises(RuntimeError, match="resources exhausted"):
            runner.start()
        assert runner.status == "aborted" and service.events == ["close"]
        assert runner.wait_closed(0)
        with pytest.raises(RuntimeError, match="only once"):
            runner.start()


def test_stop_audit_failure_after_success_prevents_completed_verdict(tmp_path, monkeypatch):
    registry, service = Registry(), FakeService()
    entered, finish = threading.Event(), threading.Event()

    def step(ctx):
        entered.set()
        finish.wait()

    registry.register("step", step, services=("robot",))
    with running(tmp_path, registry, ["step"], {"robot": service}, gates=(finish,)) as (
        runner,
        store,
    ):
        assert entered.wait(1)
        original = store.event

        def event(run_id, kind, data, **kwargs):
            if kind == "stop":
                raise OSError("stop record failed")
            return original(run_id, kind, data, **kwargs)

        monkeypatch.setattr(store, "event", event)
        finish.set()
        until(lambda: runner.status == "aborted")
        assert runner.snapshot()["persistence_error"] == "stop record failed"
        assert service.events[-2:] == ["release", "close"]


def test_skill_thread_start_failure_records_failed_step_and_obeys_hold(tmp_path, monkeypatch):
    registry, service = Registry(), FakeService()

    def step(ctx):
        pytest.fail("Unstarted worker executed")

    registry.register("step", step, services=("robot",))
    original = threading.Thread.start

    def start(worker):
        if worker.name == "orch-skill":
            raise RuntimeError("skill thread resources exhausted")
        return original(worker)

    monkeypatch.setattr(threading.Thread, "start", start)
    with running(tmp_path, registry, ["step"], {"robot": service}) as (runner, store):
        settled(runner)
        row = store.get(runner.run_id)["steps"][0]
        assert row["status"] == "failed"
        assert row["error"] == "skill thread resources exhausted"
        assert "release" not in service.events


def test_known_lease_loss_between_steps_cannot_dispatch_motion(tmp_path, monkeypatch):
    registry, service, calls = Registry(), FakeService(), []
    at_next, release_next = threading.Event(), threading.Event()

    def first(ctx):
        calls.append("first")

    def second(ctx):
        calls.append("second")
        ctx.clients["robot"].command("motion-after-loss")

    registry.register("first", first, services=("robot",))
    registry.register("second", second, services=("robot",))
    original = Runner._step

    def step(self, prepared_step):
        if prepared_step.skill == "second":
            at_next.set()
            release_next.wait()
        return original(self, prepared_step)

    monkeypatch.setattr(Runner, "_step", step)
    with running(
        tmp_path, registry, ["first", "second"], {"robot": service}, gates=(release_next,)
    ) as (runner, store):
        assert at_next.wait(1)
        runner.clients._failed(RuntimeError("strict renewal failed"))
        release_next.set()
        settled(runner)
        assert calls == ["first"] and "motion-after-loss" not in service.events
        assert service.events.count("acquire") == 1
        with pytest.raises(RuntimeError, match="Lease failure cannot be resumed"):
            runner.resume(manually_completed=True, note="cannot repair ownership in this run")


def test_active_context_rejects_mutations_immediately_after_latched_lease_loss(tmp_path):
    registry, service = Registry(), FakeService()
    entered, act, inspected, finish = [threading.Event() for _ in range(4)]
    rejected = []

    def active(ctx):
        entered.set()
        act.wait()
        for operation in (
            lambda: ctx.clients["robot"].command("motion-after-loss"),
            lambda: ctx.store.event("event-after-loss", {}),
        ):
            try:
                operation()
            except Revoked:
                rejected.append(True)
        inspected.set()
        finish.wait()

    registry.register("active", active, services=("robot",))
    with running(tmp_path, registry, ["active"], {"robot": service}, gates=(act, finish)) as (
        runner,
        store,
    ):
        assert entered.wait(1)
        # Pause coordinator progress at its condition lock so this proves the
        # authority gate itself, before _hold has a chance to revoke the step.
        with runner._condition:
            runner.clients._failed(RuntimeError("strict renewal failed"))
            act.set()
            assert inspected.wait(1)
            assert rejected == [True, True]
            assert "motion-after-loss" not in service.events
        finish.set()
        settled(runner)
        assert not any(e["kind"] == "event-after-loss" for e in store.get(runner.run_id)["events"])


def test_public_hold_revokes_work_keeps_leases_and_resumes_only_after_manual_completion(tmp_path):
    registry, service = Registry(), FakeService()
    entered, finish = threading.Event(), threading.Event()
    rejected, calls = [], []

    def active(ctx):
        calls.append("active")
        entered.set()
        finish.wait()
        try:
            ctx.clients["robot"].command("late-motion")
        except Revoked:
            rejected.append(True)

    registry.register("active", active, services=("robot",))
    registry.register("next", lambda ctx: calls.append("next"))
    with running(tmp_path, registry, ["active", "next"], {"robot": service}, gates=(finish,)) as (
        runner,
        store,
    ):
        assert entered.wait(1)
        assert runner.hold("Operator requested inspection")
        assert runner.wait() == "held"
        report = runner.snapshot()
        assert report["draining"] and not report["settled"] and not report["closed"]
        with pytest.raises(RuntimeError, match="worker and final stop"):
            runner.resume(manually_completed=True, note="too early")
        finish.set()
        until(lambda: runner.snapshot()["settled"])
        assert rejected == [True] and "late-motion" not in service.events
        assert "release" not in service.events and not runner.wait_closed(0)
        runner.resume(
            manually_completed=True, note="The interrupted operation was completed manually"
        )
        assert runner.wait_closed(3)
        assert calls == ["active", "next"]
        assert store.get(runner.run_id)["steps"][0]["status"] == "manually_completed"


def foreign(command_id, client="dashboard-stop-x", action="stop", result="ok"):
    return {"id": command_id, "action": action, "client": client, "result": result}


def test_robot_stop_from_another_client_holds_the_run_before_the_next_move(tmp_path):
    registry, service = Registry(), FakeService()
    service.value["last_command"] = foreign("before-acquisition", client="dashboard-stop-old")
    waiting = threading.Event()

    def pause(ctx):
        waiting.set()
        ctx.sleep(5)

    registry.register("pause", pause)
    registry.register("move", lambda ctx: ctx.clients["robot"].run("move"), services=("robot",))
    with running(tmp_path, registry, ["pause", "move"], {"robot": service}, timeout=10) as (
        runner,
        store,
    ):
        assert waiting.wait(2)
        service.value["last_command"] = foreign("stop-all")
        assert runner.wait() == "held"
        assert "dashboard-stop-x" in runner.snapshot()["detail"]
        settled(runner)
        assert "move" not in service.events and "release" not in service.events
        # Resume accepts the stop that the person saw. Only a later stop holds again.
        runner.resume(manually_completed=True, note="Checked the bench after STOP ALL")
        assert runner.wait_closed(3) and runner.status == "completed"
        assert "move" in service.events
        assert store.get(runner.run_id)["steps"][0]["status"] == "manually_completed"


def test_robot_command_is_refused_after_a_stop_from_another_client(tmp_path):
    registry, service = Registry(), FakeService()

    def stopped_then_move(ctx):
        service.value["last_command"] = foreign("console-stop", client="console-stop-x")
        ctx.clients["robot"].run("move")

    registry.register("step", stopped_then_move, services=("robot",))
    with running(tmp_path, registry, ["step"], {"robot": service}, on_fail="abort") as (
        runner,
        _store,
    ):
        assert runner.wait() == "held"
        assert "console-stop-x" in runner.snapshot()["detail"]
        assert "move" not in service.events


@pytest.mark.parametrize(
    "last",
    [
        foreign("before-acquisition", client="dashboard-stop-old"),
        foreign("own", client="orch-test-unique"),
        foreign("refused", result="rejected"),
        foreign("jog", action="execute"),
    ],
)
def test_accepted_own_refused_or_motion_commands_do_not_hold_the_run(tmp_path, last):
    registry, service = Registry(), FakeService()
    service.value["last_command"] = foreign("before-acquisition", client="dashboard-stop-old")

    def step(ctx):
        service.value["last_command"] = last
        ctx.clients["robot"].run("move")

    registry.register("step", step, services=("robot",))
    with running(tmp_path, registry, ["step"], {"robot": service}) as (runner, _store):
        assert runner.wait() == "completed"
        assert "move" in service.events


@pytest.mark.parametrize("operation", ["hold", "shutdown"])
def test_public_request_before_start_fences_acquisition(tmp_path, operation):
    registry, service = Registry(), FakeService()
    registry.register("never", lambda ctx: pytest.fail("held run executed"), services=("robot",))
    with RunStore(tmp_path / "runs") as store:
        runner = Runner(prepared(registry, ["never"]), registry, {"robot": service}, store)
        getattr(runner, operation)("Stop before acquisition")
        if operation == "hold":
            runner.start()
            assert runner.wait() == "held"
            until(lambda: runner.snapshot()["settled"])
            with pytest.raises(RuntimeError, match="Initial acquisition was interrupted"):
                runner.resume(manually_completed=True, note="No action was sent")
            runner.abort()
        assert runner.wait_closed(3)
        assert "acquire" not in service.events and "release" not in service.events
        assert runner.status == ("held" if operation == "shutdown" else "aborted")
        assert store.get(runner.run_id)["status"] == runner.status


def test_hold_during_partial_acquisition_drains_accepted_acquire_and_blocks_remaining(tmp_path):
    registry, first, second = Registry(), FakeService("stage"), FakeService("thermal")
    entered, finish = threading.Event(), threading.Event()

    def acquire():
        first.events.append("acquire")
        entered.set()
        finish.wait()

    first.acquire = acquire
    registry.register(
        "never", lambda ctx: pytest.fail("held run executed"), services=("stage", "thermal")
    )
    with running(
        tmp_path, registry, ["never"], {"stage": first, "thermal": second}, gates=(finish,)
    ) as (runner, store):
        assert entered.wait(1)
        runner.hold("Stop acquisition")
        assert not runner.wait_closed(0.01)
        finish.set()
        until(lambda: runner.snapshot()["settled"])
        assert runner.status == "held" and "acquire" not in second.events
        with pytest.raises(RuntimeError, match="Initial acquisition was interrupted"):
            runner.resume(manually_completed=True, note="No recipe step was started")
        assert first.events.count("acquire") == 1
        runner.shutdown("Service stopping")
        assert runner.wait_closed(3)
        assert "stop" in first.events and first.events[-2:] == ["release", "close"]
        assert runner.status == "held"


def test_hold_between_steps_cannot_publish_new_authority(tmp_path, monkeypatch):
    registry, service, calls = Registry(), FakeService(), []
    arrived, finish = threading.Event(), threading.Event()
    registry.register("first", lambda ctx: calls.append("first"), services=("robot",))
    registry.register("second", lambda ctx: calls.append("second"), services=("robot",))
    original = Runner._step

    def fenced(self, step):
        if step.skill == "second":
            arrived.set()
            finish.wait()
        return original(self, step)

    monkeypatch.setattr(Runner, "_step", fenced)
    with running(tmp_path, registry, ["first", "second"], {"robot": service}, gates=(finish,)) as (
        runner,
        store,
    ):
        assert arrived.wait(1)
        runner.hold("Hold between steps")
        finish.set()
        until(lambda: runner.snapshot()["settled"])
        assert calls == ["first"] and runner.status == "held"
        assert store.get(runner.run_id)["steps"][1]["status"] == "pending"
        runner.resume(manually_completed=True, note="Inspected; the next step never started")
        assert runner.wait_closed(3)
        assert calls == ["first", "second"]
        assert store.get(runner.run_id)["steps"][1]["status"] == "completed"


def test_shutdown_waits_for_late_write_and_close_then_preserves_held(tmp_path):
    registry, service = Registry(), FakeService()
    entered, write_done, closing, close_done = [threading.Event() for _ in range(4)]

    def command(action, **params):
        entered.set()
        write_done.wait()
        service.events.append("accepted-write")

    def close():
        closing.set()
        close_done.wait()
        service.events.append("close")

    service.command, service.close = command, close
    registry.register(
        "write", lambda ctx: ctx.clients["robot"].command("write"), services=("robot",)
    )
    with running(
        tmp_path, registry, ["write"], {"robot": service}, gates=(write_done, close_done)
    ) as (runner, store):
        assert entered.wait(1)
        assert runner.shutdown("SIGTERM")
        assert runner.wait() == "held"
        assert runner.snapshot()["shutdown"] and not runner.wait_closed(0.01)
        assert "release" not in service.events
        write_done.set()
        assert closing.wait(2)
        assert not runner.wait_closed(0.01)
        assert runner.snapshot()["draining"]
        close_done.set()
        assert runner.wait_closed(2)
        assert runner.status == store.get(runner.run_id)["status"] == "held"
        assert service.events.index("accepted-write") < len(service.events) - 3
        assert service.events[-3:] == ["stop", "release", "close"]
        assert not runner.abort() and not runner.hold("too late")
        with pytest.raises(RuntimeError, match="Only a held run"):
            runner.resume(manually_completed=True, note="Closed run must not restart")


def test_shutdown_preserves_unconfirmed_stops_and_audit_failure_while_draining(
    tmp_path, monkeypatch
):
    registry, service = Registry(), FakeService()
    entered, finish = threading.Event(), threading.Event()
    service.stop_value = {"stop": "unconfirmed"}

    def work(ctx):
        entered.set()
        finish.wait()

    registry.register("work", work, services=("robot",))
    with running(tmp_path, registry, ["work"], {"robot": service}, gates=(finish,)) as (
        runner,
        store,
    ):
        assert entered.wait(1)
        runner.shutdown("Service stopping")
        until(lambda: runner.status == "held")
        monkeypatch.setattr(
            store, "event", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full"))
        )
        assert not runner.wait_closed(0.01) and "release" not in service.events
        finish.set()
        assert runner.wait_closed(3)
        report = runner.snapshot()
        assert report["status"] == "held" and report["persistence_error"] == "disk full"
        assert report["unconfirmed_services"] == ["robot"]
        assert report["stops"]["robot"]["stop"] == "unconfirmed"


def test_new_hold_during_resume_prevents_advancing(tmp_path):
    registry, service = Registry(), FakeService()
    calls = []
    registry.register(
        "fail", lambda ctx: (_ for _ in ()).throw(RuntimeError("failed")), services=("robot",)
    )
    registry.register("later", lambda ctx: calls.append("later"))
    with running(tmp_path, registry, ["fail", "later"], {"robot": service}) as (runner, store):
        settled(runner)
        stop = service.stop

        def held_again():
            runner.hold("Another stop request")
            return stop()

        service.stop = held_again
        with pytest.raises(RuntimeError, match="stopped again"):
            runner.resume(manually_completed=True, note="Manually resolved")
        service.stop = stop
        assert calls == [] and runner.status == "held"


@contextmanager
def terminal_zone_run(tmp_path, *, ending="abort"):
    registry, service = Registry(), FakeService()

    def work(ctx):
        if ending != "complete":
            raise RuntimeError("Manual recovery required")

    registry.register("work", work, services=("robot",))
    recipe = validate(
        {
            "name": "Terminal claim",
            "version": 1,
            "params": {},
            "steps": [{"skill": "work", "params": {}, "timeout_s": 2, "zone": "tray"}],
        },
        registry,
    )
    directory = tmp_path / "zones"
    directory.mkdir(mode=0o750)
    plan = ZonePlan(
        {"tray": {"owner": "robot", "conditions": ()}},
        ("robot",),
        directory / "occupancy.json",
        "c" * 64,
    )
    with RunStore(tmp_path / "runs") as store:
        runner = Runner(recipe, registry, {"robot": service}, store, zone_plan=plan).start()
        try:
            if ending != "complete":
                until(lambda: runner.snapshot()["settled"])
                if ending == "shutdown":
                    runner.shutdown("Service stopping")
                else:
                    runner.abort()
            assert runner.wait_closed(3)
            assert runner.snapshot()["zones"]["tray"]["status"] == "unknown"
            yield runner, service, store
        finally:
            runner.abort()
            assert runner.wait_closed(3)


@contextmanager
def owned_recovery_pool():
    service = FakeService()
    service.identity = "fresh-recovery-transaction"
    service.value["holder"] = service.identity
    pool = Clients({"robot": service})
    pool.acquire(("robot",), cancelled=threading.Event())
    pool.stop_all()
    try:
        yield pool, service
    finally:
        pool.stop_all()
        while pool.release() is False:
            time.sleep(0.01)


@pytest.mark.parametrize("ending", ["abort", "shutdown", "complete"])
def test_terminal_recovery_uses_original_provenance_without_reacquiring_or_rewriting_status(
    tmp_path, ending
):
    with (
        terminal_zone_run(tmp_path, ending=ending) as (runner, old, store),
        owned_recovery_pool() as (pool, new),
    ):
        status = runner.status
        old_events, new_events = list(old.events), list(new.events)
        with pytest.raises(ValueError, match="physical clearance"):
            runner.recover_terminal(
                pool, physically_clear=False, note="Inspected", cancelled=threading.Event()
            )
        report = runner.recover_terminal(
            pool,
            physically_clear=True,
            note="Every retained zone is physically clear",
            cancelled=threading.Event(),
        )
        assert report["zones"] == {} and report["closed"]
        assert runner.status == store.get(runner.run_id)["status"] == status
        assert old.events == old_events
        assert new.events.count("acquire") == new_events.count("acquire")
        assert "release" not in new.events and "close" not in new.events
        assert any(
            e["kind"] == "zone-physical-clearance" for e in store.get(runner.run_id)["events"]
        )


@pytest.mark.parametrize("boundary", ["cancel", "lease"])
def test_terminal_recovery_refuses_late_publication_after_new_transaction_loss(
    tmp_path, monkeypatch, boundary
):
    with terminal_zone_run(tmp_path) as (runner, old, store), owned_recovery_pool() as (pool, new):
        cancelled = threading.Event()
        original = os.fsync

        def fsync(fd):
            original(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                with pool.lifecycle_lock:
                    if boundary == "cancel":
                        cancelled.set()
                    else:
                        pool._failed(RuntimeError("Recovery lease expired"))

        monkeypatch.setattr(os, "fsync", fsync)
        with pytest.raises(RuntimeError, match="lost permission"):
            runner.recover_terminal(
                pool, physically_clear=True, note="Checked physical clearance", cancelled=cancelled
            )
        assert "tray" in runner.snapshot()["zones"]
        assert runner.status == store.get(runner.run_id)["status"] == "aborted"


def test_terminal_recovery_rejects_old_identity_and_missing_ownership(tmp_path):
    with terminal_zone_run(tmp_path) as (runner, old, store), owned_recovery_pool() as (pool, new):
        new.identity = old.identity
        with pytest.raises(ValueError, match="new transaction identity"):
            runner.recover_terminal(
                pool, physically_clear=True, note="Checked", cancelled=threading.Event()
            )
        new.identity = "fresh-recovery-transaction"
        new.value["holder"] = "other-owner"
        with pytest.raises(RuntimeError, match="manual recovery"):
            runner.recover_terminal(
                pool, physically_clear=True, note="Checked", cancelled=threading.Event()
            )
        assert "tray" in runner.snapshot()["zones"]


@pytest.mark.parametrize("boundary", ["queued", "reconciling"])
def test_cancelled_resume_cannot_start_after_a_new_stop_request(tmp_path, boundary):
    registry, service = Registry(), FakeService()
    calls = []

    def failed(ctx):
        raise RuntimeError("Manual intervention required")

    registry.register("failed", failed, services=("robot",))
    registry.register("later", lambda ctx: calls.append("later"))
    with running(tmp_path, registry, ["failed", "later"], {"robot": service}) as (runner, store):
        until(lambda: runner.snapshot()["settled"])
        cancelled = threading.Event()
        original = service.stop
        if boundary == "queued":
            assert runner.cancel_resume(cancelled, "Lease expired before resume worker ran")
        else:

            def stop():
                runner.cancel_resume(cancelled, "Stop during resume reconciliation")
                return original()

            service.stop = stop
        with pytest.raises(RuntimeError, match="cancelled|stopped again"):
            runner.resume(
                manually_completed=True,
                note="The interrupted step was completed manually",
                cancelled=cancelled,
            )
        service.stop = original
        assert calls == [] and runner.status == "held"
        assert cancelled.is_set() and not runner.wait_closed(0)
        assert store.get(runner.run_id)["steps"][0]["status"] == "failed"


def test_shutdown_stops_other_services_while_one_stop_is_blocked(tmp_path):
    registry, first, second = Registry(), FakeService("stage"), FakeService("thermal")
    entered, skill_done, stop_entered, stop_done = [threading.Event() for _ in range(4)]

    def step(ctx):
        entered.set()
        skill_done.wait()

    def blocked_stop():
        first.events.append("stop")
        stop_entered.set()
        stop_done.wait()
        return {"stop": "confirmed"}

    first.stop = blocked_stop
    registry.register("step", step, services=("stage", "thermal"))
    with running(
        tmp_path,
        registry,
        ["step"],
        {"stage": first, "thermal": second},
        gates=(skill_done, stop_done),
    ) as (runner, store):
        assert entered.wait(1)
        runner.shutdown("Service stopping")
        assert stop_entered.wait(1)
        until(lambda: "stop" in second.events)
        assert not runner.wait_closed(0.01)
        assert "release" not in first.events + second.events
        skill_done.set()
        assert not runner.wait_closed(0.01)
        stop_done.set()
        assert runner.wait_closed(3)
        assert runner.status == "held"
        assert first.events[-2:] == second.events[-2:] == ["release", "close"]


def test_terminal_recovery_cannot_run_concurrently_or_release_pool(tmp_path):
    with terminal_zone_run(tmp_path) as (runner, old, store), owned_recovery_pool() as (pool, new):
        entered, finish = threading.Event(), threading.Event()
        errors = []
        original = new.stop

        def stop():
            entered.set()
            finish.wait()
            return original()

        new.stop = stop

        def recover():
            try:
                runner.recover_terminal(
                    pool,
                    physically_clear=True,
                    note="Physically clear",
                    cancelled=threading.Event(),
                )
            except Exception as error:
                errors.append(error)

        worker = threading.Thread(target=recover)
        worker.start()
        try:
            assert entered.wait(1)
            with pytest.raises(RuntimeError, match="finish cleanup"):
                runner.recover_terminal(
                    pool,
                    physically_clear=True,
                    note="Second request",
                    cancelled=threading.Event(),
                )
            assert "release" not in new.events
            assert runner.status == "aborted" and not runner.snapshot()["settled"]
        finally:
            finish.set()
            worker.join(2)
        assert not worker.is_alive() and errors == []
        assert runner.snapshot()["zones"] == {}


def test_terminal_recovery_refreshes_unconfirmed_stop_after_manual_repair(tmp_path):
    with terminal_zone_run(tmp_path) as (runner, old, store), owned_recovery_pool() as (pool, new):
        new.stop_value = {"stop": "unconfirmed"}
        pool.stop_all()
        assert not pool.confirmed
        proofs = []

        def recovery_stop(instance):
            assert instance == new.value["instance"]
            proofs.append(instance)
            return {"stop": "confirmed", "proof": "verified-disabled-rest"}

        new.recovery_stop = recovery_stop
        report = runner.recover_terminal(
            pool,
            physically_clear=True,
            note="Manually disabled and verified all retained zones clear",
            cancelled=threading.Event(),
        )
        assert proofs and pool.confirmed and report["zones"] == {}
        assert runner.status == store.get(runner.run_id)["status"] == "aborted"
        assert new.events.count("acquire") == 1 and "release" not in new.events


@pytest.mark.parametrize("read_number", [1, 2])
def test_terminal_recovery_reports_post_publication_inspection_failure(
    tmp_path, monkeypatch, read_number
):
    with terminal_zone_run(tmp_path) as (runner, old, store), owned_recovery_pool() as (pool, new):
        original = runner.zones.snapshot
        reads = 0

        def failed_inspection():
            nonlocal reads
            reads += 1
            result = original()
            if not result and reads >= read_number:
                runner.zones.error = "Cannot inspect the published occupancy"
            return result

        monkeypatch.setattr(runner.zones, "snapshot", failed_inspection)
        with pytest.raises(RuntimeError, match="Zone recovery is incomplete"):
            runner.recover_terminal(
                pool,
                physically_clear=True,
                note="All retained zones checked",
                cancelled=threading.Event(),
            )
        assert runner.status == store.get(runner.run_id)["status"] == "aborted"
        assert runner.snapshot()["zone_error"] == "Cannot inspect the published occupancy"
