"""Simulated acquisition and bounded current-height focus contract checks."""

import copy
import os
import threading
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from test_microscope_service import demo_rig as _demo_rig
from test_microscope_service import dispatch, install_visual_profile, service_post

from microscope.autofocus import focus_roi_frame, focus_score

demo_rig = _demo_rig


@pytest.fixture(autouse=True)
def snapshot_file_writer(monkeypatch):
    # POSIX private_open permissions are covered by the Linux service tests.
    if os.name == "nt":

        def writer(path, mode):
            path.parent.mkdir(parents=True, exist_ok=True)
            return open(path, mode)

        monkeypatch.setattr("microscope.raw_snapshot.private_open", writer)
        monkeypatch.setattr("microscope.service.private_open", writer)


def test_raw_snapshot_uses_owner_raw_pixels_and_publishes_evidence(demo_rig, monkeypatch):
    rig = demo_rig()
    assert service_post(rig, "heartbeat").status_code == 200
    camera = rig.service._camera
    calls = []
    serial = [40]
    raw = np.full((40, 60, 3), 71, np.uint8)

    def packet(**kwargs):
        calls.append(kwargs)
        serial[0] += 1
        return serial[0], 1234.5, raw.copy()

    monkeypatch.setattr(camera, "get_frame_packet", packet)
    state = dispatch(
        rig,
        "snapshot",
        raw=True,
        after_id=41,
        expected_instance=rig.service.events.instance,
        expected_camera_session=rig.service._camera_session,
    )
    assert state["last_command"]["result"] == "ok", state
    evidence = state["last_result"]
    assert all(call["raw"] is True for call in calls)
    assert evidence["frame_id"] > evidence["sequence_fence"] == 41
    assert evidence["camera_session"] == state["camera_session"]
    assert evidence["image_space"] == "raw" and evidence["stabilized"] is False
    assert evidence["timestamp_kind"] == "frame_received"
    assert evidence["objective_id"] is None
    assert evidence["camera_settings"]["binning"] is None
    assert (evidence["width"], evidence["height"]) == (60, 40)
    assert np.array_equal(cv2.imread(evidence["path"]), raw)


def test_processed_snapshot_default_result_is_unchanged(demo_rig):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    state = dispatch(rig, "snapshot")
    assert state["last_command"]["result"] == "ok"
    assert set(state["last_result"]) == {"path", "frame_id", "captured_at"}


@pytest.mark.parametrize("key", ["expected_instance", "expected_camera_session"])
def test_raw_snapshot_refuses_foreign_identity_before_capture(demo_rig, monkeypatch, key):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    monkeypatch.setattr(rig.service._camera, "get_frame_packet", lambda **kw: pytest.fail("read"))
    if key == "expected_instance":
        response = service_post(rig, "command", {"action": "snapshot", "raw": True, key: "old"})
        assert response.status_code == 409
    else:
        state = dispatch(rig, "snapshot", raw=True, **{key: "old"})
        assert state["last_command"]["result"] == "failed"
        assert state["last_result"] is None


def test_raw_snapshot_rejects_repeated_ids_and_remains_cancellable(demo_rig, monkeypatch):
    from microscope.raw_snapshot import save_raw_snapshot
    from microscope.side_capture import SideCaptureCancelled

    rig = demo_rig()
    cancel = threading.Event()
    calls = []

    def packet(**kwargs):
        calls.append(kwargs)
        if len(calls) == 3:
            cancel.set()
        return 10, 1234.5, np.zeros((40, 40, 3), np.uint8)

    def check(job):
        if job.cancel.is_set():
            raise SideCaptureCancelled("cancelled")

    monkeypatch.setattr(rig.service, "_check_job", check)
    monkeypatch.setattr(rig.service._camera, "get_frame_packet", packet)
    job = SimpleNamespace(args={"raw": True}, ident="stale", cancel=cancel)
    with pytest.raises(SideCaptureCancelled):
        save_raw_snapshot(rig.service, job)
    assert len(calls) == 3
    assert calls[-1]["after_id"] == 10


