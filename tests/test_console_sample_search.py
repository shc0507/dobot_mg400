"""Human routes, immutable raw evidence, and the simulated calibration workflow."""

import importlib.util
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

SPEC = importlib.util.spec_from_file_location(
    "sample_search_preview", Path(__file__).resolve().parents[1] / "scripts/console_preview.py"
)
preview = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(preview)
BASE = "/lab/api/console/ws/sample-search"
HEADERS = {"X-MG400-Client": "sample-search-test"}


@pytest.fixture
def client(tmp_path):
    from orchestrator.sample_search.preview import PreviewAcquisition

    app = preview.create_app(tmp_path)
    # Explicit synthetic pose owner lets route tests place the specimen manually.
    app.extensions["preview_service"].sample_search_adapter = PreviewAcquisition(
        tmp_path / "runs" / "sample-search"
    )
    try:
        yield app.test_client()
    finally:
        app.extensions["preview_close"]()


def post(client, path, data=None):
    response = client.post(BASE + "/" + path, json=data or {}, headers=HEADERS)
    assert response.status_code in (200, 202), response.get_json()
    return response.get_json()


def state(client):
    response = client.get(BASE + "/state", headers=HEADERS)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def wait(client):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        report = state(client)
        if report["operation"]["status"] != "running":
            assert report["operation"]["status"] == "completed", report["operation"]
            return report
        time.sleep(0.01)
    pytest.fail("Simulated acquisition did not finish.")


def test_capture_is_raw_and_downloadable_with_measured_metadata(client):
    assert state(client)["observation"] is None
    post(client, "capture")
    frame = wait(client)["observation"]
    assert frame["demo"] is True
    assert frame["image_space"] == "raw"
    assert frame["position_rotations"] == {"x": 2, "y": 2, "insert": 5}
    assert frame["focus"]["verified"] is False
    response = client.get(frame["image_url"])
    assert response.status_code == 200
    assert response.data.startswith(b"\x89PNG")
    assert client.get(BASE + "/image/not-a-frame").status_code == 400


def adapter(client):
    state(client)
    return client.application.extensions["preview_service"].sample_search.adapter


def marked_capture(client, x, y, kind="xy"):
    adapter(client).position.update(x=x, y=y)
    post(client, "capture", {"kind": kind})
    frame = wait(client)["observation"]
    dx, dy = x - 2, y - 2
    pixel = [320 + 800 * dx + 80 * dy, 240 - 40 * dx + 750 * dy]
    return post(client, "calibration/point", {"observation_id": frame["id"], "pixel": pixel})


def calibrate_xy(client):
    post(client, "profile/new", {"kind": "xy", "name": "Chip XY"})
    report = None
    for x, y in ((2, 2), (2.02, 2), (2, 2.02), (2.02, 2.02)):
        report = marked_capture(client, x, y)
    return report


def test_manual_points_fit_cross_axes_without_commanding_moves(client, monkeypatch):
    physical = adapter(client)
    monkeypatch.setattr(physical, "move", lambda *args: pytest.fail("Automatic calibration move"))
    post(client, "profile/new", {"kind": "xy", "name": "Chip XY"})
    for x, y in ((2, 2), (2.02, 2), (2, 2.02)):
        report = marked_capture(client, x, y)
    progress = report["calibration"]["xy"]["progress"]["5x"]
    assert len(progress["points"]) == 3
    assert not progress["ready"]
    report = marked_capture(client, 2.02, 2.02)
    progress = report["calibration"]["xy"]["progress"]["5x"]
    assert progress["ready"]
    assert len(progress["points"]) == 4
    assert progress["fit"]["matrix_px_per_rotation"][0] == pytest.approx([800, 80])
    assert progress["fit"]["matrix_px_per_rotation"][1] == pytest.approx([-40, 750])
    assert report["position"] == {"x": 2.02, "y": 2.02, "insert": 5}


