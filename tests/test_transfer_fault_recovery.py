"""Sample Search can clear a known failed move without replaying unknown motion."""

import copy
from types import SimpleNamespace

import pytest
from test_console_sample_transfer import PAGE
from test_transfer_position_retries import RetryAdapter

from orchestrator import transfer_feedback, transfer_retry
from orchestrator.sample_search.acquisition import LiveAcquisition
from orchestrator.web.sample_transfer import SampleTransfer


class FaultAdapter(RetryAdapter):
    def __init__(self, failures=1, failed_motor="top"):
        super().__init__(failures, failed_motor)
        self.recoveries = []
        self.change = None
        self.failed_hook = self.fault

    def fault(self):
        self.overrides[self.failed_motor] = {"fault": "direction", "positioning_ready": False}
        self.last["message"] = f"Stage {self.failed_motor} axis fault: direction."
        if self.change:
            self.change()

    def recover(self, stage, *, receipt, operation):
        self.recoveries.append(copy.deepcopy(receipt))
        if receipt is not None:
            assert stage["last_command"]["id"] == receipt["command_id"]
            assert stage["last_command"]["result"] in {"failed", "ok"}
        # Simulate the root callback's verified clear receipt and known +1 epoch.
        self.overrides.clear()
        self.reads_after_failure = 0
        self.epoch += 1
        operation["stop_epoch"] = self.epoch
        self.last = {
            "id": f"clear-{len(self.recoveries)}",
            "action": "clear_fault",
            "client": "console-stage",
            "result": "ok",
        }
        return self.stage_state(PAGE)


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch):
    monkeypatch.setattr(transfer_retry, "RETRY_DELAY", 0.001)
    monkeypatch.setattr(transfer_feedback, "FEEDBACK_TIMEOUT", 0.05)
    monkeypatch.setattr(transfer_feedback, "POLL_INTERVAL", 0.001)


def run(adapter, *, callback=True, feedback_guard=None):
    manager = SampleTransfer(SimpleNamespace(), adapter)
    manager.start_coordinates(
        PAGE,
        {"x": 6, "y": 5},
        position_retries=10,
        fault_recovery=adapter.recover if callback else None,
        feedback_guard=feedback_guard,
    )
    assert manager.operation["done"].wait(3)
    return manager.operation_state(PAGE)


def test_terminal_fault_retries_same_target_without_repeating_completed_axis():
    adapter = FaultAdapter(failures=2)
    result = run(adapter)
    assert result["status"] == "completed"
    assert [call["motor"] for call in adapter.calls] == ["bottom", "top", "top", "top"]
    assert [call["stop_epoch"] for call in adapter.calls] == [1, 1, 2, 3]
    assert [call["position"] for call in adapter.calls[1:]] == [6, 6, 6]
    assert len(adapter.recoveries) == 2 and adapter.stops == 0
    history = result["position_retry_history"]
    assert [item["outcome"] for item in history] == [
        "succeeded",
        "fault_recovered",
        "fault_recovered",
        "succeeded",
    ]
    assert all("direction" in item["cause"] for item in history[1:3])
    assert result["position_retry"]["attempt"] == 3


def test_fault_recovery_is_opt_in_and_default_fault_still_blocks():
    adapter = FaultAdapter()
    result = run(adapter, callback=False)
    assert result["status"] == "failed"
    assert not adapter.recoveries and adapter.stops == 1
    assert [call["motor"] for call in adapter.calls] == ["bottom", "top"]


def test_persistent_fault_keeps_existing_eleven_attempt_bound():
    adapter = FaultAdapter(failures=30, failed_motor="bottom")
    result = run(adapter)
    assert result["status"] == "failed" and result["error_code"] == "stage_retry_exhausted"
    assert len(adapter.calls) == 11 and len(adapter.recoveries) == 11
    assert adapter.stops == 1 and "direction" in result["message"]
    assert len(result["position_retry_history"]) == 11


@pytest.mark.parametrize(
    "change",
    [
        "instance",
        "reference",
        "epoch",
        "client",
        "action",
        "id",
        "stopped",
        "insert",
        "limits",
        "encoder",
    ],
)
def test_context_and_receipt_changes_block_clear_and_retry(change):
    adapter = FaultAdapter(failed_motor="bottom")

    def changed():
        if change == "instance":
            adapter.reference["instance"] = "stage-two"
        elif change == "reference":
            adapter.reference["reference_revision"] += 1
        elif change == "epoch":
            adapter.epoch += 1
        elif change == "client":
            adapter.last["client"] = "other-client"
        elif change == "action":
            adapter.last["action"] = "jog"
        elif change == "id":
            adapter.last["id"] = "other-command"
        elif change == "stopped":
            adapter.last["result"] = "stopped"
        elif change == "insert":
            adapter.values["insert"] += 0.1
            adapter.overrides["insert"] = {"fault": "tracking"}
        elif change == "limits":
            adapter.overrides["bottom"]["upper_limit_rotations"] = 11
        elif change == "encoder":
            adapter.overrides["bottom"]["encoder"] = "untrusted"

    adapter.change = changed
    result = run(adapter)
    assert result["status"] in {"failed", "stopped"}
    assert not adapter.recoveries and len(adapter.calls) == 1


