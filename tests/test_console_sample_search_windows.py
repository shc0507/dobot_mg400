"""Human-only, sensor-only search-window workflow with independent drafts."""

import copy
import json
import threading
from datetime import date

import pytest
from test_console_sample_search import BASE, HEADERS, adapter, post
from test_console_sample_search import client as client


def window_state(client, headers=HEADERS):
    response = client.get(BASE + "/windows/state", headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def record(client, slot, x, y):
    adapter(client).position.update(x=x, y=y)
    return post(client, "windows/corner", {"slot": slot})


def test_window_workflow_never_moves_focuses_or_captures_an_image(client, monkeypatch):
    device = adapter(client)

    def unexpected(*args, **kwargs):
        pytest.fail("Window recording must not command equipment or capture an image.")

    for name in ("move", "command", "capture", "stop"):
        monkeypatch.setattr(device, name, unexpected)
    initial = window_state(client)
    assert initial["draft"]["name"] == f"5x Search Window {date.today().isoformat()}"
    assert initial["record_ready"] and not initial["complete"]
    first = record(client, "a", 4, 1)
    assert first["draft"]["corners"]["a"]["position_rotations"] == {"x": 4, "y": 1, "insert": 5}
    value = record(client, "b", 2, 6)
    assert value["complete"] and value["draft"]["bounds"] == {"x": [2, 4], "y": [1, 6]}
    saved = post(client, "windows/save", {"name": "My window"})["draft"]
    selected = post(client, "windows/select", {"id": saved["id"]})
    assert selected["selected_id"] == saved["id"]
    exported = client.get(BASE + "/windows/profile/" + saved["id"], headers=HEADERS).get_json()
    assert exported == saved
    post(client, "windows/new")
    loaded = post(client, "windows/load", {"id": saved["id"]})
    assert loaded["draft"] == saved and loaded["loaded_revision"] == saved["revision"]
    cleared = post(client, "windows/corner-delete", {"slot": "a"})
    assert not cleared["complete"]
    assert post(client, "windows/load", {"id": saved["id"]})["draft"] == saved
    uploaded = post(client, "windows/upload", {"profile": json.dumps(saved)})["draft"]
    assert uploaded["id"] != saved["id"] and uploaded["corners"] == saved["corners"]
    post(client, "windows/delete", {"id": saved["id"]})
    assert window_state(client)["selected_id"] is None


def test_window_save_protects_concurrent_edit_and_keeps_other_profiles_separate(client):
    before = client.get(BASE + "/state", headers=HEADERS).get_json()["calibration"]
    record(client, "a", 1, 1)
    record(client, "b", 2, 2)
    saved = post(client, "windows/save")["draft"]
    other = {"X-MG400-Client": "second-window-editor"}
    assert (
        client.post(BASE + "/windows/load", json={"id": saved["id"]}, headers=other).status_code
        == 200
    )
    edited = post(client, "windows/save", {"name": "Changed"})["draft"]
    response = client.post(BASE + "/windows/save", json={"name": "Stale"}, headers=other)
    assert response.status_code == 400 and "changed since" in response.get_json()["error"]
    assert post(client, "windows/load", {"id": saved["id"]})["draft"] == edited
    after = client.get(BASE + "/state", headers=HEADERS).get_json()["calibration"]
    assert before == after


@pytest.mark.parametrize("issue", ["moving", "outdated", "fault", "not-owned", "objective"])
def test_window_corner_requires_current_stationary_owned_5x_readings(client, monkeypatch, issue):
    device = adapter(client)
    read = device.stage

    def stage():
        value = read()
        axis = value["motors"][0]
        if issue == "moving":
            axis["mode"] = "moving"
        if issue == "outdated":
            axis["telemetry_fresh"] = False
        if issue == "fault":
            axis["fault"] = "direction"
        return value

    monkeypatch.setattr(device, "stage", stage)
    if issue == "not-owned":
        monkeypatch.setattr(device, "owns", lambda page: False)
    if issue == "objective":
        device.objective = "20x"
    response = client.post(BASE + "/windows/corner", json={"slot": "a"}, headers=HEADERS)
    assert response.status_code == 400
    value = window_state(client)
    assert not value["record_ready"] and value["draft"]["corners"] == {}
    if issue in ("moving", "not-owned", "objective"):
        assert value["current_position"] == device.position
    else:
        assert value["current_position"]["x"] is None
        assert value["current_position"]["y"] == device.position["y"]
    assert (
        post(client, "windows/new", {"name": "Offline draft"})["draft"]["name"] == "Offline draft"
    )


def test_unavailable_window_readings_do_not_hide_saved_profile_management(client, monkeypatch):
    device = adapter(client)

    def unavailable():
        raise OSError("Stage status is unavailable.")

    monkeypatch.setattr(device, "stage", unavailable)
    value = window_state(client)
    assert value["current_position"] is None and not value["record_ready"]
    assert "unavailable" in value["record_message"]
    saved = post(client, "windows/save", {"name": "Offline draft"})
    assert len(saved["profiles"]) == 1 and saved["current_position"] is None


@pytest.mark.parametrize("change", ["stage", "reference", "insert"])
def test_window_corner_does_not_mix_stage_references_or_insert_positions(
    client, monkeypatch, change
):
    record(client, "a", 1, 1)
    device = adapter(client)
    read = device.stage

    def stage():
        value = read()
        if change == "stage":
            value["instance"] = "different-stage"
        if change == "reference":
            value["reference_revision"] += 1
        return value

    monkeypatch.setattr(device, "stage", stage)
    device.position.update(x=2, y=2)
    if change == "insert":
        device.position["insert"] += 1
    response = client.post(BASE + "/windows/corner", json={"slot": "b"}, headers=HEADERS)
    assert response.status_code == 400
    assert set(window_state(client)["draft"]["corners"]) == {"a"}


def test_stop_during_window_sensor_read_discards_corner(client, monkeypatch):
    device = adapter(client)
    manager = client.application.extensions["preview_service"].sample_search
    read = device.microscope
    triggered = False

    def microscope():
        nonlocal triggered
        if not triggered:
            manager.cancel()
            triggered = True
        return read()

    monkeypatch.setattr(device, "microscope", microscope)
    response = client.post(BASE + "/windows/corner", json={"slot": "a"}, headers=HEADERS)
    assert response.status_code == 400 and "cancelled" in response.get_json()["error"]
    assert window_state(client)["draft"]["corners"] == {}


def test_microscope_change_during_window_read_discards_corner(client, monkeypatch):
    device = adapter(client)
    read = device.microscope
    calls = 0

    def microscope():
        nonlocal calls
        calls += 1
        value = read()
        value["stop_epoch"] += calls
        return value

    monkeypatch.setattr(device, "microscope", microscope)
    response = client.post(BASE + "/windows/corner", json={"slot": "a"}, headers=HEADERS)
    assert response.status_code == 400 and "changed while reading" in response.get_json()["error"]
    assert window_state(client)["draft"]["corners"] == {}


def test_deleted_window_cannot_be_resurrected_by_omitting_revision(client):
    saved = post(client, "windows/save")["draft"]
    other = {"X-MG400-Client": "other-window-editor"}
    client.post(BASE + "/windows/load", json={"id": saved["id"]}, headers=other)
    post(client, "windows/delete", {"id": saved["id"]})
    response = client.post(BASE + "/windows/save", json={"expected_revision": None}, headers=other)
    assert response.status_code == 400
    response = client.post(BASE + "/windows/save", json={}, headers=other)
    assert response.status_code == 400 and "deleted" in response.get_json()["error"]
    response = client.post(BASE + "/windows/save", json={"as_new": True}, headers=other)
    assert response.status_code == 200 and response.get_json()["draft"]["id"] != saved["id"]


def test_stop_does_not_wait_for_window_profile_storage(client, monkeypatch):
    window_state(client)
    owner = client.application.extensions["preview_service"].sample_search
    calibration = owner.window_calibration
    entered, release, cancelled = threading.Event(), threading.Event(), threading.Event()
    write = calibration.store._write
    errors = []

    def slow_write(*args):
        entered.set()
        assert release.wait(3)
        return write(*args)

    def save():
        try:
            calibration.mutate(HEADERS["X-MG400-Client"], "save", {})
        except ValueError as error:
            errors.append(str(error))

    def cancel():
        owner.cancel()
        cancelled.set()

    monkeypatch.setattr(calibration.store, "_write", slow_write)
    saving = threading.Thread(target=save)
    stopping = threading.Thread(target=cancel)
    saving.start()
    try:
        assert entered.wait(2)
        stopping.start()
        assert cancelled.wait(0.5), "Stop must not wait for a profile disk write."
    finally:
        release.set()
        saving.join(3)
        if stopping.ident is not None:
            stopping.join(3)
    assert not saving.is_alive() and not stopping.is_alive()
    assert len(errors) == 1 and "cancelled" in errors[0]
    # The non-motion save can finish; Stop prevents publishing its stale draft.
    assert len(calibration.store.list()) == 1
    assert calibration.pages[HEADERS["X-MG400-Client"]]["loaded_revision"] is None


@pytest.mark.parametrize(
    "route", ["new", "load", "save", "upload", "delete", "select", "corner", "corner-delete"]
)
def test_agent_cannot_manage_search_window_profiles(client, route):
    response = client.post(
        BASE + "/windows/" + route, json={}, headers={"X-MG400-Client": "agent-test"}
    )
    assert response.status_code in (400, 403)
    assert not window_state(client)["profiles"]


def test_corner_request_cannot_supply_fabricated_coordinates(client):
    before = copy.deepcopy(window_state(client)["draft"])
    response = client.post(
        BASE + "/windows/corner",
        json={"slot": "a", "position_rotations": {"x": 99, "y": 99}},
        headers=HEADERS,
    )
    assert response.status_code == 400
    assert window_state(client)["draft"] == before
