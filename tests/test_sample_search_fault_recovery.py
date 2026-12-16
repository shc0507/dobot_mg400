"""Automatic search clears only confirmed faults and retains recovery evidence."""

import copy
import threading
from types import SimpleNamespace

import pytest
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start, wait
from test_sample_search_settlement import Clock

from orchestrator.sample_search.acquisition import LiveAcquisition
from orchestrator.sample_search.scan_fault_statistics import FaultStatistics
from orchestrator.sample_search.scan_runtime import ScanRun
from orchestrator.transfer_motion import motors


def test_live_search_recovery_requires_reference_preservation():
    calls = []
    console = SimpleNamespace(command=lambda *args: calls.append(args))
    live = LiveAcquisition(SimpleNamespace(console=console))
    live.clear_stage_fault("page", "top")
    assert calls == [("stage", "page", "clear_fault", {"motor": "top", "preserve_reference": True})]


def install(scan, monkeypatch):
    manager, owner, adapter, reference = scan
    clock = Clock()
    manager.clock = clock
    manager.readiness_sleep = clock.sleep
    original = adapter.stage
    h = SimpleNamespace(
        manager=manager,
        owner=owner,
        adapter=adapter,
        reference=reference,
        clock=clock,
        faults={},
        clears=[],
        reads=[],
        read_hook=None,
        clear_hook=None,
    )

    def stage():
        value = original()
        value.update(seq=len(h.reads) + 1, sampled_at=clock())
        for axis in value["motors"]:
            axis.update(
                calibration="done",
                fault=h.faults.get(axis["id"], "none"),
                telemetry_age_ms=0,
                limit_telemetry_age_ms=0,
            )
        if h.read_hook:
            h.read_hook(value)
        h.reads.append(copy.deepcopy(value))
        return value

    def clear(page, motor):
        h.clears.append((page, motor, clock()))
        adapter.epoch += 1
        h.faults[motor] = "none"
        receipt = {
            "outcome": "accepted",
            "command_id": f"clear-{len(h.clears)}",
            "instance": "stage-a",
            "client": page,
        }
        adapter.stage_last = {
            "id": receipt["command_id"],
            "client": page,
            "action": "clear_fault",
            "result": "ok",
        }
        if h.clear_hook:
            h.clear_hook(receipt)
        return receipt

    monkeypatch.setattr(adapter, "stage", stage)
    monkeypatch.setattr(adapter, "clear_stage_fault", clear, raising=False)
    return h


@pytest.fixture
def recovery(scan, monkeypatch):
    h = install(scan, monkeypatch)

    def launch(page, run, *, resume, token):
        h.manager.current = run
        h.job = {
            "page": page,
            "run": run,
            "token": h.owner._token(page),
            "cancel": threading.Event(),
            "pause": threading.Event(),
            "segment_start": h.clock(),
            "moving": False,
        }

    monkeypatch.setattr(h.manager, "_launch", launch)
    start(scan, initial_autofocus=False)
    h.runtime = ScanRun(h.manager, h.job)
    h.recovery = h.runtime.readiness.faults
    h.run = h.runtime.run
    return h


@pytest.mark.parametrize("motor", ["top", "bottom", "insert"])
@pytest.mark.parametrize("code", ["direction", "stall", "tracking", "timeout", "encoder"])
def test_native_fault_recovers_with_settled_feedback_and_exact_receipt(recovery, motor, code):
    h = recovery
    h.faults[motor] = code
    h.adapter.stage_last = {
        "id": "move-1",
        "client": "page",
        "action": "move_to_position_guarded",
        "result": "failed",
    }
    operation = {"id": "operation-1", "stop_epoch": 0}
    receipt = {"command_id": "move-1", "client": "page", "instance": "stage-a"}
    after = h.recovery.recover(h.adapter.stage(), receipt=receipt, operation=operation)
    assert motors(after)[motor]["fault"] == "none"
    assert h.clears == [("page", motor, h.clears[0][2])]
    assert h.clears[0][2] >= 0.5
    assert h.run["context"]["stage"] == ["stage-a", 1, 1]
    assert operation["stop_epoch"] == 1
    assert h.adapter.moves == h.adapter.commands == h.adapter.stops == []
    stats = h.manager.state("page")["fault_statistics"]
    assert (stats["total"], stats["recovered"], stats["failed"]) == (1, 1, 0)
    assert stats["by_axis"][motor] == stats["by_code"][code] == 1
    assert stats["last"]["outcome"] == "recovered"
    assert h.run["fault_recovery"]["active"] is False
    assert {row["code"] for row in h.run["log"]} >= {
        "stage_fault_detected",
        "stage_fault_recovered",
    }


