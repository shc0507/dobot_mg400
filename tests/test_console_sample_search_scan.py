"""Scan routes preserve strict fields, read-only artifacts and independent Stop."""

import time
from types import SimpleNamespace

import pytest
from PIL import Image
from test_console_preview import fast_stage  # noqa: F401
from test_console_sample_search import BASE, HEADERS, preview

from orchestrator.sample_search.scan_records import ScanRecords
from orchestrator.web.sample_search import get_sample_search


@pytest.fixture
def scan_client(tmp_path, monkeypatch):
    app = preview.create_app(tmp_path)
    owner = get_sample_search(app.extensions["preview_service"])
    calls = []
    identifier = "a" * 32
    observation = "b" * 32
    scan = SimpleNamespace(busy=False)
    scan.state = lambda page: {
        "busy": scan.busy,
        "has_control": False,
        "run": {
            "id": identifier,
            "latest_observation": {"id": observation},
            "tiles": [{"artifact": observation + ".png"}],
        },
        "history": [],
    }
    scan.history = lambda: []
    scan.start = lambda page, data: calls.append(("start", page, data))
    scan.plan = lambda page, data: calls.append(("plan", page, data)) or {"total": 6}
    scan.pause = lambda page, ident: calls.append(("pause", page, ident))
    scan.resume = lambda page, ident: calls.append(("resume", page, ident))
    scan.clear = lambda page, ident: calls.append(("clear", page, ident)) or scan.state(page)
    scan.reset_fault_statistics = lambda page: calls.append(("reset_fault_statistics", page))
    scan.cancel = lambda page=None: calls.append(("cancel", page))
    scan.close = lambda: calls.append(("close",))
    owner.scan = scan
    monkeypatch.setattr("orchestrator.web.sample_search_scan.get_scan", lambda manager: scan)
    try:
        yield app.test_client(), owner, scan, calls
    finally:
        app.extensions["preview_close"]()


def test_scan_routes_reject_extra_fields_and_missing_client_before_start(scan_client):
    client, _, _, calls = scan_client
    data = {
        "reference_id": "ref",
        "reference_revision": "rev",
        "window_profile_id": "window",
        "window_profile_revision": "window-rev",
    }
    assert client.post(BASE + "/scan/start", json=data).status_code == 400
    response = client.post(
        BASE + "/scan/start", headers=HEADERS, json={**data, "bypass_limits": True}
    )
    assert response.status_code == 400
    assert calls == []
    response = client.post(BASE + "/scan/start", headers=HEADERS, json=data)
    assert response.status_code == 202
    assert calls == [("start", HEADERS["X-MG400-Client"], data)]
    run = response.get_json()["run"]
    assert run["latest_observation"]["image_url"] == (
        BASE + "/scan/artifact/" + "a" * 32 + "/" + "b" * 32 + ".png"
    )
    assert run["report_url"].endswith("/report.json")
    assert run["tiles"][0]["image_url"] == run["latest_observation"]["image_url"]
    assert response.get_json()["history"] == []
    history = client.get(BASE + "/scan/history", headers=HEADERS).get_json()
    assert history["runs"] == []


def test_active_search_blocks_manual_capture_and_profile_changes(scan_client):
    client, _, scan, _ = scan_client
    scan.busy = True
    for path, data in (("capture", {}), ("profile/new", {"kind": "xy"})):
        response = client.post(BASE + "/" + path, headers=HEADERS, json=data)
        assert response.status_code == 400
        assert "Pause or stop automatic search" in response.get_json()["error"]


@pytest.mark.parametrize("enabled", [False, True])
def test_scan_start_passes_explicit_initial_autofocus_choice(scan_client, enabled):
    client, _, _, calls = scan_client
    data = {
        "reference_id": "ref",
        "reference_revision": "rev",
        "window_profile_id": "window",
        "window_profile_revision": "window-rev",
        "initial_autofocus": enabled,
        "step_px": 200,
    }
    response = client.post(BASE + "/scan/start", headers=HEADERS, json=data)
    assert response.status_code == 202
    assert calls == [("start", HEADERS["X-MG400-Client"], data)]


@pytest.mark.parametrize("threshold", [0, 63.25, 100])
def test_scan_start_accepts_confidence_field_from_browser(scan_client, threshold):
    client, _, _, calls = scan_client
    data = {
        "reference_id": "ref",
        "reference_revision": "rev",
        "window_profile_id": "window",
        "window_profile_revision": "window-rev",
        "confidence_threshold": threshold,
        "step_px": 200,
        "max_seconds": 1800,
        "initial_autofocus": False,
    }
    response = client.post(BASE + "/scan/start", headers=HEADERS, json=data)
    assert response.status_code == 202, response.get_json()
    assert calls == [("start", HEADERS["X-MG400-Client"], data)]


