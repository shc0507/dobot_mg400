"""Human routes, immutable raw evidence, and the simulated calibration workflow."""

import copy
import importlib.util
import json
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
XY_POSES = ((2, 2), (2.02, 2), (2.02, 2.02), (2, 2.02))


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


def marked_capture(client, x, y, kind="xy", pixel=None):
    adapter(client).position.update(x=x, y=y)
    post(client, "capture", {"kind": kind})
    frame = wait(client)["observation"]
    dx, dy = x - 2, y - 2
    return post(
        client,
        "calibration/point",
        {
            "observation_id": frame["id"],
            "pixel": pixel or [320 + 800 * dx + 80 * dy, 240 - 40 * dx + 750 * dy],
        },
    )


def calibrate_xy(client):
    post(client, "profile/new", {"kind": "xy", "name": "Chip XY"})
    report = None
    for x, y in XY_POSES:
        report = marked_capture(client, x, y)
    assert report["calibration"]["xy"]["progress"]["5x"]["fit"] is None
    return post(client, "calibration/fit", {"objective": "5x"})


def test_manual_four_points_fit_both_axes_without_commanding_moves(client, monkeypatch):
    physical = adapter(client)
    monkeypatch.setattr(physical, "move", lambda *args: pytest.fail("Automatic calibration move"))
    post(client, "profile/new", {"kind": "xy", "name": "Chip XY"})
    for x, y in XY_POSES[:3]:
        report = marked_capture(client, x, y)
    progress = report["calibration"]["xy"]["progress"]["5x"]
    assert len(progress["points"]) == 3
    assert progress["required_points"] == 4
    assert progress["method"] == "affine_least_squares"
    assert not progress["ready"]
    initial = post(client, "calibration/fit", {"objective": "5x"})
    assert not initial["calibration"]["xy"]["progress"]["5x"]["ready"]
    report = marked_capture(client, *XY_POSES[-1])
    assert not report["calibration"]["xy"]["progress"]["5x"]["ready"]
    report = post(client, "calibration/fit", {"objective": "5x"})
    progress = report["calibration"]["xy"]["progress"]["5x"]
    assert progress["ready"]
    assert len(progress["points"]) == 4
    assert progress["fit"]["matrix_px_per_rotation"][0] == pytest.approx([800, 80])
    assert progress["fit"]["matrix_px_per_rotation"][1] == pytest.approx([-40, 750])
    assert report["position"] == {"x": 2, "y": 2.02, "insert": 5}


def test_xy_save_load_edit_delete_and_copy_preserve_full_points(client):
    report = calibrate_xy(client)
    points = report["calibration"]["xy"]["progress"]["5x"]["points"]
    saved = post(client, "profile/save", {"kind": "xy", "name": "Chip XY"})
    ident = saved["calibration"]["xy"]["draft"]["id"]
    exported = client.get(BASE + "/profile/xy/" + ident, headers=HEADERS).get_json()
    assert exported["schema_version"] == 2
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
    assert edited["calibration"]["xy"]["progress"]["5x"]["fit"] is None
    post(client, "calibration/point-delete", {"objective": "5x", "id": restored[-1]["id"]})
    assert len(state(client)["calibration"]["xy"]["progress"]["5x"]["points"]) == 3
    marked_capture(client, *XY_POSES[-1])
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
    calibrate_xy(client)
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