@pytest.mark.parametrize("change", ["stop", "reference", "limits", "insert", "control", "cancel"])
def test_context_changes_block_clear_without_commands(recovery, change):
    h = recovery
    h.faults["bottom"] = "direction"
    if change == "stop":
        h.adapter.epoch += 1
    elif change == "reference":
        h.adapter.revision += 1
    elif change == "limits":
        h.read_hook = lambda value: motors(value)["top"].update(upper_limit_rotations=80)
    elif change == "insert":
        h.adapter.position["insert"] += 0.2
    elif change == "control":
        h.adapter.control = False
    else:
        h.job["cancel"].set()
    with pytest.raises(ValueError):
        h.recovery.recover(h.adapter.stage())
    assert not h.clears
    assert h.run["context"]["stage"] == ["stage-a", 1, 0]
    assert h.manager.fault_statistics.snapshot()["failed"] == 1


@pytest.mark.parametrize("encoder", ["untrusted", "magnet", "offline"])
def test_untrusted_encoder_never_cleared(recovery, encoder):
    h = recovery
    h.faults["top"] = "encoder"
    h.read_hook = lambda value: motors(value)["top"].update(encoder=encoder)
    with pytest.raises(ValueError, match="trusted encoder"):
        h.recovery.recover(h.adapter.stage())
    assert not h.clears


@pytest.mark.parametrize(
    "field,value",
    [("id", "foreign"), ("client", "other-page"), ("result", "running"), ("action", "jog")],
)
def test_unconfirmed_failed_move_never_cleared(recovery, field, value):
    h = recovery
    h.faults["bottom"] = "tracking"
    h.adapter.stage_last = {
        "id": "move-1",
        "client": "page",
        "result": "failed",
        "action": "move_to_position_guarded",
        field: value,
    }
    with pytest.raises(ValueError, match="failed stage command was not confirmed"):
        h.recovery.recover(h.adapter.stage(), receipt={"command_id": "move-1", "client": "page"})
    assert not h.clears


@pytest.mark.parametrize(
    "change",
    [
        "extra_stop",
        "reference",
        "limits",
        "position",
        "foreign_id",
        "foreign_client",
        "wrong_action",
        "failed_result",
        "fault_remains",
    ],
)
def test_changed_or_unconfirmed_clear_does_not_advance_pinned_context(recovery, change):
    h = recovery
    h.faults["top"] = "direction"

    def changed(receipt):
        if change == "extra_stop":
            h.adapter.epoch += 1
        elif change == "reference":
            h.adapter.revision += 1
        elif change == "limits":
            h.read_hook = lambda value: motors(value)["insert"].update(upper_limit_rotations=80)
        elif change == "position":
            h.adapter.position["x"] += 0.2
        elif change == "fault_remains":
            h.faults["top"] = "direction"
        else:
            key, value = {
                "foreign_id": ("id", "other-command"),
                "foreign_client": ("client", "other-page"),
                "wrong_action": ("action", "jog"),
                "failed_result": ("result", "failed"),
            }[change]
            h.adapter.stage_last[key] = value

    h.clear_hook = changed
    with pytest.raises(ValueError):
        h.recovery.recover(h.adapter.stage())
    assert len(h.clears) == 1
    assert h.run["context"]["stage"] == ["stage-a", 1, 0]
    assert h.manager.fault_statistics.snapshot()["failed"] == 1
    assert not h.adapter.moves


def test_correct_clear_receipt_waits_for_fresh_telemetry(recovery):
    h = recovery
    h.faults["bottom"] = "direction"

    def delay(value):
        if h.clears and h.clock() < 1.2:
            motors(value)["bottom"]["telemetry_fresh"] = False

    h.read_hook = delay
    after = h.recovery.recover(h.adapter.stage())
    assert h.clock() >= 1.2
    assert after["stop_epoch"] == 1
    assert len(h.clears) == 1


@pytest.mark.parametrize("when", ["before_clear", "after_clear"])
def test_stale_telemetry_has_one_bounded_recovery_deadline(recovery, when):
    h = recovery
    h.faults["top"] = "direction"

    def stale(value):
        if when == "before_clear" or h.clears:
            motors(value)["top"]["telemetry_fresh"] = False

    h.read_hook = stale
    with pytest.raises(ValueError, match=r"10 (seconds|s\b)"):
        h.recovery.recover(h.adapter.stage())
    assert 10 <= h.clock() < 10.2
    assert len(h.clears) == (0 if when == "before_clear" else 1)
    assert h.run["context"]["stage"] == ["stage-a", 1, 0]


