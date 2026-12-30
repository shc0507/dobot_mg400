"""Raw acquisition identity and evidence checks with no device I/O."""

import copy
import io
from types import SimpleNamespace

import pytest

from orchestrator.sample_search import acquisition


@pytest.fixture
def harness(monkeypatch, tmp_path):
    monkeypatch.setattr("microscope.paths.RUNS_ROOT", tmp_path / "runs")
    microscope = {
        "instance": "microscope-1",
        "stop_epoch": 0,
        "camera_session": "camera-1",
        "objective_id": 0,
        "turret_profile": {"id": "profile-1", "digest": "digest-1", "ready": True},
        "autofocus_run": {"verified": True, "phase": "complete"},
    }
    result = {
        "instance": "microscope-1",
        "stop_epoch": 0,
        "camera_session": "camera-1",
        "objective_id": 0,
        "objective_id_after": 0,
        "image_space": "raw",
        "width": 100,
        "height": 80,
        "frame_id": 11,
        "sequence_fence": 10,
        "captured_at": 1234.5,
        "timestamp_kind": "frame_received",
        "timestamp_clock": "unix",
        "camera_settings": {"crop": None, "binning": None},
        "camera_settings_before": {"crop": None, "binning": None},
        "camera_settings_after": {"crop": None, "binning": None},
        "settings_stable": True,
        "settings_sampling": "around_frame_receipt",
    }
    completed = copy.deepcopy(microscope)
    stage = {
        "instance": "stage-1",
        "reference_revision": 1,
        "stop_epoch": 2,
        "seq": 0,
        "connected": True,
        "motors": [
            {
                "id": name,
                "position_rotations": position,
                "tolerance": 4 / 4096,
                "telemetry_fresh": True,
                "telemetry_age_ms": 0,
                "limit_telemetry_age_ms": 0,
                "encoder": "ok",
                "mode": "idle",
            }
            for name, position in (("top", 1), ("bottom", 2), ("insert", 3))
        ],
    }
    calls = []
    writes = []
    clock = SimpleNamespace(now=0.0)

    def sleep(seconds):
        clock.now += seconds

    def read_stage():
        stage["seq"] += 1
        return copy.deepcopy(stage) | {"sampled_at": clock.now}

    live = acquisition.LiveAcquisition(SimpleNamespace(), clock=lambda: clock.now, sleep=sleep)
    monkeypatch.setattr(live, "stage", read_stage)
    monkeypatch.setattr(live, "microscope", lambda: copy.deepcopy(microscope))
    monkeypatch.setattr(acquisition.time, "sleep", lambda seconds: None)

    def command(page, action, params, check):
        calls.append((page, action, params))
        return copy.deepcopy(result), copy.deepcopy(completed)

    def writer(path, mode):
        writes.append(path)
        return io.BytesIO()

    monkeypatch.setattr(live, "command", command)
    monkeypatch.setattr("microscope.paths.private_open", writer)
    return SimpleNamespace(
        live=live,
        microscope=microscope,
        completed=completed,
        result=result,
        calls=calls,
        writes=writes,
        stage=stage,
        clock=clock,
    )


def test_capture_pins_identities_and_labels_prior_focus_unverified(harness):
    progress = []
    value = harness.live.capture("page-1", lambda: None, progress=progress.append)
    params = harness.calls[0][2]
    assert params["expected_instance"] == "microscope-1"
    assert params["expected_camera_session"] == "camera-1"
    assert value["bindings"]["camera_session"] == "camera-1"
    assert value["focus"]["status"] == "unverified"
    assert value["focus"]["prior_operation"]["verified"] is True
    assert value["settlement"]["status"] == "settled"
    assert value["settlement"]["samples"] >= 3
    assert value["settlement"]["stable_seconds"] >= 0.5
    assert [call[1] for call in harness.calls] == ["snapshot"]
    assert progress[0]["phase"] == "settling"
    assert progress[-1]["phase"] == "capturing"
    assert progress[-1]["position_rotations"] == value["position_rotations"]
    assert len(harness.writes) == 1


@pytest.mark.parametrize("moved", [False, True])
def test_capture_reuses_the_settled_window_of_the_move_only_if_the_stage_still_stands(
    harness, moved
):
    from orchestrator.sample_search.settlement import settle_stage

    settled = settle_stage(
        harness.live.stage, lambda: None, clock=harness.live.clock, sleep=harness.live.sleep
    )
    if moved:
        harness.stage["motors"][0]["position_rotations"] += 0.01
    before = harness.clock.now
    value = harness.live.capture("page-1", lambda: None, context={"settled": settled})
    waited = harness.clock.now - before
    assert waited >= 0.5 if moved else waited == 0
    assert value["settlement"]["status"] == "settled"
    assert value["position_rotations"]["x"] == harness.stage["motors"][0]["position_rotations"]