def test_fault_with_running_receipt_waits_for_terminal_result_before_clear():
    adapter = FaultAdapter(failed_motor="bottom")
    adapter.change = lambda: adapter.last.update(result="running")
    observed = []

    def guard(stage):
        if stage is not None and stage["last_command"] and adapter.overrides:
            observed.append(stage["last_command"]["result"])
            assert not adapter.recoveries
            adapter.last["result"] = "failed"

    result = run(adapter, feedback_guard=guard)
    assert result["status"] == "completed"
    assert observed == ["running", "failed"]  # Both observations precede clearing.
    assert len(adapter.recoveries) == 1 and adapter.stops == 0


def test_fault_with_unresolved_running_receipt_times_out_without_clear_or_resend():
    adapter = FaultAdapter(failed_motor="bottom")
    adapter.change = lambda: adapter.last.update(result="running")
    result = run(adapter)
    assert result["status"] == "failed" and result["error_code"] == "stage_feedback_timeout"
    assert not adapter.recoveries and len(adapter.calls) == 1 and adapter.stops == 1


def test_idle_fault_between_axes_can_clear_before_first_attempt_for_next_axis():
    adapter = FaultAdapter(failures=0)
    read = adapter.stage_state
    completed_reads = []

    def changed(page):
        stage = read(page)
        if len(adapter.calls) == 1 and adapter.last["result"] == "ok":
            completed_reads.append(stage)
            if len(completed_reads) == 2:
                adapter.overrides["top"] = {"fault": "tracking", "positioning_ready": False}
                next(axis for axis in stage["motors"] if axis["id"] == "top").update(
                    adapter.overrides["top"]
                )
        return stage

    adapter.stage_state = changed
    result = run(adapter)
    assert result["status"] == "completed"
    assert adapter.recoveries == [None]
    assert [call["motor"] for call in adapter.calls] == ["bottom", "top"]
    assert adapter.stops == 0


def test_terminal_ok_with_an_axis_fault_preserves_completed_axis():
    adapter = FaultAdapter(failures=0)

    def fault_after_arrival():
        if len(adapter.calls) == 1:
            adapter.overrides["top"] = {"fault": "tracking", "positioning_ready": False}

    adapter.after_complete = fault_after_arrival
    result = run(adapter)
    assert result["status"] == "completed"
    assert [call["motor"] for call in adapter.calls] == ["bottom", "top"]
    assert len(adapter.recoveries) == 1 and adapter.stops == 0
    assert result["position_retry_history"][0]["outcome"] == "fault_recovered"
    assert "tracking" in result["position_retry_history"][0]["cause"]


def test_terminal_ok_with_a_fault_and_measured_miss_still_retries_target():
    adapter = FaultAdapter(failed_motor="bottom")
    adapter.change = lambda: adapter.last.update(result="ok")
    result = run(adapter)
    assert result["status"] == "completed"
    assert [call["motor"] for call in adapter.calls] == ["bottom", "bottom", "top"]
    assert len(adapter.recoveries) == 1 and adapter.stops == 0


def test_clear_failure_is_not_retried_as_a_position_miss():
    adapter = FaultAdapter(failed_motor="bottom")

    def failed_clear(stage, *, receipt, operation):
        raise ValueError("The clear receipt is unknown.")

    adapter.recover = failed_clear
    result = run(adapter)
    assert result["status"] == "failed" and "clear receipt" in result["message"]
    assert len(adapter.calls) == 1 and adapter.stops == 1


def test_live_acquisition_clears_idle_fault_before_transfer_admission():
    adapter = FaultAdapter(failures=0)
    adapter.overrides["top"] = {"fault": "direction", "positioning_ready": False}
    transfer = SampleTransfer(SimpleNamespace(), adapter)
    before_admission = []

    class Check:
        position_retries = 10

        def __call__(self):
            pass

        def stage_reader(self):
            return adapter.stage_state(PAGE)

        def microscope_reader(self):
            return {"busy": False}

        def stage_retry_guard(self, target):
            pass

        def stage_feedback_guard(self, stage):
            pass

        def stage_fault_recovery(self, stage, *, receipt, operation):
            before_admission.append(operation is None)
            return adapter.recover(stage, receipt=receipt, operation=operation or {})

    live = LiveAcquisition(SimpleNamespace(sample_transfer=transfer))
    live.move(PAGE, {"x": 6, "y": 5}, Check())
    assert before_admission == [True]
    assert [call["stop_epoch"] for call in adapter.calls] == [2, 2]
    assert transfer.operation_state(PAGE)["status"] == "completed" and adapter.stops == 0