@pytest.mark.parametrize("current_height", [None, False, True])
def test_autofocus_starts_at_current_height_even_with_legacy_flag(
    demo_rig, monkeypatch, current_height
):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    install_visual_profile(rig)
    service_post(rig, "autofocus-settings", {"five_x_half_range_pulses": 62})
    entered = []
    autofocus = rig.service._autofocus
    rig.port.focus_origin = 30

    def tracked(job, motor):
        entered.append(rig.port.focus_origin)
        return autofocus(job, motor)

    monkeypatch.setattr(rig.service, "_autofocus", tracked)
    args = {"focus_roi": {"x": 0.2, "y": 0.2, "width": 0.6, "height": 0.6}}
    if current_height is not None:
        args["current_height"] = current_height
    state = dispatch(rig, "autofocus", mode="local", **args)
    assert state["last_command"]["result"] == "ok", state
    assert entered == [30]
    assert state["autofocus_run"]["verified"]
    assert not rig.port.sim.focus.enabled
    assert state["last_result"]["focus_evidence"]["focus_roi"] == args["focus_roi"]
    assert state["visual_focus"]["travel_limit_pulses"] == 16 * 62


def test_released_native_autofocus_links_to_raw_capture_without_absolute_reference(demo_rig):
    from test_sample_search_manager import Adapter

    from orchestrator.sample_search.records import finish_record, focus_evidence
    from orchestrator.transfer_motion import coordinates

    rig = demo_rig()
    assert service_post(rig, "heartbeat").status_code == 200
    install_visual_profile(rig)
    assert (
        service_post(rig, "autofocus-settings", {"five_x_half_range_pulses": 62}).status_code == 200
    )
    roi = {"x": 0.2, "y": 0.2, "width": 0.6, "height": 0.6}
    dispatch(rig, "autofocus", mode="local", current_height=True, focus_roi=roi)
    # Use the JSON service payload, including post-release evidence and null position.
    before = rig.client.get("/api/state").json
    assert before["last_command"]["action"] == "autofocus"
    assert before["last_command"]["result"] == "ok"
    assert before["autofocus_run"]["verified"] is True
    assert before["focus_position_pulses"] is None
    assert before["focus_zero_known"] is False
    assert before["motor_power"]["focus"]["enabled"] is False
    proof = before["last_result"]["focus_evidence"]
    assert proof["focus_roi"] == roi

    stage = Adapter().stage()
    stage["last_command"] = {"id": "stage-settled", "action": "position", "result": "ok"}
    context = {"focus_evidence": focus_evidence(stage, before)}
    dispatch(
        rig,
        "snapshot",
        raw=True,
        expected_instance=before["instance"],
        expected_camera_session=before["camera_session"],
    )
    after = rig.client.get("/api/state").json
    raw = after["last_result"]
    assert after["last_command"]["action"] == "snapshot"
    assert after["last_command"]["result"] == "ok"
    assert "focus_evidence" not in raw
    observation = {
        **raw,
        "objective": "5x",
        "position_rotations": coordinates(stage),
        "stage_before": copy.deepcopy(stage),
        "stage_after": copy.deepcopy(stage),
        "bindings": {
            "microscope_instance": raw["instance"],
            "camera_session": raw["camera_session"],
            "image_space": raw["image_space"],
        },
    }
    plain = finish_record(copy.deepcopy(observation), None, before, after)
    assert plain["focus"]["verified"] is False
    linked = finish_record(observation, context, before, after)
    assert linked["focus"]["verified"] is True
    assert linked["focus"]["evidence"]["completion"] == proof
    assert linked["focus"]["source"] == "autofocus_before_capture"
    assert after["focus_position_pulses"] is None and after["focus_zero_known"] is False
    assert after["motor_power"]["focus"]["enabled"] is False
    assert rig.service._reference is None


@pytest.mark.parametrize(
    "roi",
    [
        None,
        {},
        {"x": 0, "y": 0, "width": 0, "height": 1},
        {"x": 0.8, "y": 0, "width": 0.3, "height": 1},
        {"x": float("nan"), "y": 0, "width": 0.3, "height": 1},
        {"x": True, "y": 0, "width": 0.3, "height": 1},
    ],
)
def test_invalid_focus_roi_refused_before_motor_work(demo_rig, roi):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    response = service_post(
        rig, "command", {"action": "autofocus", "mode": "local", "focus_roi": roi}
    )
    assert response.status_code == 400
    assert not rig.port.sim.focus.enabled


def test_focus_roi_excludes_sharp_rim_and_rejects_subpixel_regions():
    image = np.random.default_rng(5).integers(0, 256, (100, 100), dtype=np.uint8)
    image[20:80, 20:80] = 100
    roi = {"x": 0.2, "y": 0.2, "width": 0.6, "height": 0.6}
    assert focus_score(image) > 0
    assert focus_score(focus_roi_frame(image, roi)) == 0
    with pytest.raises(ValueError, match="8 by 8"):
        focus_roi_frame(image, {"x": 0, "y": 0, "width": 0.001, "height": 1})