def capture_with_stage_change(harness, change, phase, *, automatic):
    command = harness.live.command

    def progress(value):
        if phase == "before_snapshot" and value["phase"] == "capturing":
            change(harness.stage)

    def snapshot(*args, **kwargs):
        result = command(*args, **kwargs)
        if phase == "during_snapshot":
            change(harness.stage)
        return result

    harness.live.command = snapshot
    return harness.live.capture(
        "page-1",
        lambda: None,
        progress=progress,
        context={"scan_id": "a" * 32, "assumed_objective": "5x"} if automatic else None,
    )


@pytest.mark.parametrize("phase", ["before_snapshot", "during_snapshot"])
@pytest.mark.parametrize("delta", [5 / 4096, 0.25])
def test_automatic_capture_retains_xy_reading_changes_without_rejecting_image(
    harness, phase, delta
):
    def change(stage):
        stage["motors"][0]["position_rotations"] += delta
        stage["motors"][1]["position_rotations"] -= delta

    value = capture_with_stage_change(harness, change, phase, automatic=True)

    assert value["position_rotations"] == {"x": 1, "y": 2, "insert": 3}
    assert value["stage_before"]["motors"][0]["position_rotations"] == 1
    assert value["stage_after"]["motors"][0]["position_rotations"] == 1 + delta
    assert value["stage_after"]["motors"][1]["position_rotations"] == 2 - delta
    assert [call[1] for call in harness.calls] == ["snapshot"]
    assert len(harness.writes) == 1


@pytest.mark.parametrize("phase", ["before_snapshot", "during_snapshot"])
def test_manual_calibration_capture_still_rejects_five_count_xy_change(harness, phase):
    def change(stage):
        stage["motors"][1]["position_rotations"] -= 5 / 4096

    with pytest.raises(ValueError, match="stage moved during acquisition"):
        capture_with_stage_change(harness, change, phase, automatic=False)

    assert len(harness.calls) == (phase == "during_snapshot")
    assert not harness.writes


@pytest.mark.parametrize("phase", ["before_snapshot", "during_snapshot"])
@pytest.mark.parametrize("guard", ["insert", "reference", "stop", "fault", "moving"])
def test_automatic_capture_preserves_insert_reference_stop_and_health_guards(harness, phase, guard):
    def change(stage):
        stage["motors"][0]["position_rotations"] += 0.25
        if guard == "insert":
            stage["motors"][2]["position_rotations"] += 0.25
        elif guard == "reference":
            stage["reference_revision"] += 1
        elif guard == "stop":
            stage["stop_epoch"] += 1
        elif guard == "fault":
            stage["motors"][0]["fault"] = "encoder"
        else:
            stage["motors"][0]["mode"] = "decelerating"

    message = (
        "stage moved during acquisition"
        if guard == "insert"
        else "reference or Stop revision changed"
        if guard in {"reference", "stop"}
        else "fresh, healthy, stationary"
    )
    with pytest.raises(ValueError, match=message):
        capture_with_stage_change(harness, change, phase, automatic=True)

    assert len(harness.calls) == (phase == "during_snapshot")
    assert not harness.writes


@pytest.mark.parametrize(
    "state,key,value",
    [
        ("result", "instance", "new"),
        ("result", "camera_session", "new"),
        ("completed", "instance", "new"),
        ("completed", "camera_session", "new"),
        ("result", "objective_id", 2),
        ("result", "objective_id_after", 2),
        ("completed", "objective_id", 2),
        ("result", "frame_id", 10),
        ("result", "sequence_fence", None),
        ("result", "frame_id", True),
        ("result", "captured_at", float("nan")),
        ("result", "timestamp_kind", "exposure"),
    ],
)
def test_capture_rejects_invalid_or_changed_evidence(harness, state, key, value):
    getattr(harness, state)[key] = value
    with pytest.raises(ValueError):
        harness.live.capture("page-1", lambda: None)
    assert not harness.writes


@pytest.mark.parametrize("key", ["id", "digest", "ready"])
def test_capture_rejects_turret_profile_changes(harness, key):
    harness.completed["turret_profile"][key] = False if key == "ready" else "new"
    with pytest.raises(ValueError, match="profile changed"):
        harness.live.capture("page-1", lambda: None)
    assert not harness.writes