def test_read_failure_is_retried_without_resending_clear(recovery, monkeypatch):
    h = recovery
    h.faults["bottom"] = "direction"
    original = h.adapter.stage
    failures = []

    def stage():
        if h.clears and len(failures) < 3:
            failures.append(h.clock())
            raise OSError("temporary status read failure")
        return original()

    monkeypatch.setattr(h.adapter, "stage", stage)
    h.recovery.recover(h.adapter.stage())
    assert len(failures) == 3
    assert len(h.clears) == 1
    assert h.manager.fault_statistics.snapshot()["recovered"] == 1


def test_same_fault_poll_deduplicates_but_later_occurrence_counts(recovery):
    h = recovery
    h.faults["bottom"] = "direction"
    snapshot = h.adapter.stage()
    h.recovery.observe(snapshot)
    h.recovery.observe(snapshot)
    assert h.manager.fault_statistics.snapshot()["total"] == 1
    h.recovery.recover(snapshot)
    h.faults["bottom"] = "direction"
    h.recovery.recover(h.adapter.stage())
    stats = h.manager.fault_statistics.snapshot()
    assert (stats["total"], stats["recovered"], stats["failed"]) == (2, 2, 0)
    assert len(h.clears) == 2


def test_statistics_persist_and_reset_preserves_audit_and_budget(recovery):
    h = recovery
    h.faults["top"] = "stall"
    h.recovery.recover(h.adapter.stage())
    before = h.manager.fault_statistics.snapshot()
    assert FaultStatistics(h.manager.records.root).snapshot() == before
    evidence = copy.deepcopy(h.run["log"])
    budget = copy.deepcopy(h.run["fault_recovery_budget"])
    result = h.manager.reset_fault_statistics("page")
    assert result["fault_statistics"]["total"] == 0
    assert result["fault_statistics"]["last"] is None
    assert h.run["log"] == evidence
    assert h.run["fault_recovery_budget"] == budget
    assert len(h.clears) == 1
    assert FaultStatistics(h.manager.records.root).snapshot()["total"] == 0


def test_reset_during_pending_recovery_does_not_add_outcome_without_incident(recovery):
    h = recovery
    h.faults["top"] = "direction"
    h.recovery.observe(h.adapter.stage())
    h.manager.reset_fault_statistics("page")
    h.recovery.recover(h.adapter.stage())
    stats = h.manager.fault_statistics.snapshot()
    assert (stats["total"], stats["recovered"], stats["failed"]) == (0, 0, 0)
    assert any(row["code"] == "stage_fault_recovered" for row in h.run["log"])


def test_recovery_cap_cannot_be_reset_with_statistics(recovery):
    h = recovery
    for _ in range(10):
        h.faults["bottom"] = "direction"
        h.recovery.recover(h.adapter.stage())
        h.manager.reset_fault_statistics("page")
    h.faults["bottom"] = "direction"
    with pytest.raises(ValueError, match="10 clear attempts"):
        h.recovery.recover(h.adapter.stage())
    assert len(h.clears) == 10
    assert h.run["fault_recovery_budget"]["attempts"] == 10
    assert h.manager.fault_statistics.snapshot()["failed"] == 1


def test_full_scan_recovers_fault_at_capture_then_continues(scan, monkeypatch):
    h = install(scan, monkeypatch)
    triggered = []

    def inject(check):
        if not triggered:
            triggered.append(True)
            h.faults["bottom"] = "direction"

    h.adapter.capture_hook = inject
    run = wait(h.manager, start(scan, initial_autofocus=False))
    assert run["status"] == "completed", run
    assert run["reason"] == "no_scored_view"
    assert len(run["tiles"]) >= 1
    assert len(h.clears) == 1
    assert h.manager.fault_statistics.snapshot()["recovered"] == 1
    assert len(h.adapter.moves) >= 1


