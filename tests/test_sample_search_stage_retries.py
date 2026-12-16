"""Automatic search retries known position misses through the real transfer path."""

import copy
import threading
from types import SimpleNamespace

import pytest
from test_sample_search_scan import scan as scan
from test_sample_search_scan import scored, start, wait
from test_sample_search_settlement import Clock

from orchestrator.sample_search.acquisition import LiveAcquisition
from orchestrator.sample_search.scan_readiness import ScanReadiness
from orchestrator.transfer_motion import AXES
from orchestrator.transfer_profiles import TransferProfileStore
from orchestrator.web.sample_transfer import LiveTransferAdapter, SampleTransfer

NATIVE_MISS = "Motor stopped without reaching the requested position."


class Console:
    """A serial-free Console boundary; transfer and acquisition remain production code."""

    def __init__(self, owner, adapter):
        self.owner, self.adapter = owner, adapter
        self.behaviors = ["miss", "ok"]
        self.commands, self.stops = [], []
        self.fault = None
        self.before_completion = None
        self.cleaned_up = threading.Event()
        self.scope = SimpleNamespace(
            adapter=SimpleNamespace(state=lambda: {}, owned=lambda state: adapter.control)
        )

    def _owned(self, device, page):
        return self.scope if self.adapter.control else None

    def read(self, device, path, *, timeout=None):
        assert path == "api/state"
        if device == "microscope":
            return self.adapter.microscope()
        return self.adapter.stage()

    def command(self, device, page, action, params):
        assert device == "stage" and action == "move_to_position_guarded"
        assert params["stop_epoch"] == self.adapter.epoch
        assert params["expected_instance"] == "stage-a"
        assert params["expected_reference_revision"] == self.adapter.revision
        self.commands.append(copy.deepcopy(params))
        if self.before_completion:
            self.before_completion()
        behavior = self.behaviors[min(len(self.commands) - 1, len(self.behaviors) - 1)]
        identifier = f"native-{len(self.commands)}"
        self.adapter.stage_last = {
            "id": identifier,
            "action": action,
            "client": "console-test",
            "result": "ok",
        }
        if behavior == "ok":
            self.adapter.position[AXES[params["motor"]]] = params["position"]
        elif behavior == "miss":
            self.adapter.stage_last.update(result="failed", message=NATIVE_MISS)
        elif behavior == "short":
            # A successful native receipt whose axis reads short of the target.
            pass
        elif behavior == "stop":
            self.adapter.epoch += 1
            self.owner.cancel()
            self.adapter.stage_last["result"] = "stopped"
        elif behavior == "fault":
            self.fault = params["motor"]
        elif behavior == "unknown":
            return {"outcome": "unknown", "error": "The stage reply was lost."}
        else:
            raise AssertionError(behavior)
        return {
            "outcome": "accepted",
            "command_id": identifier,
            "instance": "stage-a",
            "client": "console-test",
        }

    def stop(self, device):
        self.stops.append(device)
        if device == "stage":
            self.adapter.epoch += 1
        else:
            self.adapter.microscope_epoch += 1
        # Match Console cleanup: stopping a device invalidates its dependent work.
        self.owner.cancel()
        self.cleaned_up.set()
        return {"device": device, "outcome": "confirmed"}


@pytest.fixture
def live_scan(scan, tmp_path, monkeypatch):
    manager, owner, adapter, _ = scan
    console = Console(owner, adapter)
    service = SimpleNamespace(console=console)
    transfer = SampleTransfer(
        TransferProfileStore(tmp_path / "transfer"), LiveTransferAdapter(service)
    )
    service.sample_transfer = transfer
    live = LiveAcquisition(service)
    # Use real Console reads for context checks as well as native completion checks.
    read_stage = adapter.stage

    def stage():
        value = read_stage()
        if console.fault:
            next(axis for axis in value["motors"] if axis["id"] == console.fault)["fault"] = (
                "jammed"
            )
        return value

    monkeypatch.setattr(adapter, "stage", stage)

    def move(page, target, check):
        adapter.moves.append(copy.deepcopy(target))
        live.move(page, target, check)

    monkeypatch.setattr(adapter, "move", move)
    monkeypatch.setattr(adapter, "stop_owned", live.stop_owned)
    manager.matcher = lambda *args, **kwargs: scored(score=85)
    yield SimpleNamespace(scan=scan, console=console, transfer=transfer, live=live)
    transfer.close()