def test_grid_preview_requires_profiles_and_never_starts_equipment(scan_client):
    client, _, _, calls = scan_client
    data = {
        "window_profile_id": "window",
        "window_profile_revision": "window-rev",
        "step_px": 200,
    }
    response = client.post(BASE + "/scan/plan", headers=HEADERS, json=data)
    assert response.status_code == 200 and response.get_json() == {"total": 6}
    assert calls == [("plan", HEADERS["X-MG400-Client"], data)]
    calls.clear()
    for field in ("window_profile_id", "window_profile_revision"):
        missing = {key: value for key, value in data.items() if key != field}
        assert client.post(BASE + "/scan/plan", headers=HEADERS, json=missing).status_code == 400
    for field in ("max_tiles", "centering_tolerance_px", "bypass_limits"):
        assert (
            client.post(BASE + "/scan/plan", headers=HEADERS, json={**data, field: 10}).status_code
            == 400
        )
    assert calls == []


@pytest.mark.parametrize("objective", ["20x", "50x"])
def test_linked_scan_routes_require_parent_instead_of_window(scan_client, objective):
    client, _, _, calls = scan_client
    plan = {"objective": objective, "parent_run_id": "parent", "step_px": 200}
    response = client.post(BASE + "/scan/plan", headers=HEADERS, json=plan)
    assert response.status_code == 200
    assert calls == [("plan", HEADERS["X-MG400-Client"], plan)]
    calls.clear()
    start = {**plan, "reference_id": "profile", "reference_revision": "revision"}
    response = client.post(BASE + "/scan/start", headers=HEADERS, json=start)
    assert response.status_code == 202
    assert calls == [("start", HEADERS["X-MG400-Client"], start)]
    calls.clear()
    for path, data in (("plan", plan), ("start", start)):
        missing = {key: value for key, value in data.items() if key != "parent_run_id"}
        assert client.post(BASE + "/scan/" + path, headers=HEADERS, json=missing).status_code == 400
    assert calls == []


def test_scan_clear_requires_client_and_exact_fields_without_dispatching_stop(scan_client):
    client, _, _, calls = scan_client
    data = {"id": "a" * 32}
    assert client.post(BASE + "/scan/clear", json=data).status_code == 400
    for invalid in ({}, {**data, "restart": True}, {**data, "force": True}):
        response = client.post(BASE + "/scan/clear", headers=HEADERS, json=invalid)
        assert response.status_code == 400
    assert not calls
    response = client.post(BASE + "/scan/clear", headers=HEADERS, json=data)
    assert response.status_code == 200, response.get_json()
    assert calls == [("clear", HEADERS["X-MG400-Client"], data["id"])]


def test_fault_statistics_reset_requires_client_and_empty_body(scan_client):
    client, _, _, calls = scan_client
    route = BASE + "/scan/fault-statistics/reset"
    assert client.post(route, json={}).status_code == 400
    for data in ({"id": "a" * 32}, {"clear_fault": True}, {"force": True}):
        assert client.post(route, headers=HEADERS, json=data).status_code == 400
    assert not calls


def test_fault_statistics_reset_during_search_returns_state_without_device_actions(scan_client):
    client, _, scan, calls = scan_client
    scan.busy = True
    previous = scan.state

    def state(page):
        return {**previous(page), "fault_statistics": {"total": 0, "recovered": 0, "failed": 0}}

    scan.state = state
    response = client.post(BASE + "/scan/fault-statistics/reset", headers=HEADERS, json={})
    assert response.status_code == 200, response.get_json()
    assert calls == [("reset_fault_statistics", HEADERS["X-MG400-Client"])]
    result = response.get_json()
    assert result["busy"] is True
    assert result["fault_statistics"]["total"] == 0
    assert result["run"]["latest_observation"]["image_url"].endswith("b" * 32 + ".png")
    assert result["run"]["report_url"].endswith("/report.json")
    assert result["history"] == []