@pytest.mark.parametrize("delayed", [False, True])
def test_fault_after_known_move_completion_recovers_during_settlement(scan, monkeypatch, delayed):
    h = install(scan, monkeypatch)
    move = h.adapter.move
    fired = False
    reads = 0

    def moved(*args):
        nonlocal fired
        move(*args)
        if not fired and not delayed:
            fired = True
            h.faults["bottom"] = "direction"

    def reading(value):
        nonlocal fired, reads
        if delayed and (h.manager.active or {}).get("settling"):
            reads += 1
            if reads >= 3 and not fired:
                fired = True
                h.faults["bottom"] = "direction"
                next(axis for axis in value["motors"] if axis["id"] == "bottom")["fault"] = (
                    "direction"
                )

    monkeypatch.setattr(h.adapter, "move", moved)
    h.read_hook = reading
    run = wait(h.manager, start(scan, initial_autofocus=False))
    assert run["status"] == "completed", run["message"]
    assert len(h.clears) == 1
    assert h.manager.fault_statistics.snapshot()["recovered"] == 1
    assert run["grid"]["completed"] == run["grid"]["total"]


def test_repeated_reports_cannot_confirm_stopped_stage(recovery):
    h = recovery
    h.faults["bottom"] = "direction"
    h.read_hook = lambda value: value.update(seq=1)
    with pytest.raises(ValueError, match=r"10 (seconds|s\b)"):
        h.recovery.recover(h.adapter.stage())
    assert 10 <= h.clock() < 10.2
    assert not h.clears


def test_stop_during_settlement_prevents_fault_clear(recovery):
    h = recovery
    h.faults["bottom"] = "direction"

    def stop(value):
        if h.clock() >= 0.2:
            h.job["cancel"].set()

    h.read_hook = stop
    with pytest.raises(ValueError, match="cancelled"):
        h.recovery.recover(h.adapter.stage())
    assert h.clock() < 0.5
    assert not h.clears


@pytest.mark.parametrize("change", ["unknown", "missing_id", "foreign_instance"])
def test_uncertain_clear_receipt_is_not_retried(recovery, change):
    h = recovery
    h.faults["top"] = "tracking"

    def corrupt(receipt):
        if change == "unknown":
            receipt["outcome"] = "unknown"
        elif change == "missing_id":
            receipt.pop("command_id")
        else:
            receipt["instance"] = "stage-other"

    h.clear_hook = corrupt
    with pytest.raises(ValueError):
        h.recovery.recover(h.adapter.stage())
    assert len(h.clears) == 1
    assert h.run["context"]["stage"] == ["stage-a", 1, 0]


def test_bounded_log_keeps_recovery_evidence_and_independent_totals(recovery):
    from orchestrator.sample_search.scan_diagnostics import MAX_LOG_ENTRIES

    h = recovery
    entry = {"severity": "warning", "code": "old", "message": "Old warning", "details": {}}
    h.run["log"] = [copy.deepcopy(entry) for _ in range(MAX_LOG_ENTRIES)]
    h.faults["bottom"] = "direction"
    h.recovery.recover(h.adapter.stage())
    assert len(h.run["log"]) == MAX_LOG_ENTRIES
    assert h.run["log_dropped"] == 2
    assert [row["code"] for row in h.run["log"][-2:]] == [
        "stage_fault_detected",
        "stage_fault_recovered",
    ]
    assert h.manager.fault_statistics.snapshot()["total"] == 1


def test_disappearing_fault_is_recorded_as_unconfirmed_failure(recovery):
    h = recovery
    h.faults["bottom"] = "direction"
    h.recovery.observe(h.adapter.stage())
    h.faults["bottom"] = "none"
    h.recovery.observe(h.adapter.stage())
    stats = h.manager.fault_statistics.snapshot()
    assert (stats["total"], stats["recovered"], stats["failed"]) == (1, 0, 1)
    assert "disappeared" in h.run["log"][-1]["message"]
    assert not h.clears


