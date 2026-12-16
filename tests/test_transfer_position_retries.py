"""Absolute positioning retries stay scoped, identified, bounded and cancellable."""

import copy
import threading
from types import SimpleNamespace

import pytest
from test_console_sample_transfer import PAGE, Adapter

from orchestrator.transfer_retry import COOLDOWN_REFUSAL, NATIVE_MISS, cooldown_refusal
from orchestrator.web.sample_transfer import SampleTransfer
from stage_controller.protocol import ControllerError


class RetryAdapter(Adapter):
    def __init__(self, failures=0, failed_motor="bottom"):
        super().__init__()
        self.reference = {"instance": "stage-one", "reference_revision": 1}
        self.failures, self.failed_motor = failures, failed_motor
        self.reads_after_failure = 0
        self.failed_hook = None
        self.admission = None
        self.calls = []

    def position(self, page, **params):
        self.calls.append(copy.deepcopy(params))
        if self.admission:
            result = self.admission()
            if result:
                return result
        result = super().position(page, **params)
        if result["outcome"] == "accepted":
            self.last.update(action="move_to_position_guarded", client="console-stage")
            result.update(instance="stage-one", client="console-stage")
        return result

    def stage_state(self, page):
        if self.moving and self.moving["motor"] == self.failed_motor and self.failures:
            self.failures -= 1
            self.moving = None
            self.last.update(result="failed", message=NATIVE_MISS)
            self.reads_after_failure = 3
            if self.failed_hook:
                self.failed_hook()
        result = super().stage_state(page)
        if self.reads_after_failure:
            self.reads_after_failure -= 1
            for motor in result["motors"]:
                if motor["id"] == self.failed_motor:
                    motor.update(cooldown=1, positioning_ready=False)
        return result


def start(adapter, *, retries=10, guard=None, target=None):
    manager = SampleTransfer(SimpleNamespace(), adapter)
    manager.start_coordinates(
        PAGE, target or {"x": 6, "y": 5}, position_retries=retries, retry_guard=guard
    )
    assert manager.operation["done"].wait(3)
    return manager, manager.operation_state(PAGE)


def test_known_target_misses_retry_same_axis_without_stopping_or_repeating_completed_axis():
    adapter = RetryAdapter(failures=3, failed_motor="top")
    _, outcome = start(adapter)
    assert outcome["status"] == "completed"
    assert [move["motor"] for move in adapter.moves] == ["bottom", "top", "top", "top", "top"]
    assert {move["position"] for move in adapter.moves[1:]} == {6}
    assert adapter.stops == 0
    assert outcome["position_retry"]["attempt"] == 4
    assert outcome["position_retry"]["retries_used"] == 3
    assert [row["outcome"] for row in outcome["position_retry_history"]] == [
        "succeeded",
        "target_not_reached",
        "target_not_reached",
        "target_not_reached",
        "succeeded",
    ]


def test_initial_attempt_plus_ten_retries_then_stops_once_with_original_cause():
    adapter = RetryAdapter(failures=20)
    _, outcome = start(adapter)
    assert outcome["status"] == "failed"
    assert len(adapter.calls) == 11 and adapter.stops == 1
    assert all(move["motor"] == "bottom" and move["position"] == 5 for move in adapter.calls)
    assert outcome["error_code"] == "stage_retry_exhausted"
    assert outcome["failure"]["attempts"] == 11 and outcome["failure"]["retry_limit"] == 10
    assert NATIVE_MISS in outcome["failure"]["message"]
    assert len(outcome["position_retry_history"]) == 11


def test_default_caller_keeps_single_attempt_and_existing_cleanup():
    adapter = RetryAdapter(failures=3)
    _, outcome = start(adapter, retries=0)
    assert outcome["status"] == "failed" and outcome["message"] == NATIVE_MISS
    assert len(adapter.calls) == 1 and adapter.stops == 1
    assert outcome["position_retry"] is None


@pytest.mark.parametrize(
    "error", [COOLDOWN_REFUSAL, "Wait for bottom's 1 second cooldown to finish."]
)
def test_only_stage_cooldown_refusals_can_retry(error):
    adapter = RetryAdapter()
    adapter.admission = lambda: (
        {"outcome": "refused", "status": 409, "error": error} if len(adapter.calls) == 1 else None
    )
    _, outcome = start(adapter)
    assert outcome["status"] == "completed" and adapter.stops == 0
    assert outcome["position_retry_history"][0]["outcome"] == "cooldown_refused"
    assert outcome["position_retry_history"][0]["cause"] == error
    assert len(adapter.calls) == 3


def test_stage_service_cooldown_refusals_are_recognized(stage_rig):
    controller, _, clock = stage_rig
    controller.calibrate("bottom", 0.25)
    clock.advance(10)
    controller.poll()  # Calibration finished; its 1 second completion cooldown runs.
    refusals = []
    for motor in ("bottom", "top"):
        with pytest.raises(ControllerError) as refused:
            controller.move_to_position(motor, 0.5, 0.25)
        refusals.append(str(refused.value))
    assert refusals == ["Wait for bottom's 1 second cooldown to finish.", COOLDOWN_REFUSAL]
    assert all(cooldown_refusal(text) for text in refusals)
    assert not cooldown_refusal("Wait for the furnace's 1 second cooldown to finish.")


