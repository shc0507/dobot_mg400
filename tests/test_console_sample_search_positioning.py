"""Saved-target routes accept identities and expose retained, confined image evidence."""

import copy

import pytest
from test_console_preview import fast_stage as fast_stage
from test_console_sample_search import BASE, HEADERS
from test_console_sample_search_scan import scan_client as scan_client


@pytest.mark.parametrize("objective", ["5x", "20x", "50x"])
def test_positioning_routes_pass_saved_identities_to_one_operation(scan_client, objective):
    client, _, scan, calls = scan_client
    if objective == "5x":
        route, method = "center-candidate", "center_candidate"
        data = {"id": "a" * 32, "observation_id": "b" * 32}
    else:
        route, method = "center-5x", "center_5x"
        data = {
            "id": "a" * 32,
            "objective": objective,
            "offset_profile_id": "offset-profile",
            "offset_profile_revision": "offset-revision",
        }
    setattr(scan, method, lambda page, data: calls.append((method, page, data)) or scan.state(page))
    response = client.post(BASE + "/scan/" + route, headers=HEADERS, json=data)
    assert response.status_code == 202, response.get_json()
    assert calls == [(method, HEADERS["X-MG400-Client"], data)]
    assert response.get_json()["run"]["report_url"].endswith("a" * 32 + "/report.json")


@pytest.mark.parametrize("route", ["center-candidate", "center-5x", "center-parent"])
def test_positioning_routes_require_client_and_exact_identity_fields(scan_client, route):
    client, _, scan, calls = scan_client
    if route == "center-candidate":
        data = {"id": "a" * 32, "observation_id": "b" * 32}
    else:
        data = {
            "id": "a" * 32,
            "objective": "50x",
            "offset_profile_id": "profile",
            "offset_profile_revision": "revision",
        }
    method = route.replace("-", "_")
    setattr(scan, method, lambda page, data: calls.append((method, page, data)) or scan.state(page))
    url = BASE + "/scan/" + route
    assert client.post(url, json=data).status_code == 400
    for field in data:
        assert (
            client.post(
                url,
                headers=HEADERS,
                json={key: value for key, value in data.items() if key != field},
            ).status_code
            == 400
        )
    for field, value in (("x", 0), ("target_rotations", {"x": 1, "y": 2}), ("skip_faults", True)):
        response = client.post(url, headers=HEADERS, json={**data, field: value})
        assert response.status_code == 400
    assert calls == []


@pytest.mark.parametrize("objective", ["20x", "50x"])
def test_center_parent_route_passes_saved_parent_and_offset_identities(scan_client, objective):
    client, _, scan, calls = scan_client
    data = {
        "id": "a" * 32,
        "objective": objective,
        "offset_profile_id": "profile",
        "offset_profile_revision": "revision",
    }
    scan.center_parent = lambda page, value: calls.append((page, value)) or scan.state(page)
    response = client.post(BASE + "/scan/center-parent", headers=HEADERS, json=data)
    assert response.status_code == 202, response.get_json()
    assert calls == [(HEADERS["X-MG400-Client"], data)]


def test_positioning_route_returns_native_refusal_without_starting_scan(scan_client):
    client, _, scan, calls = scan_client

    def refused(page, data):
        raise ValueError("Stage X target exceeds calibrated bounds.")

    scan.center_candidate = refused
    response = client.post(
        BASE + "/scan/center-candidate",
        headers=HEADERS,
        json={"id": "a" * 32, "observation_id": "b" * 32},
    )
    assert response.status_code == 400
    assert "calibrated bounds" in response.get_json()["error"]
    assert calls == []


def test_selected_target_view_has_safe_artifact_links_without_mutating_saved_evidence(scan_client):
    client, _, scan, _ = scan_client
    saved = scan.state("page")
    saved["run"]["target_choice"] = {
        "status": "positioned",
        "observation_id": "b" * 32,
        "view": {"artifact": "b" * 32 + ".png"},
    }
    saved["runs_by_objective"] = {"5x": copy.deepcopy(saved["run"])}
    snapshot = copy.deepcopy(saved)
    scan.state = lambda page: saved
    result = client.get(BASE + "/scan/state", headers=HEADERS).get_json()
    for run in (result["run"], result["runs_by_objective"]["5x"]):
        view = run["target_choice"]["view"]
        assert view["image_url"] == BASE + "/scan/artifact/" + "a" * 32 + "/" + "b" * 32 + ".png"
        assert (
            view["thumbnail_url"] == BASE + "/scan/thumbnail/" + "a" * 32 + "/" + "b" * 32 + ".png"
        )
    assert saved == snapshot
    saved["run"]["target_choice"]["view"] = {"artifact": "../outside.png"}
    result = client.get(BASE + "/scan/state", headers=HEADERS).get_json()
    assert "image_url" not in result["run"]["target_choice"]["view"]