def test_xy_save_load_edit_delete_and_copy_preserve_full_points(client):
    report = calibrate_xy(client)
    points = report["calibration"]["xy"]["progress"]["5x"]["points"]
    saved = post(client, "profile/save", {"kind": "xy", "name": "Chip XY"})
    ident = saved["calibration"]["xy"]["draft"]["id"]
    exported = client.get(BASE + "/profile/xy/" + ident, headers=HEADERS).get_json()
    assert exported["lenses"]["5x"]["fit"]["matrix_px_per_rotation"][0] == pytest.approx([800, 80])
    post(client, "profile/new", {"kind": "xy", "name": "Another"})
    loaded = post(client, "profile/load", {"kind": "xy", "id": ident})
    restored = loaded["calibration"]["xy"]["progress"]["5x"]["points"]
    assert restored == points
    first = restored[0]
    edited = post(
        client,
        "calibration/point-edit",
        {
            "objective": "5x",
            "id": first["id"],
            "pixel": [first["pixel"][0] + 0.1, first["pixel"][1]],
        },
    )
    assert edited["calibration"]["xy"]["progress"]["5x"]["points"][0]["pixel"] != first["pixel"]
    post(client, "calibration/point-delete", {"objective": "5x", "id": restored[-1]["id"]})
    assert len(state(client)["calibration"]["xy"]["progress"]["5x"]["points"]) == 3
    marked_capture(client, 2.02, 2.02)
    revision = loaded["calibration"]["xy"]["loaded_revision"]
    changed = post(
        client, "profile/save", {"kind": "xy", "name": "Renamed", "expected_revision": revision}
    )
    assert changed["calibration"]["xy"]["draft"]["id"] == ident
    stale = client.post(
        BASE + "/profile/save",
        headers=HEADERS,
        json={
            "kind": "xy",
            "name": "Stale",
            "expected_revision": revision,
        },
    )
    assert stale.status_code in (400, 409)
    copied = post(client, "profile/save", {"kind": "xy", "name": "Copy", "as_new": True})
    assert copied["calibration"]["xy"]["draft"]["id"] != ident
    assert len(copied["calibration"]["xy"]["progress"]["5x"]["points"]) == 4
    post(client, "profile/delete", {"kind": "xy", "id": ident})
    assert client.get(BASE + "/profile/xy/" + ident, headers=HEADERS).status_code in (400, 404)


def test_profile_selection_does_not_replace_independent_drafts(client):
    post(client, "profile/new", {"kind": "xy", "name": "Saved XY"})
    saved = post(client, "profile/save", {"kind": "xy"})
    ident = saved["calibration"]["xy"]["draft"]["id"]
    post(client, "profile/new", {"kind": "xy", "name": "Unsaved XY"})
    post(client, "profile/new", {"kind": "offset", "name": "Unsaved offsets"})
    before = state(client)["calibration"]
    selected = post(client, "profile/select", {"kind": "xy", "id": ident})["calibration"]
    assert selected["xy"]["selected_id"] == ident
    assert selected["xy"]["draft"] == before["xy"]["draft"]
    assert selected["offset"]["draft"] == before["offset"]["draft"]
    cleared = post(client, "profile/select", {"kind": "xy", "id": None})
    assert cleared["calibration"]["xy"]["selected_id"] is None


def test_capture_without_kind_cannot_add_xy_point(client):
    post(client, "profile/new", {"kind": "xy"})
    post(client, "capture")
    frame = wait(client)["observation"]
    response = client.post(
        BASE + "/calibration/point",
        headers=HEADERS,
        json={"observation_id": frame["id"], "pixel": [320, 240]},
    )
    assert response.status_code in (400, 409)


@pytest.mark.parametrize("kind", ["xy", "offset"])
def test_profile_upload_requires_supported_schema(client, kind):
    response = client.post(
        BASE + "/profile/upload",
        headers=HEADERS,
        json={"kind": kind, "profile": '{"schema_version":99}'},
    )
    assert response.status_code == 400


def test_stop_needs_no_control_and_reports_both_devices(client):
    report = client.post(BASE + "/stop", json={}).get_json()
    assert set(report["stop"]) == {"stage", "microscope"}
    assert all(row["outcome"] == "confirmed" for row in report["stop"].values())


@pytest.mark.parametrize(
    "route",
    ["registration/start", "registration/move", "registration/point", "registration/center"],
)
def test_old_scripted_registration_routes_are_absent(client, route):
    before = state(client)["position"]
    response = client.post(BASE + "/" + route, headers=HEADERS, json={})
    assert response.status_code == 404
    assert state(client)["position"] == before


