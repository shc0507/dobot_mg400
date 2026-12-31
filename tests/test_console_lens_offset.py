"""Manual Furnace lens corrections use saved offsets and the current encoder pose."""

import threading

import pytest
from test_console_sample_search import HEADERS
from test_console_sample_search import client as client
from test_sample_search_offset_center import CenterAdapter
from test_sample_search_offset_positions import record

from orchestrator.sample_search.calibration_profiles import (
    edit_offset_value,
    new_calibration,
    set_offset_pairs,
)
from orchestrator.web.sample_search import get_sample_search

URL = "/lab/api/console/ws/process/microscope/lens-offset"


def test_timed_move_feedback_uses_the_simulated_stage(client):
    console = client.application.extensions["preview_service"].console
    current = console.read("stage", "api/state")
    feedback = console.read("stage", "api/state", timeout=1)
    assert current["instance"] and feedback["instance"] == current["instance"]
    assert len(feedback["motors"]) == 3


@pytest.fixture
def rig(client):
    service = client.application.extensions["preview_service"]
    adapter = service.sample_search_adapter = CenterAdapter()
    manager = get_sample_search(service)
    for lens, x, y in (("5x", 1, 2), ("20x", 1.25, 1.875), ("50x", 1.125, 2.375)):
        record((manager, adapter), lens, x, y)
    saved = manager.mutate("page", "profile/save", {"kind": "offset"})
    adapter.position.update(x=4, y=6)
    return manager, adapter, saved["calibration"]["offset"]["draft"]


def correction(profile, source="5x", destination="20x"):
    return {
        "profile_id": profile["id"],
        "profile_revision": profile["revision"],
        "source_objective": source,
        "destination_objective": destination,
    }


