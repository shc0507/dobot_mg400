"""The local search uses the simulated stage's measured state and focus receipts."""

from types import SimpleNamespace

import pytest
from test_sample_search_manager import Adapter

from orchestrator.sample_search.acquisition import KnownCommandFailure, LiveAcquisition
from orchestrator.sample_search.preview import PreviewAcquisition
from orchestrator.sample_search.records import focus_evidence


def test_shared_preview_moves_the_stage_owner_instead_of_inventing_coordinates(tmp_path):
    stage = Adapter()
    calls = []

    def move(page, target, check):
        check()
        calls.append((page, target))
        stage.position.update(target)

    preview = PreviewAcquisition(tmp_path, stage_reader=stage.stage, stage_mover=move)
    old = dict(preview.position)
    preview.move("page", {"x": 3.0, "y": 4.0}, lambda: None)
    assert calls == [("page", {"x": 3.0, "y": 4.0})]
    assert preview.position == old
    measured = {row["id"]: row["position_rotations"] for row in preview.stage()["motors"]}
    assert measured["top"] == 3.0 and measured["bottom"] == 4.0


def test_simulated_autofocus_evidence_is_explicit_and_capture_does_not_focus(tmp_path):
    now = [0.0]
    preview = PreviewAcquisition(
        tmp_path, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)
    )
    _, state = preview.command("page", "autofocus", {"current_height": True}, lambda: None)
    prior = focus_evidence(preview.stage(), state)
    observation = preview.capture("page", lambda: None, context={"focus_evidence": prior})
    assert observation["demo"] is True
    assert observation["focus"]["verified"] is True
    assert preview.last_command == state["last_command"]
    preview.move("page", {"x": 2.1, "y": 2.0}, lambda: None)
    changed = preview.capture("page", lambda: None, context={"focus_evidence": prior})
    assert changed["focus"]["verified"] is False


@pytest.mark.parametrize("outcome", ["accepted", "unknown"])
def test_only_an_exact_failed_receipt_allows_focus_failure_recovery(outcome):
    native = {
        "instance": "microscope",
        "stop_epoch": 3,
        "last_command": {
            "id": "focus-command",
            "client": "native-client",
            "action": "autofocus",
            "result": "failed",
            "message": "No focus peak",
        },
    }
    receipt = {
        "outcome": outcome,
        "command_id": "focus-command",
        "instance": "microscope",
        "client": "native-client",
    }
    service = SimpleNamespace(console=SimpleNamespace(command=lambda *args: receipt))
    adapter = LiveAcquisition(service, microscope_reader=lambda: native)
    with pytest.raises(ValueError) as caught:
        adapter.command("page", "autofocus", {}, lambda: None)
    assert isinstance(caught.value, KnownCommandFailure) is (outcome == "accepted")