def test_unknown_capture_fields_do_not_move(client):
    original = state(client)["position"]
    bad = client.post(BASE + "/capture", headers=HEADERS, json={"move": True})
    assert bad.status_code == 400
    assert state(client)["position"] == original


@pytest.mark.parametrize(
    "route,payload",
    [
        ("capture", {"kind": "xy"}),
        ("autofocus", {}),
        ("objective", {"objective": "5x"}),
        ("calibration/point", {"observation_id": "missing", "pixel": [1, 1]}),
        ("profile/new", {"kind": "xy"}),
        ("profile/new", {"kind": "offset"}),
        ("offset/center", {"observation_id": "missing", "pixel": [1, 1]}),
    ],
)
def test_agent_identity_cannot_use_human_operations(client, route, payload):
    client.application.extensions["agent_authority"] = SimpleNamespace(
        authenticate=lambda token: SimpleNamespace(id="test")
    )
    response = client.post(
        BASE + "/" + route,
        json=payload,
        headers={"X-MG400-Client": "agent-test", "Authorization": "Bearer " + "a" * 32},
    )
    assert response.status_code in (400, 403)
    assert state(client)["operation"]["status"] != "running"


def test_agent_stop_remains_independent(client):
    response = client.post(BASE + "/stop", json={}, headers={"X-MG400-Client": "agent-test"})
    assert response.status_code == 200
    assert set(response.get_json()["stop"]) == {"stage", "microscope"}


def offset_capture(client, objective, x, y, pixel=None):
    post(client, "objective", {"objective": objective})
    wait(client)
    adapter(client).position.update(x=x, y=y)
    post(client, "capture", {"kind": "offset"})
    frame = wait(client)["observation"]
    return post(
        client, "offset/center", {"observation_id": frame["id"], "pixel": pixel or [320, 240]}
    )


def test_offset_trials_and_pairs_are_independent_from_xy_draft(client):
    post(client, "profile/new", {"kind": "xy", "name": "Keep XY"})
    xy = state(client)["calibration"]["xy"]["draft"]
    post(client, "profile/new", {"kind": "offset", "name": "Offsets"})
    for base in (2, 2.1):
        offset_capture(client, "5x", base, base)
        offset_capture(client, "20x", base + 0.01, base - 0.02)
        report = offset_capture(client, "50x", base + 0.02, base - 0.03)
    progress = report["calibration"]["offset"]["progress"]
    for objective in ("20x", "50x"):
        assert progress[objective]["offset_count"] == 2
        assert progress[objective]["ready"]
    assert report["calibration"]["xy"]["draft"] == xy
    saved = post(client, "profile/save", {"kind": "offset"})
    ident = saved["calibration"]["offset"]["draft"]["id"]
    exported = client.get(BASE + "/profile/offset/" + ident, headers=HEADERS).get_json()
    assert len(exported["lenses"]["20x"]["pairs"]) == 2
    deleted = post(client, "offset/pair-delete", {"objective": "20x", "index": 0})
    assert deleted["calibration"]["offset"]["progress"]["20x"]["offset_count"] == 1
    assert not deleted["calibration"]["offset"]["progress"]["20x"]["ready"]


def test_offset_center_outside_ten_pixels_is_rejected(client):
    post(client, "profile/new", {"kind": "offset"})
    post(client, "capture", {"kind": "offset"})
    frame = wait(client)["observation"]
    response = client.post(
        BASE + "/offset/center",
        headers=HEADERS,
        json={"observation_id": frame["id"], "pixel": [331, 240]},
    )
    assert response.status_code in (400, 409)


def test_legacy_import_creates_independent_copies_and_keeps_original(client):
    from test_sample_search_registration import profile

    state(client)
    manager = client.application.extensions["preview_service"].sample_search
    legacy = manager.store.save(profile())
    ident = legacy["id"]
    original = manager.store.export(ident)
    imported = {}
    for kind in ("xy", "offset"):
        report = post(client, "profile/import-legacy", {"kind": kind, "id": ident})
        draft = report["calibration"][kind]["draft"]
        assert draft["kind"] == kind
        assert draft["id"] != ident
        assert manager.store.export(ident) == original
        imported[kind] = draft["id"]
    assert imported["xy"] != imported["offset"]
