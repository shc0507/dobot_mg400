"""Constant spacing is explicit; retired adaptive settings cannot dispatch."""

import pytest
from test_console_sample_search import BASE, HEADERS
from test_console_sample_search_scan import scan_client as scan_client


@pytest.mark.parametrize("spacing", [200, 500, 800])
def test_scan_plan_and_start_forward_constant_spacing(scan_client, spacing):
    client, _, _, calls = scan_client
    plan = {
        "window_profile_id": "window",
        "window_profile_revision": "window-rev",
        "step_px": spacing,
    }
    response = client.post(BASE + "/scan/plan", headers=HEADERS, json=plan)
    assert response.status_code == 200
    assert calls.pop() == ("plan", HEADERS["X-MG400-Client"], plan)
    start = {**plan, "reference_id": "ref", "reference_revision": "revision"}
    response = client.post(BASE + "/scan/start", headers=HEADERS, json=start)
    assert response.status_code == 202
    assert calls == [("start", HEADERS["X-MG400-Client"], start)]


@pytest.mark.parametrize("route", ["plan", "start"])
def test_removed_adaptive_setting_is_rejected_before_dispatch(scan_client, route):
    client, _, _, calls = scan_client
    data = {
        "window_profile_id": "window",
        "window_profile_revision": "window-rev",
        "scan_pace": 5,
    }
    if route == "start":
        data.update(reference_id="ref", reference_revision="revision")
    response = client.post(BASE + "/scan/" + route, headers=HEADERS, json=data)
    assert response.status_code == 400
    assert calls == []


def test_removed_coordinate_preview_route_dispatches_nothing(scan_client):
    client, _, _, calls = scan_client
    response = client.post(BASE + "/coordinates/preview", headers=HEADERS, json={"point": [1, 2]})
    assert response.status_code == 404
    assert calls == []
