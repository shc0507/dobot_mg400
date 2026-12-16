"""Production upload admission and no-motion reference matching routes."""

import base64
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import PngImagePlugin
from test_console_sample_search import (
    BASE,
    HEADERS,
    adapter,
    post,
    wait,
)
from test_console_sample_search import (
    client as client,  # noqa: F401
)
from test_sample_search_match_jobs import SlowProcess, finished
from test_sample_search_references import image_bytes

from orchestrator.sample_search import match_jobs


@pytest.fixture
def rig(tmp_path):
    pytest.importorskip("fcntl", reason="The production service requires a POSIX host.")
    from test_console import rig as production_rig

    yield from production_rig.__wrapped__(tmp_path)


def encoded(data=None):
    return base64.b64encode(image_bytes() if data is None else data).decode("ascii")


def reference(client, image=None):
    value = post(client, "references/create")["set"]
    return post(
        client,
        "references/update",
        {
            "id": value["id"],
            "expected_revision": value["revision"],
            "objective": "5x",
            "image_base64": encoded(image),
        },
    )["set"]


def start_data(value, test):
    return {
        "reference_id": value["id"],
        "reference_revision": value["revision"],
        "objective": "5x",
        "image_id": test["image_id"],
    }


def matching_jobs(client):
    return client.application.extensions["preview_service"].sample_search.matching


def completed_process(command, **kwargs):
    directory = Path(command[-1])
    (directory / "result.json").write_text(
        json.dumps(
            {
                "message": "No matching target found.",
                "status": "no_match",
                "candidates": [],
            }
        ),
        encoding="utf-8",
    )
    return SimpleNamespace(poll=lambda: 0, returncode=0)


def test_reference_crud_routes_defaults_revisions_and_images(client):
    value = reference(client)
    assert value["name"].startswith("Reference ")
    response = client.get(value["lenses"]["5x"]["image_url"])
    assert response.status_code == 200 and response.mimetype == "image/png"
    response.close()
    listed = client.get(BASE + "/references", headers=HEADERS).get_json()["sets"]
    assert listed == [value]
    changed = post(
        client,
        "references/update",
        {
            "id": value["id"],
            "expected_revision": value["revision"],
            "name": "Changed",
        },
    )["set"]
    stale = client.post(
        BASE + "/references/delete",
        headers=HEADERS,
        json={
            "id": value["id"],
            "expected_revision": value["revision"],
        },
    )
    assert stale.status_code == 409
    post(
        client, "references/delete", {"id": changed["id"], "expected_revision": changed["revision"]}
    )
    assert client.get(value["lenses"]["5x"]["image_url"]).status_code == 404


@pytest.mark.parametrize("threshold", [None, 42.5])
def test_uploaded_matching_never_calls_device_operations(client, monkeypatch, threshold):
    physical = adapter(client)
    for name in ("move", "command", "capture", "stop", "stop_owned"):
        monkeypatch.setattr(physical, name, lambda *args: pytest.fail("Image match used equipment"))
    monkeypatch.setattr(match_jobs.subprocess, "Popen", completed_process)
    value = reference(client)
    test = post(client, "matching/upload", {"image_base64": encoded()})
    data = start_data(value, test)
    if threshold is not None:
        data["confidence_threshold"] = threshold
    response = client.post(BASE + "/matching/start", headers=HEADERS, json=data)
    assert response.status_code == 202, response.get_json()
    operation = finished(matching_jobs(client), HEADERS["X-MG400-Client"])
    state = client.get(BASE + "/matching/state", headers=HEADERS).get_json()
    assert operation["status"] == "complete"
    assert operation["confidence_threshold"] == (60 if threshold is None else threshold)
    assert state["operation"]["test_image"]["source"] == "upload"
    assert client.get(state["operation"]["report_url"]).get_json()["id"] == operation["id"]
    assert client.get(state["operation"]["reference"]["lens"]["image_url"]).status_code == 200


@pytest.mark.parametrize("threshold", [True, "60", None, -1, 101])
def test_matching_route_rejects_invalid_confidence(client, threshold):
    value = reference(client)
    test = post(client, "matching/upload", {"image_base64": encoded()})
    response = client.post(
        BASE + "/matching/start",
        headers=HEADERS,
        json={**start_data(value, test), "confidence_threshold": threshold},
    )
    assert response.status_code == 400
    assert "Confidence threshold" in response.get_json()["error"]
    assert matching_jobs(client).active is None


def test_matching_existing_raw_capture_does_not_capture_again_or_move(client, monkeypatch):
    post(client, "capture")
    observation = wait(client)["observation"]
    physical = adapter(client)
    physical.position["x"] = 3
    post(client, "capture")
    later = wait(client)["observation"]
    assert later["id"] != observation["id"]
    assert later["position_rotations"] != observation["position_rotations"]
    for name in ("move", "command", "capture", "stop", "stop_owned"):
        monkeypatch.setattr(
            physical, name, lambda *args: pytest.fail("Raw-frame match used equipment")
        )
    monkeypatch.setattr(match_jobs.subprocess, "Popen", completed_process)
    value = reference(client)
    post(
        client,
        "matching/start",
        {
            "reference_id": value["id"],
            "reference_revision": value["revision"],
            "objective": "5x",
            "observation_id": observation["id"],
        },
    )
    operation = finished(matching_jobs(client), HEADERS["X-MG400-Client"])
    assert operation["status"] == "complete"
    assert operation["test_image"]["source"] == "capture"
    assert (
        operation["test_image"]["observation"]["position_rotations"]
        == observation["position_rotations"]
    )
    assert operation["test_image"]["observation"]["image_space"] == "raw"