def test_xy_objective_drafts_and_selections_remain_independent(client):
    identifiers, drafts, exports = {}, {}, {}
    for lens in ("5x", "20x", "50x"):
        post(client, "profile/objective", {"kind": "xy", "objective": lens})
        post(client, "objective", {"objective": lens})
        wait(client)
        for x, y in XY_POSES:
            marked_capture(client, x, y)
        post(client, "calibration/fit", {"objective": lens})
        saved = post(client, "profile/save", {"kind": "xy", "objective": lens})
        draft = saved["calibration"]["xy"]["draft"]
        assert draft["objective"] == lens
        assert set(draft["lenses"]) == {lens}
        drafts[lens], identifiers[lens] = draft, draft["id"]
        exports[lens] = client.get(BASE + "/profile/xy/" + draft["id"], headers=HEADERS).get_json()
        post(client, "profile/select", {"kind": "xy", "objective": lens, "id": draft["id"]})

    assert state(client)["calibration"]["xy"]["selected_ids"] == identifiers
    before_position = state(client)["position"]
    changed = post(client, "profile/objective", {"kind": "xy", "objective": "20x"})
    assert changed["calibration"]["xy"]["draft"] == drafts["20x"]
    assert changed["position"] == before_position
    assert changed["objective"] == "50x"  # Editor choice does not turn the turret.
    point_id = drafts["20x"]["lenses"]["20x"]["points"][0]["id"]
    post(client, "calibration/point-delete", {"objective": "20x", "id": point_id})
    post(client, "profile/save", {"kind": "xy", "objective": "20x"})
    for lens in ("5x", "50x"):
        exported = client.get(BASE + "/profile/xy/" + identifiers[lens], headers=HEADERS)
        assert exported.get_json() == exports[lens]
    cleared = post(client, "profile/select", {"kind": "xy", "objective": "20x", "id": None})
    assert cleared["calibration"]["xy"]["selected_ids"] == {**identifiers, "20x": None}


def test_undefined_conversion_retains_points_and_can_save_draft(client, monkeypatch):
    physical = adapter(client)
    for x, y in XY_POSES:
        marked_capture(client, x, y, pixel=[320, 240 + (y - 2) * 750])
    before = state(client)

    def unexpected(*args, **kwargs):
        pytest.fail("Computing calibration must not command equipment")

    monkeypatch.setattr(physical, "move", unexpected)
    monkeypatch.setattr(physical, "command", unexpected)
    result = post(client, "calibration/fit", {"objective": "5x"})
    progress = result["calibration"]["xy"]["progress"]["5x"]
    assert not progress["ready"]
    assert progress["fit"]["error_code"]
    assert progress["fit"]["error_type"]
    assert progress["fit"]["mitigation"]
    assert progress["points"] == before["calibration"]["xy"]["progress"]["5x"]["points"]
    assert result["position"] == before["position"]
    saved = post(client, "profile/save", {"kind": "xy"})
    assert saved["calibration"]["xy"]["loaded_revision"]


@pytest.mark.parametrize("pixel_error", [10, 100])
def test_high_error_warns_but_profile_can_be_saved_and_selected(client, pixel_error):
    for index, (x, y) in enumerate(XY_POSES):
        marked_capture(
            client,
            x,
            y,
            pixel=[320 + (x - 2) * 800 + (pixel_error if index == 3 else 0), 240 + (y - 2) * 750],
        )
    fitted = post(client, "calibration/fit", {"objective": "5x"})
    fit = fitted["calibration"]["xy"]["progress"]["5x"]["fit"]
    assert fit["max_px"] > 2 and fit["severity"] == "warning" and fit["ready"]
    assert fitted["operation"]["status"] == "completed"
    saved = post(client, "profile/save", {"kind": "xy"})
    ident = saved["calibration"]["xy"]["draft"]["id"]
    selected = post(client, "profile/select", {"kind": "xy", "objective": "5x", "id": ident})
    assert selected["calibration"]["xy"]["selected_ids"]["5x"] == ident


def test_old_paired_editor_request_cannot_be_silently_recorded_as_affine(client):
    post(client, "capture", {"kind": "xy"})
    frame = wait(client)["observation"]
    response = client.post(
        BASE + "/calibration/point",
        json={"observation_id": frame["id"], "pixel": [320, 240], "pair_id": "pair-1", "slot": "a"},
        headers=HEADERS,
    )
    assert response.status_code == 400
    assert not state(client)["calibration"]["xy"]["progress"]["5x"]["points"]