def test_scan_decorates_survey_images_without_exposing_unchecked_paths(scan_client):
    client, _, scan, calls = scan_client
    previous = scan.state

    def state(page):
        value = previous(page)
        value["run"].update(
            top_candidates=[{"artifact": "b" * 32 + ".png"}, {"artifact": "../../private"}],
            selection={"candidate": {"artifact": "b" * 32 + ".png"}},
            winning_view={"artifact": "b" * 32 + ".png"},
            observations=[{"artifact": "b" * 32 + ".png"}],
        )
        return value

    scan.state = state
    run = client.get(BASE + "/scan/state", headers=HEADERS).get_json()["run"]
    top = run["top_candidates"][0]
    assert "/scan/thumbnail/" in top["thumbnail_url"]
    assert "/scan/artifact/" in top["image_url"]
    assert "thumbnail_url" not in run["top_candidates"][1]
    assert run["selection"]["candidate"]["thumbnail_url"] == top["thumbnail_url"]
    assert run["winning_view"]["image_url"] == top["image_url"]
    assert run["observations"][0]["image_url"] == top["image_url"]
    assert not calls


def test_scan_downloads_are_not_cached_and_stop_working_after_deletion(scan_client, tmp_path):
    client, _, scan, calls = scan_client
    scan.records = ScanRecords(tmp_path / "scans")
    scan.artifact = scan.records.artifact
    identifier, image = "a" * 32, "b" * 32 + ".png"
    reference = tmp_path / "reference.png"
    Image.new("RGB", (16, 16)).save(reference)
    scan.records.create({"id": identifier, "schema_version": 1, "status": "completed"}, reference)
    Image.new("RGB", (16, 16)).save(scan.records.directory(identifier) / image)
    base = f"{BASE}/scan/artifact/{identifier}/"
    links = {
        base + "report.json": "application/json",
        base + "reference.png": "image/png",
        base + image: "image/png",
        f"{BASE}/scan/thumbnail/{identifier}/{image}": "image/jpeg",
    }
    validators = {}
    for url, mime in links.items():
        with client.get(url) as result:
            assert result.status_code == 200 and result.mimetype == mime and result.data
            assert result.cache_control.no_store
            validators[url] = result.headers.get("ETag", "*")
    scan.records.delete(identifier)
    for url, validator in validators.items():
        result = client.get(url, headers={"If-None-Match": validator})
        assert result.status_code in (400, 404, 410)
    assert not calls


def test_scan_stop_needs_no_device_control_and_reports_each_result(scan_client, monkeypatch):
    client, owner, scan, calls = scan_client
    scan.busy = True
    outcomes = [
        {"device": "stage", "outcome": "confirmed"},
        {"device": "microscope", "outcome": "unknown"},
    ]
    monkeypatch.setattr(owner.adapter, "stop", lambda: outcomes)
    response = client.post(BASE + "/scan/stop", headers=HEADERS, json={})
    assert response.status_code == 200
    assert ("cancel", None) in calls
    assert response.get_json()["stop"] == {row["device"]: row for row in outcomes}


@pytest.mark.usefixtures("fast_stage")
def test_default_preview_search_moves_shared_encoder_stage(tmp_path):
    app = preview.create_app(tmp_path)
    try:
        client = app.test_client()
        taken = client.post("/lab/api/console/control/stage/take", headers=HEADERS, json={})
        assert taken.status_code == 200, taken.get_json()
        for motor in ("bottom", "top", "insert"):
            response = client.post(
                "/lab/api/console/command/stage",
                headers=HEADERS,
                json={"action": "calibrate", "params": {"motor": motor, "speed": 0.25}},
            )
            assert response.status_code == 202, response.get_json()
            deadline = time.monotonic() + 20
            while True:
                axes = app.extensions["preview_stage"].state()["motors"]
                axis = next(row for row in axes if row["id"] == motor)
                if axis["positioning_ready"] and axis.get("cooldown", 0) <= 0:
                    break
                assert time.monotonic() < deadline, axis
                client.post("/lab/api/console/heartbeat", json={}, headers=HEADERS)
                time.sleep(0.05)
        owner = get_sample_search(app.extensions["preview_service"])
        adapter = owner.adapter
        before = {row["id"]: row["position_rotations"] for row in adapter.stage()["motors"]}
        target = {"x": before["top"] + 0.01, "y": before["bottom"] + 0.01}
        adapter.move(HEADERS["X-MG400-Client"], target, lambda: None)
        after = {row["id"]: row["position_rotations"] for row in adapter.stage()["motors"]}
        assert after["top"] == pytest.approx(target["x"], abs=0.001)
        assert after["bottom"] == pytest.approx(target["y"], abs=0.001)
        assert after["insert"] == before["insert"]
    finally:
        app.extensions["preview_close"]()