@pytest.mark.parametrize("failed_motor", ["top", "bottom"])
def test_transfer_worker_uses_real_scan_recovery_and_retries_exact_target(
    recovery, monkeypatch, failed_motor
):
    from test_transfer_fault_recovery import FaultAdapter

    from orchestrator import transfer_retry
    from orchestrator.web.sample_transfer import SampleTransfer

    h = recovery
    native = FaultAdapter(failures=2, failed_motor=failed_motor)
    native.values = {
        motor: h.adapter.position[axis]
        for motor, axis in (("top", "x"), ("bottom", "y"), ("insert", "insert"))
    }
    native.reference = {"instance": "stage-a", "reference_revision": h.adapter.revision}
    native.epoch = h.adapter.epoch
    monkeypatch.setattr(native, "owns", lambda page: native.control and page == "page")
    monkeypatch.setattr(transfer_retry, "RETRY_DELAY", 0.001)
    original_stage, original_position = native.stage_state, native.position
    reports = []

    def stage_state(page):
        value = original_stage(page)
        value.update(seq=len(reports) + 1, sampled_at=h.clock())
        for axis in value["motors"]:
            axis.update(upper_limit_rotations=100, telemetry_age_ms=0, limit_telemetry_age_ms=0)
        reports.append(copy.deepcopy(value))
        return value

    def position(page, **params):
        receipt = original_position(page, **params)
        if receipt["outcome"] == "accepted":
            receipt["instance"] = native.reference["instance"]
        return receipt

    def clear(page, motor):
        h.clears.append((page, motor, h.clock()))
        native.epoch += 1
        native.overrides.pop(motor)
        native.reads_after_failure = 0
        native.last = {
            "id": f"verified-clear-{len(h.clears)}",
            "client": "console-stage",
            "action": "clear_fault",
            "result": "ok",
        }
        return {
            "outcome": "accepted",
            "command_id": native.last["id"],
            "client": native.last["client"],
            "instance": native.reference["instance"],
        }

    monkeypatch.setattr(native, "stage_state", stage_state)
    monkeypatch.setattr(native, "position", position)
    monkeypatch.setattr(h.adapter, "stage", lambda: stage_state("page"))
    monkeypatch.setattr(h.adapter, "clear_stage_fault", clear)
    target = {axis: h.adapter.position[axis] + 0.01 for axis in ("x", "y")}
    worker = SampleTransfer(SimpleNamespace(), native)
    h.job["moving"] = True
    worker.start_coordinates(
        "page",
        target,
        position_retries=10,
        retry_guard=lambda: h.runtime.readiness.stage_retry_guard(target),
        feedback_guard=h.runtime.readiness.stage_feedback_guard,
        fault_recovery=h.runtime.readiness.stage_fault_recovery,
    )
    assert worker.operation["done"].wait(5)
    result = worker.operation_state("page")
    assert result["status"] == "completed", result
    order = [call["motor"] for call in native.calls]
    assert order == (
        ["bottom", "top", "top", "top"]
        if failed_motor == "top"
        else ["bottom", "bottom", "bottom", "top"]
    )
    retried = [call for call in native.calls if call["motor"] == failed_motor]
    assert [call["stop_epoch"] for call in retried] == [0, 1, 2]
    assert {call["position"] for call in retried} == {target["x" if failed_motor == "top" else "y"]}
    assert len(h.clears) == 2
    assert native.recoveries == []  # The fake recovery callback was never used.
    assert h.run["context"]["stage"] == ["stage-a", 1, 2]
    stats = h.manager.fault_statistics.snapshot()
    assert (stats["total"], stats["recovered"], stats["failed"]) == (2, 2, 0)
    assert native.stops == 0
    assert [entry["outcome"] for entry in result["position_retry_history"]].count(
        "fault_recovered"
    ) == 2


def test_final_accounting_waits_for_inflight_recovery_outcome(recovery):
    h = recovery
    h.faults["bottom"] = "direction"
    h.recovery.observe(h.adapter.stage())
    entered, done, errors = threading.Event(), threading.Event(), []

    def finish_search():
        entered.set()
        try:
            h.recovery.abort("Search stopped.")
        except Exception as error:
            errors.append(error)
        finally:
            done.set()

    with h.runtime.readiness.fault_lock:
        thread = threading.Thread(target=finish_search)
        thread.start()
        assert entered.wait(1)
        assert not done.wait(0.02)
        incident = h.recovery.incidents.pop("bottom")
        h.recovery.finish(incident, "recovered", "Confirmed recovery finished.")
    assert done.wait(1)
    thread.join()
    assert not errors
    stats = h.manager.fault_statistics.snapshot()
    assert (stats["total"], stats["recovered"], stats["failed"]) == (1, 1, 0)


def test_failed_final_statistics_write_still_releases_active_search(scan, monkeypatch):
    from orchestrator.sample_search.scan_faults import ScanFaultRecovery

    def fail(*args):
        raise OSError("Simulated statistics write failure")

    monkeypatch.setattr(ScanFaultRecovery, "abort", fail)
    run = wait(scan[0], start(scan, initial_autofocus=False))
    assert scan[0].active is None
    assert run["status"] == "failed" and run["reason"] == "storage_error"