def status(client, headers=HEADERS):
    response = client.get(URL, headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def finish(client, manager):
    job = manager.active
    if job:
        job["thread"].join(3)
        assert not job["thread"].is_alive()
    report = status(client)
    assert not report["busy"]
    return report["operation"]


def test_furnace_lists_signed_changes_without_exposing_calibration_records(client, rig):
    manager, adapter, saved = rig
    store = manager.stores["offset"]
    store.select(saved["id"])
    draft = store.save(new_calibration("offset"))
    report = status(client)
    assert report["demo"] and not report["busy"]
    assert report["operation"]["status"] == "idle"
    assert report["selected_id"] == saved["id"]
    profiles = {p["id"]: p for p in report["profiles"]}
    assert not profiles[draft["id"]]["complete"] and profiles[draft["id"]]["changes"] == []
    profile = profiles[saved["id"]]
    assert set(profile) == {"id", "revision", "name", "complete", "changes"}
    assert profile["complete"] and profile["revision"] == saved["revision"]
    changes = {
        (c["source_objective"], c["destination_objective"]): c["offset_rotations"]
        for c in profile["changes"]
    }
    assert len(changes) == 6
    assert changes["20x", "50x"] == {"x": -0.125, "y": 0.5}
    assert changes["50x", "5x"] == {"x": -0.125, "y": -0.375}
    assert adapter.moves == adapter.commands == adapter.stops == []


@pytest.mark.parametrize(
    "source,destination,x,y",
    [("5x", "20x", 4.25, 5.875), ("50x", "20x", 4.125, 5.5), ("5x", "50x", 4.125, 6.375)],
)
def test_one_xy_move_from_live_pose_preserves_selection(client, rig, source, destination, x, y):
    manager, adapter, saved = rig
    store = manager.stores["offset"]
    other = store.save(edit_offset_value(saved, "20x", [1, 1]), as_new=True)
    store.select(other["id"])
    move = adapter.move

    def settle_near_target(page, target, check):
        move(page, target, check)
        adapter.position["x"] -= 1 / 4096

    adapter.move = settle_near_target
    data = correction(saved, source, destination)
    response = client.post(URL, headers=HEADERS, json=data)
    assert response.status_code == 202, response.get_json()
    assert response.get_json()["selected_id"] == other["id"]
    result = finish(client, manager)
    assert result["status"] == "completed", result
    assert data.items() <= result.items()
    assert adapter.moves == [{"x": x, "y": y}]
    assert result["requested_target_rotations"] == adapter.moves[0]
    assert result["measured_position_rotations"] == {"x": x - 1 / 4096, "y": y, "insert": 3}
    assert adapter.commands == adapter.stops == [] and adapter.serial == 0
    assert store.selected() == other and store.load(saved["id"]) == saved


def test_legacy_offsets_share_a_5x_origin(client, rig):
    manager, adapter, _ = rig
    bindings = adapter.capture("page", lambda: None)["bindings"]
    old = new_calibration("offset")
    old.update(schema_version=1, bindings=bindings | {"insert_rotations": 3}, lenses={})
    old.pop("positions")
    for lens, point in (("20x", [1.25, 1.875]), ("50x", [1.125, 2.375])):
        old = set_offset_pairs(old, lens, [{"base_5x_rotations": [1, 2], "lens_rotations": point}])
    store = manager.stores["offset"]
    saved = store.save(old)
    response = client.post(URL, headers=HEADERS, json=correction(saved, "20x", "50x"))
    assert response.status_code == 202, response.get_json()
    assert finish(client, manager)["status"] == "completed"
    assert adapter.moves == [{"x": 3.875, "y": 6.5}]
    assert store.load(saved["id"]) == saved


def test_rejects_missing_identity_invalid_pairs_arbitrary_offsets_and_drafts(client, rig):
    manager, adapter, saved = rig
    store = manager.stores["offset"]
    data = correction(saved)
    assert client.post(URL, json=data).status_code == 400
    for invalid in (
        {k: v for k, v in data.items() if k != "profile_revision"},
        data | {"offset_rotations": {"x": 1, "y": 1}},
        data | {"source_objective": "10x"},
        data | {"destination_objective": "5x"},
        correction(store.save(new_calibration("offset"))),
    ):
        assert client.post(URL, headers=HEADERS, json=invalid).status_code == 400
    assert adapter.moves == adapter.commands == adapter.stops == []


@pytest.mark.parametrize("reason", ["control", "bounds", "changed"])
def test_refusals_explain_why_no_move_was_sent(client, rig, reason):
    manager, adapter, saved = rig
    if reason == "control":
        adapter.control = False
    elif reason == "bounds":
        adapter.position["x"] = 9.9
    else:
        manager.stores["offset"].save(saved)
    response = client.post(URL, headers=HEADERS, json=correction(saved))
    assert response.status_code == 400
    assert reason in response.get_json()["error"]
    assert adapter.moves == adapter.commands == adapter.stops == []


@pytest.mark.parametrize("change", [{"id": "newer"}, {"digest": "newer"}])
def test_offsets_apply_after_a_new_turret_calibration(client, rig, change):
    manager, adapter, saved = rig
    microscope = adapter.microscope()
    microscope["turret_profile"].update(change)
    adapter.microscope = lambda: microscope
    assert client.post(URL, headers=HEADERS, json=correction(saved)).status_code == 202
    assert finish(client, manager)["status"] == "completed"
    assert len(adapter.moves) == 1 and not adapter.stops


def test_concurrent_move_is_refused_and_reference_change_interrupts_correction(client, rig):
    manager, adapter, saved = rig
    entered, release = threading.Event(), threading.Event()
    move = adapter.move

    def blocked(page, target, check):
        entered.set()
        assert release.wait(3)
        move(page, target, check)

    adapter.move = blocked
    data = correction(saved)
    try:
        assert client.post(URL, headers=HEADERS, json=data).status_code == 202
        assert entered.wait(2)
        assert status(client)["operation"]["status"] == "running"
        other = status(client, {"X-MG400-Client": "other-page"})
        assert other["busy"] and other["operation"]["status"] == "idle"
        assert client.post(URL, headers=HEADERS, json=data).status_code == 400
        adapter.revision += 1
    finally:
        release.set()
    result = finish(client, manager)
    assert result["status"] == "failed" and "reference" in result["message"]
    assert adapter.moves == [] and adapter.stops == ["stage", "microscope"]