def test_search_recovers_known_miss_without_cancelling_or_selecting_early(live_scan):
    case = live_scan
    manager, _, adapter, _ = case.scan
    case.console.behaviors = ["miss", "ok"]
    epoch = adapter.epoch
    run = wait(manager, start(case.scan, pause_after=2, initial_autofocus=False))

    assert run["status"] == "paused", run
    assert run["reason"] == "operator_pause"
    assert run["views_used"] == 2
    assert len(adapter.moves) == 2  # Initial native no-op plus the next grid target.
    assert len(case.console.commands) >= 2
    assert case.console.commands[0] == case.console.commands[1]
    assert case.transfer.operation_state("page")["status"] == "completed"
    assert adapter.epoch == epoch and not case.console.stops
    assert not adapter.commands  # No repeated or implicit autofocus.
    assert run["top_candidates"][0]["confidence_score"] == 85
    assert not run.get("selection") and run["grid"]["remaining"] > 0
    assert {entry["code"] for entry in run["log"]} >= {
        "stage_move_retry",
        "stage_move_recovered",
    }
    assert all(row["position_rotations"]["insert"] == 3 for row in run["observations"])


def test_search_trusts_native_success_without_resending_a_short_axis(live_scan):
    case = live_scan
    manager, _, adapter, _ = case.scan
    case.console.behaviors = ["short", "ok"]
    epoch = adapter.epoch
    run = wait(manager, start(case.scan, pause_after=2, initial_autofocus=False))

    assert run["status"] == "paused", run
    assert run["reason"] == "operator_pause" and run["views_used"] == 2
    assert len(adapter.moves) == 2  # Initial native no-op plus the next grid target.
    assert len(case.console.commands) == 1  # The successful native result is not resent.
    assert case.transfer.operation_state("page")["status"] == "completed"
    assert adapter.epoch == epoch and not case.console.stops
    codes = {entry["code"] for entry in run["log"]}
    assert not codes & {"stage_move_retry", "stage_move_recovered", "stage_target_mismatch"}
    target = case.console.commands[0]
    assert run["observations"][-1]["position_rotations"]["x"] != target["position"]


def test_retry_of_top_axis_does_not_repeat_completed_bottom_move(live_scan):
    case = live_scan
    manager, _, adapter, _ = case.scan
    case.console.behaviors = ["ok", "miss", "ok"]
    adapter.position["x"] -= 0.1
    adapter.position["y"] -= 0.1
    run = wait(manager, start(case.scan, pause_after=1, initial_autofocus=False))

    assert run["status"] == "paused", run["message"]
    assert [command["motor"] for command in case.console.commands] == ["bottom", "top", "top"]
    assert case.console.commands[1] == case.console.commands[2]
    assert run["observations"][-1]["position_rotations"] == adapter.position
    assert not case.console.stops and not run.get("selection")


def test_exhaustion_preserves_native_cause_after_cleanup_cancels_search(live_scan, monkeypatch):
    case = live_scan
    manager, owner, adapter, _ = case.scan
    case.console.behaviors = ["miss"]
    operation_state = case.transfer.operation_state
    polling = threading.Event()
    reads = []

    def complete_after_polling():
        if len(case.console.commands) == 1:
            assert polling.wait(2), "The native completion waits for the acquisition poll"

    case.console.before_completion = complete_after_polling

    def after_cleanup(page):
        state = operation_state(page)
        reads.append(state["status"])
        # Skip the initial native already-at-target request. While a real axis
        # command is pending, make acquisition's moving snapshot obsolete before
        # its next context check to reproduce a concurrent completion/Stop race.
        if case.console.commands and not polling.is_set():
            assert state["status"] == "moving"
            polling.set()
            assert case.console.cleaned_up.wait(2), "Exercise cleanup before acquisition polling"
        return state

    monkeypatch.setattr(case.transfer, "operation_state", after_cleanup)
    token = owner._token("page")
    run = wait(manager, start(case.scan, pause_after=2, initial_autofocus=False))

    assert len(case.console.commands) == 11
    assert all(params == case.console.commands[0] for params in case.console.commands)
    assert owner._token("page") != token and case.console.cleaned_up.is_set()
    assert run["status"] == "failed", (run["message"], case.transfer.operation_state("page"))
    assert run["reason"] == "stage_retry_exhausted"
    assert NATIVE_MISS in run["message"]
    assert "11 attempts (10 retries)" in run["message"]
    assert "cancelled" not in run["message"].lower()
    assert run["views_used"] == 1 and len(adapter.moves) == 2
    assert not run.get("selection")
    failure = next(row for row in run["log"] if row["code"] == "stage_retry_exhausted")
    assert failure["details"]["stage_operation"]["failure"]["attempts"] == 11
    assert case.console.stops