@pytest.mark.parametrize("change", ["objective", "camera_session", "geometry"])
def test_raw_snapshot_refuses_changed_acquisition_state(demo_rig, monkeypatch, change):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    camera = rig.service._camera
    serial = [0]

    def packet(**kwargs):
        serial[0] += 1
        if serial[0] > 1:
            if change == "objective":
                rig.service._objective_id = 2
            elif change == "camera_session":
                rig.service._camera_session = "new-session"
        shape = (50, 40, 3) if serial[0] > 1 and change == "geometry" else (40, 40, 3)
        return serial[0], 1234.5, np.zeros(shape, np.uint8)

    monkeypatch.setattr(camera, "get_frame_packet", packet)
    state = dispatch(rig, "snapshot", raw=True)
    assert state["last_command"]["result"] == "failed"
    assert "state changed" in state["last_command"]["message"]
    assert state["last_result"] is None


@pytest.mark.parametrize(
    "action,args",
    [("select_objective", {"id": 0}), ("autofocus", {"mode": "local"}), ("snapshot", {})],
)
def test_queued_command_before_stop_rejected_atomically(demo_rig, monkeypatch, action, args):
    rig = demo_rig()
    service_post(rig, "heartbeat")
    before = rig.service.snapshot()
    rig.service.stop("human", wait_s=2)
    assert rig.service.snapshot()["stop_epoch"] > before["stop_epoch"]
    monkeypatch.setattr(rig.service, "_run_job", lambda job: pytest.fail("job started"))
    response = service_post(
        rig,
        "command",
        {
            "action": action,
            **args,
            "expected_instance": before["instance"],
            "expected_stop_epoch": before["stop_epoch"],
        },
    )
    assert response.status_code == 409
    assert "Stop revision changed" in response.json["error"]
    assert rig.service._job is None


def test_stop_fence_optional_schema_preserves_legacy_required_fields(demo_rig):
    rig = demo_rig()
    commands = rig.service.describe()["commands"]
    for action, required in (
        ("select_objective", ["id"]),
        ("autofocus", ["mode"]),
        ("snapshot", []),
    ):
        schema = commands[action]["params"]
        assert schema["required"] == required
        assert {"expected_instance", "expected_stop_epoch"} <= schema["properties"].keys()
    service_post(rig, "heartbeat")
    state = rig.service.snapshot()
    result = dispatch(
        rig,
        "snapshot",
        expected_instance=state["instance"],
        expected_stop_epoch=state["stop_epoch"],
    )
    assert result["last_command"]["result"] == "ok"


@pytest.mark.parametrize("field", ["exposure_us", "gain", "auto_exposure", "preview_stabilization"])
def test_raw_snapshot_records_photometric_drift_without_refusal(demo_rig, monkeypatch, field):
    from microscope import raw_snapshot

    rig = demo_rig()
    service_post(rig, "heartbeat")
    calls = []

    def settings(camera):
        values = {
            "exposure_us": 10000,
            "gain": 100,
            "auto_exposure": False,
            "preview_stabilization": False,
            "crop": None,
            "binning": None,
        }
        if calls:
            values[field] = 20000 if field == "exposure_us" else 200 if field == "gain" else True
        calls.append(values)
        return values

    monkeypatch.setattr(raw_snapshot, "camera_settings", settings)
    state = dispatch(rig, "snapshot", raw=True)
    assert state["last_command"]["result"] == "ok", state
    evidence = state["last_result"]
    assert evidence["settings_sampling"] == "around_frame_receipt"
    assert evidence["settings_stable"] is False
    assert evidence["camera_settings_before"] == calls[0]
    assert evidence["camera_settings_after"] == calls[1]
    assert evidence["camera_settings"] == calls[0]


@pytest.mark.parametrize("field", ["crop", "binning"])
def test_raw_snapshot_refuses_geometry_setting_changes(demo_rig, monkeypatch, field):
    from microscope import raw_snapshot

    rig = demo_rig()
    service_post(rig, "heartbeat")
    calls = []

    def settings(camera):
        values = {"crop": None, "binning": None}
        if calls:
            values[field] = [0, 0, 100, 100] if field == "crop" else 2
        calls.append(values)
        return values

    monkeypatch.setattr(raw_snapshot, "camera_settings", settings)
    state = dispatch(rig, "snapshot", raw=True)
    assert state["last_command"]["result"] == "failed"
    assert "state changed" in state["last_command"]["message"]