def test_stop_cancels_match_without_waiting_for_image_upload_lock(client, monkeypatch):
    process = SlowProcess()
    monkeypatch.setattr(match_jobs.subprocess, "Popen", process)
    value = reference(client)
    test = post(client, "matching/upload", {"image_base64": encoded()})
    post(client, "matching/start", start_data(value, test))
    jobs = matching_jobs(client)
    assert process.started.wait(2)
    acquired, release, stopped = threading.Event(), threading.Event(), threading.Event()
    responses = []

    def hold_upload_lock():
        with jobs.lock:
            acquired.set()
            release.wait(3)

    def stop():
        with client.application.test_client() as stop_client:
            responses.append(stop_client.post(BASE + "/stop", json={}, headers=HEADERS))
        stopped.set()

    holder = threading.Thread(target=hold_upload_lock)
    holder.start()
    assert acquired.wait(1)
    stopper = threading.Thread(target=stop)
    stopper.start()
    try:
        assert stopped.wait(0.7), "Native Stop waited for image processing."
        assert process.killed.wait(1)
    finally:
        release.set()
        holder.join(2)
        stopper.join(2)
    assert responses[0].status_code == 200
    assert set(responses[0].get_json()["stop"]) == {"stage", "microscope"}
    assert finished(jobs, HEADERS["X-MG400-Client"])["status"] == "cancelled"


def test_production_large_upload_passes_early_json_limit_on_both_routes(rig):
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("large", "x" * 70_000)
    payload = encoded(image_bytes(pnginfo=metadata))
    assert len(payload) > 65_536
    response = rig.client.post(
        BASE + "/matching/upload", headers=HEADERS, json={"image_base64": payload}
    )
    assert response.status_code == 200, response.get_json()
    value = rig.client.post(BASE + "/references/create", headers=HEADERS, json={}).get_json()["set"]
    response = rig.client.post(
        BASE + "/references/update",
        headers=HEADERS,
        json={
            "id": value["id"],
            "expected_revision": value["revision"],
            "objective": "5x",
            "image_base64": payload,
        },
    )
    assert response.status_code == 200, response.get_json()
    response = rig.client.post(
        BASE + "/references/create", headers=HEADERS, json={"name": "x" * 70_000}
    )
    assert response.status_code == 413
    duplicate = '{"image_base64":"' + payload + '","image_base64":""}'
    response = rig.client.post(
        BASE + "/matching/upload", headers=HEADERS, data=duplicate, content_type="application/json"
    )
    assert response.status_code == 400


@pytest.mark.parametrize(
    "route,payload",
    [
        ("references/create", {"unsupported": True}),
        ("references/update", {"id": "../escape", "expected_revision": "a" * 32}),
        ("matching/upload", {"image_base64": "!!!!"}),
        ("matching/upload", {"image_base64": encoded(b"not an image")}),
        ("matching/upload", []),
        ("matching/cancel", {"command": "move"}),
        (
            "matching/start",
            {"reference_id": "a" * 32, "reference_revision": "b" * 32, "objective": "5x"},
        ),
    ],
)
def test_malformed_matching_requests_are_rejected(client, route, payload):
    response = client.post(BASE + "/" + route, headers=HEADERS, json=payload)
    assert response.status_code == 400, response.get_json()


def test_matching_rejects_invalid_objective_stale_revision_and_other_pages_upload(client):
    value = reference(client)
    test = post(client, "matching/upload", {"image_base64": encoded()})
    payload = start_data(value, test)
    for changes in (
        {"objective": []},
        {"reference_revision": "a" * 32},
        {"reference_id": "a" * 32},
        {"image_id": "../escape"},
    ):
        response = client.post(BASE + "/matching/start", headers=HEADERS, json=payload | changes)
        assert response.status_code == 400, response.get_json()
    response = client.post(
        BASE + "/matching/start", headers={"X-MG400-Client": "another-page"}, json=payload
    )
    assert response.status_code == 400


def test_agent_identity_cannot_manage_references_or_match_images(client):
    client.application.extensions["agent_authority"] = SimpleNamespace(
        authenticate=lambda token: SimpleNamespace(id="test")
    )
    for route, payload in (
        ("references/create", {}),
        ("matching/upload", {"image_base64": encoded()}),
        ("matching/start", {}),
    ):
        response = client.post(
            BASE + "/" + route,
            json=payload,
            headers={
                "X-MG400-Client": "agent-test",
                "Authorization": "Bearer " + "a" * 32,
            },
        )
        assert response.status_code in (400, 403)