@pytest.mark.parametrize("outcome", ["stop", "fault", "unknown"])
def test_search_does_not_retry_stop_fault_or_unknown_command(live_scan, outcome):
    case = live_scan
    manager, _, adapter, _ = case.scan
    case.console.behaviors = [outcome]
    run = wait(manager, start(case.scan, pause_after=2, initial_autofocus=False))

    assert len(case.console.commands) == 1
    assert len(adapter.moves) == 2 and run["views_used"] == 1
    assert run["status"] in {"cancelled", "failed"}
    assert not run.get("selection") and not adapter.commands
    assert not any(row["code"] == "stage_move_retry" for row in run["log"])


def test_manual_acquisition_move_keeps_single_attempt_default(live_scan):
    case = live_scan
    case.console.behaviors = ["miss"]
    with pytest.raises(ValueError, match="requested position"):
        case.live.move("page", {"x": 1.5, "y": 2.5}, lambda: None)
    assert len(case.console.commands) == 1
    assert not case.transfer.operation_state("page").get("position_retry")


@pytest.mark.parametrize("change", ["time_budget", "profile"])
def test_search_context_change_prevents_retry_and_keeps_its_original_reason(live_scan, change):
    case = live_scan
    manager, owner, _, _ = case.scan
    clock = Clock()
    manager.clock, manager.readiness_sleep = clock, clock.sleep
    store = owner.stores["xy"]
    replacement = store.save(store.selected("5x"), as_new=True)

    def change_context():
        if change == "time_budget":
            clock.now = 31
        else:
            store.select(replacement["id"], "5x")

    case.console.before_completion = change_context
    run = wait(
        manager,
        start(case.scan, max_seconds=30, initial_autofocus=False),
    )

    assert len(case.console.commands) == (2 if change == "time_budget" else 1)
    assert run["views_used"] == 1 and not run.get("selection")
    if change == "time_budget":
        assert run["status"] == "paused" and run["reason"] == "time_budget", run["message"]
        assert "time allowance" in run["message"]
    else:
        assert "selected 5x XY calibration changed" in run["message"], run["message"]
    assert "cancelled" not in run["message"].lower()


@pytest.mark.parametrize("noise_counts", [1, 2, 3])
def test_retry_pixel_bound_allows_only_native_encoder_noise(scan, noise_counts):
    _, _, adapter, _ = scan
    stage = adapter.stage()
    nominal = {"x": 1.0, "y": 2.0, "insert": 3.0}
    for axis in stage["motors"]:
        axis["position_rotations"] = nominal[AXES[axis["id"]]]
        if axis["id"] in {"top", "bottom"}:
            axis["position_rotations"] -= noise_counts / 4096
    unchanged_stage = copy.deepcopy(stage)
    target = {"x": nominal["x"] + 14 / 4096, "y": nominal["y"] + 10 / 4096}
    unchanged_target = dict(target)
    checks = []

    def check(*, require_idle):
        checks.append(require_idle)
        return stage, adapter.microscope()

    # The full columns have norms 5 and 13 pixels/count. The intended move is
    # 14*5 + 10*13 = 200 px; one count of noise on both axes adds 18 px.
    matrix = [[3 * 4096, 5 * 4096], [4 * 4096, 12 * 4096]]
    runtime = SimpleNamespace(
        manager=SimpleNamespace(clock=lambda: 0),
        check=check,
        run={
            "settings": {"step_px": 200},
            "grid": {"mapping": matrix},
            "pinned": {"xy": {"lenses": {"5x": {"fit": {"matrix_px_per_rotation": matrix}}}}},
        },
    )
    readiness = ScanReadiness(runtime)
    if noise_counts > 2:
        with pytest.raises(ValueError, match="exceeds the calibrated pixel step"):
            readiness.stage_retry_guard(target)
    else:
        readiness.stage_retry_guard(target)
    assert checks == [True]
    assert target == unchanged_target and stage == unchanged_stage
    assert not adapter.moves and not adapter.commands
