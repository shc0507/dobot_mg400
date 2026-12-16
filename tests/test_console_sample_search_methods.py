"""Expose explicit search methods and retained alignment evidence through the Console."""

import copy

import pytest
from test_console_preview import fast_stage as fast_stage
from test_console_sample_search import BASE, HEADERS
from test_console_sample_search_scan import scan_client as scan_client


@pytest.mark.parametrize("objective", ["20x", "50x"])
@pytest.mark.parametrize("method", ["full_window", "match_current_view"])
def test_linked_search_routes_pass_selected_method_without_extra_actions(
    scan_client, objective, method
):
    client, _, _, calls = scan_client
    plan = {
        "objective": objective,
        "parent_run_id": "parent",
        "step_px": 200,
        "search_method": method,
    }
    response = client.post(BASE + "/scan/plan", headers=HEADERS, json=plan)
    assert response.status_code == 200, response.get_json()
    assert calls == [("plan", HEADERS["X-MG400-Client"], plan)]
    calls.clear()
    payload = {**plan, "reference_id": "profile", "reference_revision": "revision"}
    response = client.post(BASE + "/scan/start", headers=HEADERS, json=payload)
    assert response.status_code == 202, response.get_json()
    assert calls == [("start", HEADERS["X-MG400-Client"], payload)]


def test_alignment_routes_reject_unrequested_behavior_flags(scan_client):
    client, _, _, calls = scan_client
    payload = {
        "objective": "20x",
        "parent_run_id": "parent",
        "reference_id": "profile",
        "reference_revision": "revision",
        "search_method": "match_current_view",
    }
    for name in ("skip_stage_faults", "auto_switch_lens", "repeat_until_centered"):
        response = client.post(BASE + "/scan/start", headers=HEADERS, json={**payload, name: True})
        assert response.status_code == 400
    assert not calls


def test_alignment_evidence_has_confined_image_links(scan_client):
    client, _, scan, calls = scan_client
    previous = scan.state

    def state(page):
        value = previous(page)
        value["run"]["alignment"] = {
            "phase": "completed",
            "initial_view": {"artifact": "c" * 32 + ".png"},
            "review": {"observation": {"id": "d" * 32, "artifact": "d" * 32 + ".png"}},
        }
        value["runs_by_objective"] = {"20x": copy.deepcopy(value["run"])}
        return value

    scan.state = state
    response = client.get(BASE + "/scan/state", headers=HEADERS)
    assert response.status_code == 200
    result = response.get_json()
    for run in (result["run"], result["runs_by_objective"]["20x"]):
        initial = run["alignment"]["initial_view"]
        review = run["alignment"]["review"]["observation"]
        assert initial["image_url"] == BASE + "/scan/artifact/" + "a" * 32 + "/" + "c" * 32 + ".png"
        assert review["image_url"] == BASE + "/scan/artifact/" + "a" * 32 + "/" + "d" * 32 + ".png"
    assert not calls

    def invalid_state(page):
        value = state(page)
        value["run"]["alignment"]["initial_view"]["artifact"] = "../../private"
        value["run"]["alignment"]["review"]["observation"]["id"] = "../private"
        value["run"]["alignment"]["review"]["observation"]["artifact"] = "../../private"
        return value

    scan.state = invalid_state
    result = client.get(BASE + "/scan/state", headers=HEADERS).get_json()["run"]["alignment"]
    assert "image_url" not in result["initial_view"]
    assert "image_url" not in result["review"]["observation"]