@pytest.mark.parametrize("key", ["instance", "camera_session"])
def test_capture_refuses_missing_identity_before_command(harness, key):
    harness.microscope[key] = None
    with pytest.raises(ValueError, match="identity"):
        harness.live.capture("page-1", lambda: None)
    assert not harness.calls


def test_command_pins_native_stop_revision_and_rechecks_before_dispatch():
    calls = []
    state = {
        "instance": "scope",
        "stop_epoch": 4,
        "busy": False,
        "last_command": {"id": "job", "client": "owner", "action": "autofocus", "result": "ok"},
    }

    def send(device, page, action, params):
        calls.append(params)
        return {"outcome": "accepted", "command_id": "job", "instance": "scope", "client": "owner"}

    live = acquisition.LiveAcquisition(SimpleNamespace(console=SimpleNamespace(command=send)))
    live.microscope = lambda: copy.deepcopy(state)
    checks = []
    live.command("page", "autofocus", {"mode": "local"}, lambda: checks.append(True))
    assert calls == [{"mode": "local", "expected_instance": "scope", "expected_stop_epoch": 4}]
    assert len(checks) == 3

    calls.clear()
    checks.clear()

    def stopped():
        checks.append(True)
        if len(checks) == 2:
            raise ValueError("stopped")

    with pytest.raises(ValueError, match="stopped"):
        live.command("page", "autofocus", {"mode": "local"}, stopped)
    assert not calls


def test_camera_bindings_keep_geometry_and_preserve_variable_exposure_evidence(harness):
    before = {
        "crop": None,
        "binning": [1, 1],
        "exposure_us": 10000,
        "gain": 1,
        "auto_exposure": True,
        "preview_stabilization": True,
    }
    after = before | {
        "exposure_us": 11000,
        "gain": 2,
        "auto_exposure": False,
        "preview_stabilization": False,
    }
    harness.result.update(
        camera_settings=before,
        camera_settings_before=before,
        camera_settings_after=after,
        settings_stable=False,
    )
    result = harness.live.capture("page-1", lambda: None)
    assert result["bindings"]["camera_settings"] == {"crop": None, "binning": [1, 1]}
    assert result["camera_settings_before"] == before
    assert result["camera_settings_after"] == after
    assert result["settings_stable"] is False
    assert result["settings_sampling"] == "around_frame_receipt"


@pytest.mark.parametrize("field", ["crop", "binning"])
def test_camera_geometry_change_is_rejected(harness, field):
    harness.result["camera_settings_after"][field] = [2, 2]
    with pytest.raises(ValueError, match="geometry changed"):
        harness.live.capture("page-1", lambda: None)
    assert not harness.writes


@pytest.mark.parametrize("reported", [None, 2])
@pytest.mark.parametrize("objective", ["5x", "20x", "50x"])
def test_search_capture_trusts_prepared_objective_with_truthful_metadata(
    harness, reported, objective
):
    for state in (harness.microscope, harness.completed, harness.result):
        state["objective_id"] = reported
    harness.result["objective_id_after"] = reported
    scan_id = "a" * 32
    value = harness.live.capture(
        "page-1", lambda: None, context={"scan_id": scan_id, "assumed_objective": objective}
    )
    assert [call[1] for call in harness.calls] == ["snapshot"]
    assert harness.calls[0][2]["path"].startswith(f"sample-search/scans/{scan_id}/captures/")
    assert value["objective"] == objective and value["objective_basis"] == "operator_prepared"
    assert value["reported_objective_id"] == reported
    assert value["objective_id"] == value["objective_id_after"] == reported
    assert value["focus"]["verified"] is False
    assert value["focus"]["status"] == "height_retained"
    assert harness.writes[0].parent.name == "captures"


def test_manual_capture_still_requires_recognized_objective(harness):
    harness.microscope["objective_id"] = None
    with pytest.raises(ValueError, match="objective before capturing"):
        harness.live.capture("page-1", lambda: None)
    assert not harness.calls


@pytest.mark.parametrize("scan_id", ["../outside", "", ".", 3, "g" * 32])
def test_search_capture_rejects_invalid_run_directory_before_snapshot(harness, scan_id):
    with pytest.raises(ValueError, match="capture context"):
        harness.live.capture(
            "page-1", lambda: None, context={"scan_id": scan_id, "assumed_objective": "5x"}
        )
    assert not harness.calls