def test_saved_paired_profiles_remain_selectable_without_reinterpreting_points(client):
    from orchestrator.sample_search.calibration_profiles import (
        calculate_profile,
        new_calibration,
        set_points,
    )

    affine = calibrate_xy(client)["calibration"]["xy"]["draft"]
    original = affine["lenses"]["5x"]["points"]
    rows = []
    for pair_index, indexes in enumerate(((0, 2), (1, 3), (0, 2)), 1):
        for slot, index in zip(("a", "b"), indexes, strict=True):
            row = copy.deepcopy(original[index])
            row.pop("image_url", None)
            row.update(
                id=f"legacy-{pair_index}-{slot}",
                observation_id=f"legacy-frame-{pair_index}-{slot}",
                pair_id=f"pair-{pair_index}",
                slot=slot,
            )
            rows.append(row)
    paired = new_calibration("xy", bindings=affine["bindings"], method="paired_axis_average")
    paired = calculate_profile(set_points(paired, "5x", rows), "5x")
    loaded = post(client, "profile/upload", {"kind": "xy", "profile": json.dumps(paired)})
    draft = loaded["calibration"]["xy"]["draft"]
    ident = draft["id"]
    assert draft["schema_version"] == 3
    assert draft["lenses"] == paired["lenses"]
    for path, payload in (
        ("capture", {"kind": "xy"}),
        ("calibration/fit", {"objective": "5x"}),
        ("calibration/point-edit", {"objective": "5x", "id": rows[0]["id"], "pixel": [10, 10]}),
        ("calibration/point-delete", {"objective": "5x", "id": rows[0]["id"]}),
    ):
        response = client.post(BASE + "/" + path, headers=HEADERS, json=payload)
        assert response.status_code == 400
        assert state(client)["calibration"]["xy"]["draft"] == draft
    selected = post(client, "profile/select", {"kind": "xy", "id": ident})
    assert selected["calibration"]["xy"]["selected_id"] == ident
    renamed = post(client, "profile/save", {"kind": "xy", "name": "Earlier paired mapping"})
    assert renamed["calibration"]["xy"]["draft"]["lenses"] == paired["lenses"]
    fresh = post(client, "profile/new", {"kind": "xy"})["calibration"]["xy"]["draft"]
    assert fresh["schema_version"] == 2 and fresh["lenses"] == {}


def test_cannot_record_different_objective_into_xy_profile(client):
    post(client, "profile/objective", {"kind": "xy", "objective": "20x"})
    response = client.post(BASE + "/capture", headers=HEADERS, json={"kind": "xy"})
    assert response.status_code == 400
    assert state(client)["calibration"]["xy"]["progress"]["20x"]["points"] == []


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


def test_removed_automatic_calibration_cannot_start_or_move(client, monkeypatch):
    from orchestrator.web.sample_search import get_sample_search

    before = state(client)
    manager = get_sample_search(client.application.extensions["preview_service"])
    with pytest.raises(ValueError, match="supported acquisition"):
        manager.start("sample-search-test", "automatic/calibrate", {})

    def unexpected(*args, **kwargs):
        pytest.fail("Removed automatic calibration dispatched work")

    monkeypatch.setattr(manager, "start", unexpected)
    response = client.post(
        BASE + "/automatic/calibrate",
        headers=HEADERS,
        json={
            "observation_id": "old-browser-capture",
            "pixel": [320, 240],
            "tolerances": {"probe_return_px": 10, "motion_prediction_px": 12},
        },
    )
    assert response.status_code == 404
    assert manager.active is None
    assert state(client)["position"] == before["position"]
    assert state(client)["calibration"] == before["calibration"]


