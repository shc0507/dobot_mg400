"""Sample Search preview follows the Motion stage reader without moving equipment."""

import cv2
import numpy as np
import pytest
from test_sample_search_manager import Adapter, run
from test_sample_search_settlement import Clock

from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.preview import PreviewAcquisition
from orchestrator.sample_search.profiles import RegistrationProfileStore


def marker_center(path):
    pixels = cv2.imread(str(path))
    assert pixels is not None
    rows, columns = np.where(np.all(pixels >= 230, axis=2))
    assert len(rows)
    return np.array([columns.mean(), rows.mean()])


def measured_reader(adapter, clock):
    seq = 0

    def read():
        nonlocal seq
        seq += 1
        state = adapter.stage() | {"seq": seq, "sampled_at": clock()}
        for axis in state["motors"]:
            axis.update(telemetry_age_ms=0, limit_telemetry_age_ms=0)
        return state

    return read


def test_capture_uses_motion_stage_positions_references_and_moving_landmark(tmp_path):
    stage = Adapter()
    stage.position = {"x": 6.0, "y": 7.0, "insert": 8.0}
    stage.revision = 17
    clock = Clock()
    preview = PreviewAcquisition(
        tmp_path, stage_reader=measured_reader(stage, clock), clock=clock, sleep=clock.sleep
    )
    first = preview.capture("page", lambda: None)
    assert first["position_rotations"] == stage.position
    assert first["bindings"]["stage_instance"] == "stage-a"
    assert first["bindings"]["stage_reference_revision"] == 17
    assert first["bindings"]["stage_instance"] != preview.session
    first_center = marker_center(tmp_path / f"{first['id']}.png")
    assert np.allclose(first_center, [320, 240])

    # This represents a manual move in Motion, not a Sample Search move command.
    stage.position.update(x=6.025, y=7.04)
    second = preview.capture("page", lambda: None)
    assert second["position_rotations"] == stage.position
    assert first["position_rotations"] == {"x": 6.0, "y": 7.0, "insert": 8.0}
    assert second["bindings"]["stage_reference_revision"] == 17
    second_center = marker_center(tmp_path / f"{second['id']}.png")
    assert np.allclose(second_center - first_center, [23, 29])
    assert second["frame_id"] > first["frame_id"]
    assert first["settlement"]["status"] == second["settlement"]["status"] == "settled"
    assert first["focus"]["status"] == "unverified"
    assert stage.moves == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("positioning_ready", False),
        ("telemetry_fresh", False),
    ],
)
def test_manager_refuses_calibration_capture_from_unready_motion_stage(tmp_path, field, value):
    stage = Adapter()

    def stage_reader():
        state = stage.stage()
        state["motors"][0][field] = value
        return state

    preview = PreviewAcquisition(tmp_path / "images", stage_reader=stage_reader)
    manager = SampleSearchManager(
        RegistrationProfileStore(tmp_path / "profiles"), preview, demo=True
    )
    with pytest.raises(ValueError, match="bounds|stationary|fresh|healthy"):
        manager.start("page", "capture", {"kind": "xy"})
    assert manager.active is None
    assert preview.frame == 0
    assert not list(tmp_path.rglob("*.png"))
    assert stage.moves == []
    manager.close()


def test_preview_waits_for_measured_deceleration_without_moving_stage(tmp_path):
    stage, clock, progress = Adapter(), Clock(), []
    read = measured_reader(stage, clock)

    def stage_reader():
        value = read()
        if clock() < 0.2:
            value["motors"][0]["mode"] = "decelerating"
        return value

    preview = PreviewAcquisition(
        tmp_path, stage_reader=stage_reader, clock=clock, sleep=clock.sleep
    )
    result = preview.capture("page", lambda: None, progress=progress.append)
    assert result["settlement"]["first_sampled_at"] >= 0.2
    assert {item["phase"] for item in progress} == {"waiting", "settling", "capturing"}
    assert stage.moves == []


def test_preview_cancellation_while_settling_does_not_capture(tmp_path):
    clock = Clock()
    preview = PreviewAcquisition(tmp_path, clock=clock, sleep=clock.sleep)

    def check():
        if clock() >= 0.2:
            raise ValueError("cancelled")

    with pytest.raises(ValueError, match="cancelled"):
        preview.capture("page", check)
    assert preview.frame == 0
    assert not list(tmp_path.glob("*.png"))


@pytest.mark.parametrize("ready_after_settlement", [True, False])
def test_calibration_capture_waits_for_deceleration_then_checks_native_readiness(
    tmp_path, ready_after_settlement
):
    stage, clock = Adapter(), Clock()
    read = measured_reader(stage, clock)

    def stage_reader():
        value = read()
        moving = clock() < 0.2
        value["motors"][0].update(
            mode="moving" if moving else "idle",
            positioning_ready=ready_after_settlement and not moving,
        )
        return value

    preview = PreviewAcquisition(
        tmp_path / "images", stage_reader=stage_reader, clock=clock, sleep=clock.sleep
    )
    manager = SampleSearchManager(
        RegistrationProfileStore(tmp_path / "profiles"), preview, demo=True
    )
    try:
        state = run(manager, "capture", {"kind": "xy"})
        if ready_after_settlement:
            assert state["operation"]["status"] == "completed", state["operation"]
            assert state["observation"]["settlement"]["first_sampled_at"] >= 0.2
            assert state["observation"]["capture_kind"] == "xy"
            assert preview.frame == 1
        else:
            assert state["operation"]["status"] == "failed"
            assert "not ready for positioning" in state["operation"]["message"]
            assert state["observation"] is None
            assert preview.frame == 0
            assert not list(tmp_path.rglob("*.png"))
        assert clock() >= 0.7
        assert stage.moves == []
    finally:
        manager.close()


def test_preview_stop_forwards_to_shared_stage_and_keeps_sender(tmp_path):
    calls = []

    def stop(page):
        calls.append(page)
        return {"device": "stage", "outcome": "pending"}

    preview = PreviewAcquisition(tmp_path, stage_stopper=stop)
    assert preview.stop_owned("page")[0]["outcome"] == "pending"
    assert preview.stop()[0]["outcome"] == "pending"
    assert calls == ["page", None]
    assert preview.epoch == 2


def test_shared_preview_uses_stage_owner_and_refuses_invented_motion(tmp_path):
    stage = Adapter()
    preview = PreviewAcquisition(
        tmp_path, stage_reader=stage.stage, stage_owner=lambda page: page == "owner"
    )
    assert preview.owns("owner") is True
    assert preview.owns("observer") is False
    with pytest.raises(ValueError, match="Motion controls"):
        preview.move("owner", {"x": 12}, lambda: None)
    assert stage.moves == []
