"""Camera settings use the owned camera and normal microscope command authority."""

import threading

import pytest
from test_microscope_panel import Camera, frame_service
from test_microscope_service import demo_rig as _demo_rig
from test_microscope_service import service_post, wait_command

from microscope.app import create_app
from toupcam_camera import MicroscopeCamera

demo_rig = _demo_rig
SETTINGS_PATH = "/api/camera/microscope/settings"


def apply(rig, action="set_camera_settings", **params):
    response = service_post(rig, "command", {"action": action, **params})
    assert response.status_code == 202, response.json
    return wait_command(rig, response.json["command_id"])


def test_demo_read_and_native_commands_share_real_camera_owner_without_motor_commands(demo_rig):
    rig = demo_rig()
    assert isinstance(rig.service._camera, MicroscopeCamera)
    commands = list(rig.port.commands)
    initial = rig.client.get(SETTINGS_PATH)
    assert initial.status_code == 200
    assert initial.json["settings"]["values"] == {
        "auto_exposure": False,
        "exposure_us": 10000,
        "gain": 100,
    }
    assert initial.json["settings"]["ranges"]["gain"] == {"min": 100, "max": 500, "default": 100}
    assert all(initial.json["settings"]["supported"].values())
    assert initial.json["settings"]["errors"] == {}
    assert initial.json["instance"] == rig.service.events.instance
    assert initial.json["camera_session"] == rig.service.snapshot()["camera_session"]
    assert rig.service.lease.snapshot()["holder"] is None
    assert service_post(rig, "heartbeat").status_code == 200
    state = apply(rig, auto_exposure=True)
    assert state["last_command"]["result"] == "ok"
    assert state["last_result"]["settings"]["values"]["auto_exposure"] is True
    state = apply(rig, auto_exposure=False, exposure_us=12345, gain=150)
    assert state["last_command"]["result"] == "ok"
    assert state["last_result"]["settings"]["values"] == {
        "auto_exposure": False,
        "exposure_us": 12345,
        "gain": 150,
    }
    assert rig.client.get(SETTINGS_PATH).json == state["last_result"]
    state = apply(rig, "auto_white_balance")
    assert state["last_command"]["result"] == "ok"
    assert state["last_result"]["status"] == "requested"
    assert state["last_result"]["message"] == "White balance requested."
    assert rig.service._camera._source.white_balance_requests == 1
    assert list(rig.port.commands) == commands


def test_settings_are_read_on_demand_and_head_does_not_read_sdk(demo_rig, monkeypatch):
    rig = demo_rig()
    calls = []
    reader = rig.service._camera.get_camera_settings
    monkeypatch.setattr(
        rig.service._camera, "get_camera_settings", lambda: (calls.append(1), reader())[1]
    )
    for _ in range(3):
        assert rig.client.get("/api/state").status_code == 200
        assert rig.client.get("/api/describe").status_code == 200
    assert calls == []
    assert rig.client.head(SETTINGS_PATH).status_code == 200
    assert rig.client.get(SETTINGS_PATH + "?gain=200").status_code == 400
    assert calls == []
    assert rig.client.get(SETTINGS_PATH).status_code == 200
    assert calls == [1]
    assert rig.service._frame_reads == 0


@pytest.mark.parametrize(
    "unavailable", ["closed", "missing_reader", "reader_failed", "readers_busy"]
)
def test_settings_read_unavailable_is_explicit_and_releases_reader(unavailable):
    service, main = frame_service()
    if unavailable == "closed":
        main.is_open = False
    elif unavailable == "reader_failed":

        def fail():
            raise RuntimeError("SDK unavailable")

        main.get_camera_settings = fail
    elif unavailable == "readers_busy":
        service._frame_reads = 4
    client = create_app(service).test_client()
    try:
        response = client.get(SETTINGS_PATH)
        assert response.status_code == 503
        assert service._frame_reads == (4 if unavailable == "readers_busy" else 0)
        assert not main.calls
    finally:
        service._frame_reads = 0
        service.close()


@pytest.mark.parametrize("changed", ["session", "owner", "closed"])
def test_settings_read_rejects_changed_camera_context(changed):
    service, main = frame_service()

    def read():
        if changed == "session":
            service._camera_session = "replacement"
        elif changed == "owner":
            service._camera = Camera(None)
        else:
            main.is_open = False
        return {"values": {"gain": 100}}

    main.get_camera_settings = read
    try:
        response = create_app(service).test_client().get(SETTINGS_PATH)
        assert response.status_code == 409
        assert "changed" in response.json["error"]
        assert service._frame_reads == 0
    finally:
        service._camera = main
        service.close()


def test_settings_schema_is_partial_and_uses_reported_camera_ranges(demo_rig):
    rig = demo_rig()
    schema = rig.service.describe()["commands"]["set_camera_settings"]["params"]
    assert schema["required"] == []
    assert schema["minProperties"] == 1
    assert schema["additionalProperties"] is False
    assert "maximum" not in schema["properties"]["exposure_us"]


@pytest.mark.parametrize(
    "action,params",
    [
        ("set_camera_settings", {}),
        ("set_camera_settings", {"auto_exposure": 1}),
        ("set_camera_settings", {"exposure_us": True}),
        ("set_camera_settings", {"gain": 101.5}),
        ("set_camera_settings", {"gain": 0}),
        ("set_camera_settings", {"brightness": 25}),
        ("auto_white_balance", {"enabled": True}),
    ],
)
def test_invalid_settings_request_is_rejected_before_worker(demo_rig, action, params):
    rig = demo_rig()
    assert service_post(rig, "heartbeat").status_code == 200
    commands = list(rig.port.commands)
    response = service_post(rig, "command", {"action": action, **params})
    assert response.status_code == 400
    assert rig.service._job is None
    assert list(rig.port.commands) == commands