@pytest.mark.parametrize(
    "route,payload",
    [
        ("capture", {"kind": "xy"}),
        ("autofocus", {}),
        ("objective", {"objective": "5x"}),
        ("calibration/point", {"observation_id": "missing", "pixel": [1, 1]}),
        ("calibration/fit", {"objective": "5x"}),
        ("profile/objective", {"kind": "xy", "objective": "20x"}),
        ("profile/new", {"kind": "xy"}),
        ("profile/new", {"kind": "offset"}),
        ("offset/center", {"observation_id": "missing", "pixel": [1, 1]}),
        ("offset/record", {"objective": "5x"}),
        ("offset/position-delete", {"objective": "5x"}),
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
    post(client, "offset/center", {"observation_id": frame["id"], "pixel": pixel or [320, 240]})
    wait(client)
    return post(client, "offset/record", {"objective": objective})


def select_offset_xy(client):
    from test_sample_search_offset_center import xy_profile

    post(client, "capture", {"kind": "offset"})
    frame = wait(client)["observation"]
    manager = client.application.extensions["preview_service"].sample_search
    for lens in ("5x", "20x", "50x"):
        saved = manager.stores["xy"].save(xy_profile(lens, frame["bindings"]))
        manager.stores["xy"].select(saved["id"], lens)


def test_offset_positions_are_independent_from_xy_draft(client):
    select_offset_xy(client)
    post(client, "profile/new", {"kind": "xy", "name": "Keep XY"})
    xy = state(client)["calibration"]["xy"]["draft"]
    post(client, "profile/new", {"kind": "offset", "name": "Offsets"})
    offset_capture(client, "5x", 2, 2)
    offset_capture(client, "20x", 2.01, 1.98)
    report = offset_capture(client, "50x", 2.02, 1.97)
    progress = report["calibration"]["offset"]["progress"]
    for objective in ("20x", "50x"):
        assert progress[objective]["ready"]
    assert report["calibration"]["offset"]["complete"]
    assert report["calibration"]["xy"]["draft"] == xy
    saved = post(client, "profile/save", {"kind": "offset"})
    ident = saved["calibration"]["offset"]["draft"]["id"]
    exported = client.get(BASE + "/profile/offset/" + ident, headers=HEADERS).get_json()
    assert len(exported["positions"]) == 3
    deleted = post(client, "offset/position-delete", {"objective": "20x"})
    assert deleted["calibration"]["offset"]["positions"]["20x"] is None
    assert not deleted["calibration"]["offset"]["progress"]["20x"]["ready"]


def test_offset_position_edit_route_updates_draft_without_control_or_motion(client):
    original = post(client, "offset/record", {"objective": "5x"})["calibration"]["offset"][
        "positions"
    ]["5x"]
    synthetic = adapter(client)
    synthetic.owns = lambda _page: False
    requests = []

    def no_dispatch(*args, **kwargs):
        requests.append((args, kwargs))
        raise AssertionError("Editing calibration values must not dispatch equipment commands.")

    synthetic.capture = synthetic.move = synthetic.command = no_dispatch
    changed = post(
        client,
        "offset/position-edit",
        {"objective": "5x", "position_rotations": {"x": 2.5, "y": 3.5}},
    )
    value = changed["calibration"]["offset"]
    assert value["positions"]["5x"]["source"] == "operator_edit"
    assert value["positions"]["5x"]["original_position_rotations"] == original["position_rotations"]
    assert value["positions"]["5x"]["position_rotations"]["x"] == 2.5
    assert not requests and not value["complete"]


def test_offset_value_edit_route_updates_relative_values_without_moving(client):
    post(client, "offset/record", {"objective": "5x"})
    post(client, "objective", {"objective": "20x"})
    wait(client)
    adapter(client).position.update(x=2.01, y=1.98)
    post(client, "offset/record", {"objective": "20x"})
    before = state(client)["calibration"]["offset"]["positions"]
    synthetic = adapter(client)
    synthetic.owns = lambda _page: False

    def no_dispatch(*args, **kwargs):
        raise AssertionError("Editing offsets must not dispatch equipment commands.")

    synthetic.capture = synthetic.move = synthetic.command = no_dispatch
    changed = post(
        client,
        "offset/value-edit",
        {"objective": "20x", "reference_objective": "5x", "offset_rotations": [-0.1, 0.2]},
    )
    value = changed["calibration"]["offset"]
    assert value["progress"]["20x"]["offset_rotations"] == pytest.approx([-0.1, 0.2])
    assert value["positions"]["5x"] == before["5x"]
    assert (
        value["positions"]["20x"]["original_position_rotations"]
        == before["20x"]["position_rotations"]
    )


def test_50x_value_edit_route_requires_sequential_reference_and_uses_20x_position(client):
    for lens, x, y in (("5x", 1, 2), ("20x", 1.1, 2.2), ("50x", 1.4, 2.5)):
        post(client, "objective", {"objective": lens})
        wait(client)
        adapter(client).position.update(x=x, y=y)
        post(client, "offset/record", {"objective": lens})
    before = state(client)["calibration"]["offset"]["draft"]
    for reference in (None, "5x"):
        payload = {"objective": "50x", "offset_rotations": [0.2, -0.1]}
        if reference is not None:
            payload["reference_objective"] = reference
        response = client.post(BASE + "/offset/value-edit", json=payload, headers=HEADERS)
        assert response.status_code == 400
        assert "Refresh the page" in response.get_data(as_text=True)
        assert state(client)["calibration"]["offset"]["draft"] == before
    changed = post(
        client,
        "offset/value-edit",
        {"objective": "50x", "reference_objective": "20x", "offset_rotations": [0.2, -0.1]},
    )["calibration"]["offset"]
    assert changed["positions"]["50x"]["position_rotations"] == pytest.approx(
        {"x": 1.3, "y": 2.1, "insert": 5}
    )
    assert changed["progress"]["50x"]["reference_objective"] == "20x"
    assert changed["progress"]["50x"]["offset_rotations"] == pytest.approx([0.2, -0.1])


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"objective": "20x"},
        {"objective": "5x", "offset_rotations": [0, 0]},
        {"objective": "20x", "offset_rotations": [1, 2], "source": "operator_record"},
        {"objective": "20x", "offset_rotations": ["1", 2]},
    ],
)
def test_offset_value_edit_route_rejects_invalid_payload_without_mutating(client, payload):
    before = state(client)["calibration"]["offset"]["draft"]
    response = client.post(BASE + "/offset/value-edit", json=payload, headers=HEADERS)
    assert response.status_code == 400
    assert state(client)["calibration"]["offset"]["draft"] == before


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"objective": "5x"},
        {"objective": "5x", "position_rotations": {"x": 1, "y": 2, "insert": 3}},
        {"objective": "5x", "position_rotations": {"x": 1, "y": 2}, "source": "operator_record"},
        {"objective": "5x", "position_rotations": {"x": "1", "y": 2}},
    ],
)
def test_offset_position_edit_route_rejects_missing_extra_or_non_numeric_fields(client, payload):
    post(client, "offset/record", {"objective": "5x"})
    before = state(client)["calibration"]["offset"]["draft"]
    response = client.post(BASE + "/offset/position-edit", json=payload, headers=HEADERS)
    assert response.status_code == 400
    assert state(client)["calibration"]["offset"]["draft"] == before


def test_offset_center_outside_ten_pixels_starts_async_motion_and_consumes_capture(client):
    select_offset_xy(client)
    post(client, "profile/new", {"kind": "offset"})
    post(client, "capture", {"kind": "offset"})
    frame = wait(client)["observation"]
    response = client.post(
        BASE + "/offset/center",
        headers=HEADERS,
        json={"observation_id": frame["id"], "pixel": [331, 240]},
    )
    assert response.status_code == 202
    result = wait(client)
    assert result["observation"] is None
    assert result["operation"]["centering"]["selected_pixel"] == [331, 240]
    duplicate = client.post(
        BASE + "/offset/center",
        headers=HEADERS,
        json={"observation_id": frame["id"], "pixel": [331, 240]},
    )
    assert duplicate.status_code in (400, 409)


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