def test_search_capture_still_rejects_objective_change_during_snapshot(harness):
    harness.completed["objective_id"] = 2
    with pytest.raises(ValueError, match="objective changed"):
        harness.live.capture(
            "page-1", lambda: None, context={"scan_id": "a" * 32, "assumed_objective": "5x"}
        )
    assert not harness.writes


def test_cancellation_during_settlement_never_dispatches_snapshot(harness):
    def check():
        if harness.clock.now >= 0.2:
            raise ValueError("control lost")

    with pytest.raises(ValueError, match="control lost"):
        harness.live.capture("page", check)
    assert harness.calls == []
    assert harness.writes == []


def test_repeated_encoder_reports_timeout_without_snapshot(harness):
    read = harness.live.stage

    def repeated():
        value = read()
        for axis in value["motors"]:
            axis["telemetry_age_ms"] = round(harness.clock.now * 1000)
        return value

    harness.live.stage = repeated
    with pytest.raises(ValueError, match="timed out.*distinct fresh encoder reports"):
        harness.live.capture("page", lambda: None)
    assert harness.calls == []
    assert harness.writes == []


def test_move_forwards_expected_stop_revision_without_legacy_fallback(monkeypatch):
    calls = []

    def guarded(page, target, stop_epoch=None):
        calls.append((page, target, stop_epoch))
        return {"id": "move-a"}

    transfer = SimpleNamespace(
        start_coordinates=guarded,
        operation_state=lambda page: {"id": "move-a", "status": "completed", "settling": False},
    )
    monkeypatch.setattr(
        "orchestrator.web.sample_transfer.get_sample_transfer", lambda service: transfer
    )
    live = acquisition.LiveAcquisition(SimpleNamespace())
    monkeypatch.setattr(live, "stage", lambda: {"stop_epoch": 8})
    monkeypatch.setattr(live, "microscope", lambda: {"busy": False})
    monkeypatch.setattr(acquisition, "stationary", lambda stage: {})
    live.move("page", {"x": 1, "y": 2}, lambda: None)
    assert calls == [("page", {"x": 1, "y": 2}, 8)]
    calls.clear()
    checks = []

    def stopped():
        checks.append(True)
        if len(checks) == 2:
            raise ValueError("stopped")

    with pytest.raises(ValueError, match="stopped"):
        live.move("page", {"x": 1, "y": 2}, stopped)
    assert not calls

    def legacy(page, target):
        raise AssertionError("An unfenced stage move must never be dispatched")

    transfer.start_coordinates = legacy
    with pytest.raises(ValueError, match="caller-supplied Stop"):
        live.move("page", {"x": 1, "y": 2}, lambda: None)


def test_registration_arrival_uses_whole_encoder_counts():
    from orchestrator.sample_search.stage_checks import reached

    assert reached({"position_rotations": 4 / 4096, "tolerance": 4 / 4096}, 0)
    assert not reached({"position_rotations": 5 / 4096, "tolerance": 4 / 4096}, 0)
    assert reached({"position_rotations": 2 / 4096, "tolerance": 1 / 4096}, 0.5 / 4096)
    assert not reached({"position_rotations": None, "tolerance": 4 / 4096}, 0)
    assert not reached({"position_rotations": 0, "tolerance": 0}, 0)


def test_owned_cleanup_attempts_microscope_despite_stage_ownership_failure():
    stopped = []
    scope = SimpleNamespace(adapter=SimpleNamespace(state=lambda: {}, owned=lambda state: True))

    def owned(device, page):
        if device == "stage":
            raise OSError("stage state unavailable")
        return scope

    def stop(device):
        stopped.append(device)
        return {"device": device, "outcome": "confirmed"}

    live = acquisition.LiveAcquisition(
        SimpleNamespace(console=SimpleNamespace(_owned=owned, stop=stop))
    )
    assert live.stop_owned("page") == [
        {"device": "stage", "outcome": "unknown"},
        {"device": "microscope", "outcome": "confirmed"},
    ]
    assert stopped == ["microscope"]


def test_owned_cleanup_does_not_stop_another_holder():
    def stop(device):
        raise AssertionError("Stop must not be sent without verified ownership")

    item = SimpleNamespace(adapter=SimpleNamespace(state=lambda: {}, owned=lambda state: False))
    live = acquisition.LiveAcquisition(
        SimpleNamespace(console=SimpleNamespace(_owned=lambda device, page: item, stop=stop))
    )
    assert live.stop_owned("page") == [
        {"device": "stage", "outcome": "not-owned"},
        {"device": "microscope", "outcome": "not-owned"},
    ]