@pytest.mark.parametrize(
    "params",
    [
        {"auto_exposure": True, "exposure_us": 20000},
        {"exposure_us": 1000001},
        {"gain": 501},
    ],
)
def test_dynamic_refusal_fails_receipt_without_motor_stop_or_lock(demo_rig, params):
    rig = demo_rig()
    assert service_post(rig, "heartbeat").status_code == 200
    commands = list(rig.port.commands)
    before = rig.client.get(SETTINGS_PATH).json
    state = apply(rig, **params)
    assert state["last_command"]["result"] == "failed"
    assert state["last_result"] is None
    assert not state["locked"] and state["fault"] is None
    assert list(rig.port.commands) == commands
    assert rig.client.get(SETTINGS_PATH).json == before


def test_manual_settings_require_auto_exposure_off(demo_rig):
    rig = demo_rig()
    assert service_post(rig, "heartbeat").status_code == 200
    assert apply(rig, auto_exposure=True)["last_command"]["result"] == "ok"
    state = apply(rig, gain=120)
    assert state["last_command"]["result"] == "failed"
    assert "Turn off auto exposure" in state["last_command"]["message"]
    assert state["fault"] is None


def test_settings_command_requires_lease_and_preserves_busy_admission(demo_rig, monkeypatch):
    rig = demo_rig()
    payload = {"action": "set_camera_settings", "gain": 110}
    assert service_post(rig, "command", payload).status_code == 409
    assert service_post(rig, "heartbeat").status_code == 200
    entered, release = threading.Event(), threading.Event()
    original = rig.service._camera.configure_camera

    def configure(settings, *, cancel):
        entered.set()
        assert release.wait(3)
        return original(settings, cancel=cancel)

    monkeypatch.setattr(rig.service._camera, "configure_camera", configure)
    response = service_post(rig, "command", payload)
    assert response.status_code == 202
    assert entered.wait(2)
    try:
        assert service_post(rig, "command", payload).status_code == 409
        assert service_post(rig, "command", payload, actor="other").status_code == 409
    finally:
        release.set()
    assert wait_command(rig, response.json["command_id"])["last_command"]["result"] == "ok"


def test_settings_stop_cancels_before_sdk_write(demo_rig, monkeypatch):
    rig = demo_rig()
    assert service_post(rig, "heartbeat").status_code == 200
    entered, release = threading.Event(), threading.Event()
    original = rig.service._camera.configure_camera

    def configure(settings, *, cancel):
        entered.set()
        assert release.wait(3)
        return original(settings, cancel=cancel)

    monkeypatch.setattr(rig.service._camera, "configure_camera", configure)
    response = service_post(rig, "command", {"action": "set_camera_settings", "gain": 200})
    assert response.status_code == 202
    assert entered.wait(2)
    try:
        assert service_post(rig, "stop", actor="observer").status_code == 200
    finally:
        release.set()
    state = wait_command(rig, response.json["command_id"])
    assert state["last_command"]["result"] == "stopped"
    assert state["last_result"] is None
    assert rig.client.get(SETTINGS_PATH).json["settings"]["values"]["gain"] == 100


def test_camera_failure_and_changed_session_do_not_stop_motors(demo_rig, monkeypatch):
    rig = demo_rig()
    assert service_post(rig, "heartbeat").status_code == 200
    commands = list(rig.port.commands)

    def fail(_settings, *, cancel):
        raise RuntimeError("SDK write failed; refresh camera settings")

    monkeypatch.setattr(rig.service._camera, "configure_camera", fail)
    state = apply(rig, gain=110)
    assert state["last_command"]["result"] == "failed"
    assert "SDK write failed" in state["last_command"]["message"]
    assert state["fault"] is None

    def replace(_settings, *, cancel):
        rig.service._camera_session = "new-camera-session"
        return {"values": {"gain": 110}}

    monkeypatch.setattr(rig.service._camera, "configure_camera", replace)
    state = apply(rig, gain=110)
    assert state["last_command"]["result"] == "failed"
    assert "camera changed" in state["last_command"]["message"]
    assert state["last_result"] is None and state["fault"] is None
    assert list(rig.port.commands) == commands


def test_accepted_camera_command_cannot_write_to_changed_session(demo_rig, monkeypatch):
    rig = demo_rig()
    assert service_post(rig, "heartbeat").status_code == 200
    original = rig.service._run_job
    commands = list(rig.port.commands)

    def replaced_before_worker(job):
        rig.service._camera_session = "replacement-session"
        original(job)

    monkeypatch.setattr(rig.service, "_run_job", replaced_before_worker)
    state = apply(rig, gain=200)
    assert state["last_command"]["result"] == "failed"
    assert "camera changed" in state["last_command"]["message"]
    assert rig.client.get(SETTINGS_PATH).json["settings"]["values"]["gain"] == 100
    assert list(rig.port.commands) == commands


def test_camera_settings_unsupported_control_is_visible_and_not_written(demo_rig):
    rig = demo_rig()
    assert service_post(rig, "heartbeat").status_code == 200
    rig.service._camera._source.sdk_camera.get_ExpoAGainRange = None
    response = rig.client.get(SETTINGS_PATH)
    assert response.status_code == 200
    assert response.json["settings"]["supported"]["gain"] is False
    assert response.json["settings"]["ranges"]["gain"] is None
    assert "gain_range" in response.json["settings"]["errors"]
    commands = list(rig.port.commands)
    state = apply(rig, gain=200)
    assert state["last_command"]["result"] == "failed"
    assert "control unavailable: gain" in state["last_command"]["message"]
    assert list(rig.port.commands) == commands