@pytest.mark.parametrize(
    "outcome",
    [
        {"outcome": "unknown", "error": "network timeout"},
        {"outcome": "refused", "status": 409, "error": "Stage axis is faulted."},
        {"outcome": "refused", "status": 400, "error": COOLDOWN_REFUSAL},
        {"outcome": "refused", "status": 409, "error": f"{COOLDOWN_REFUSAL} Then retry."},
        {"outcome": "accepted", "command_id": "missing-identities"},
    ],
)
def test_unknown_and_unrelated_refusals_never_retry(outcome):
    adapter = RetryAdapter()
    adapter.admission = lambda: outcome
    _, result = start(adapter)
    assert result["status"] == "failed" and len(adapter.calls) == 1
    assert adapter.stops == 1


@pytest.mark.parametrize(
    "change",
    ["instance", "reference", "epoch", "lease", "fault", "limits", "other_axis", "receipt"],
)
def test_native_context_change_after_failed_attempt_blocks_all_retries(change):
    adapter = RetryAdapter(failures=1)

    def changed():
        if change == "instance":
            adapter.reference["instance"] = "stage-two"
        elif change == "reference":
            adapter.reference["reference_revision"] += 1
        elif change == "epoch":
            adapter.epoch += 1
        elif change == "lease":
            adapter.control = False
        elif change == "fault":
            adapter.overrides["top"] = {"fault": "tracking"}
        elif change == "limits":
            adapter.overrides["bottom"] = {"upper_limit_rotations": 9}
        elif change == "other_axis":
            adapter.values["insert"] += 0.1
        elif change == "receipt":
            adapter.last["client"] = "other-client"

    adapter.failed_hook = changed
    _, result = start(adapter)
    assert result["status"] in {"failed", "stopped"}
    assert len(adapter.calls) == 1


def test_caller_guard_can_stop_retry_without_another_physical_command():
    adapter = RetryAdapter(failures=1)

    def guard():
        if adapter.calls:
            raise ValueError("The selected profile changed.")

    _, result = start(adapter, guard=guard)
    assert result["status"] == "failed" and "profile changed" in result["message"]
    assert len(adapter.calls) == 1 and adapter.stops == 1


@pytest.mark.parametrize("retries", [-1, 11, True, 1.5])
def test_retry_policy_cannot_exceed_internal_bound(retries):
    adapter = RetryAdapter()
    with pytest.raises(ValueError, match="0 to 10"):
        start(adapter, retries=retries)
    assert not adapter.calls


def test_arrival_during_cooldown_records_recovery_without_a_phantom_retry_command():
    adapter = RetryAdapter(failures=1)
    adapter.failed_hook = lambda: adapter.values.update(bottom=5)
    _, result = start(adapter)
    assert result["status"] == "completed" and adapter.stops == 0
    bottom = [row for row in result["position_retry_history"] if row["motor"] == "bottom"]
    assert [row["outcome"] for row in bottom] == ["target_not_reached", "measured_recovery"]
    assert bottom[-1]["attempt"] == 1
    assert bottom[-1]["command_id"] == bottom[0]["command_id"]
    assert [call["motor"] for call in adapter.calls] == ["bottom", "top"]


def test_operator_stop_during_retry_backoff_prevents_resend():
    adapter = RetryAdapter(failures=20)
    failed = threading.Event()
    adapter.failed_hook = failed.set
    manager = SampleTransfer(SimpleNamespace(), adapter)
    manager.start_coordinates(PAGE, {"x": 6, "y": 5}, position_retries=10)
    assert failed.wait(1)
    manager.cancel(PAGE)
    assert manager.operation["done"].wait(2)
    assert manager.operation_state(PAGE)["status"] == "stopped"
    assert len(adapter.calls) == 1 and adapter.stops == 1


def test_retry_wait_has_a_bounded_readiness_timeout(monkeypatch):
    from orchestrator import transfer_retry

    monkeypatch.setattr(transfer_retry, "READINESS_TIMEOUT", 0.01)
    adapter = RetryAdapter(failures=1)
    adapter.failed_hook = lambda: adapter.overrides.update(bottom={"cooldown": 1})
    _, result = start(adapter)
    assert result["status"] == "failed"
    assert "readiness" in result["message"] and len(adapter.calls) == 1


def test_failed_receipt_cannot_be_replaced_by_another_command_before_retry():
    adapter = RetryAdapter(failures=1)

    def guard():
        if adapter.last and adapter.last.get("result") == "failed":
            adapter.last["id"] = "another-command"

    _, result = start(adapter, guard=guard)
    assert result["status"] == "failed" and "command changed before retry" in result["message"]
    assert len(adapter.calls) == 1
