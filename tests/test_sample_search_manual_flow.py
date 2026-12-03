"""Manual XY calibration flows exercise snapshots and never dispatch stage moves."""

import copy
import threading

import numpy as np
import pytest
from test_sample_search_manager import Adapter, run

from orchestrator.sample_search.calibration_profiles import new_calibration
from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.profiles import RegistrationProfileStore

MATRIX = np.array([[-100.0, 30.0], [20.0, 200.0]])
POSES = [(1.0, 2.0), (1.1, 2.1), (1.2, 2.0), (1.3, 2.1), (0.9, 1.9), (1.05, 2.05)]


@pytest.fixture
def manual(tmp_path):
    adapter = Adapter()
    manager = SampleSearchManager(RegistrationProfileStore(tmp_path), adapter, demo=True)
    yield manager, adapter
    manager.close()
    assert adapter.moves == [], "Calibration must never dispatch automatic stage movement"


def pixel_at(x, y):
    return (np.array([320.0, 240.0]) + MATRIX @ [x - 1, y - 2]).tolist()


def record(manager, adapter, x, y):
    # The owner moves the stage through the separate Motion controls between captures.
    adapter.position.update(x=x, y=y)
    state = run(manager, "capture", {"kind": "xy"})
    assert state["operation"]["status"] == "completed", state["operation"]
    return manager.mutate(
        "page",
        "calibration/point",
        {
            "observation_id": state["observation"]["id"],
            "pixel": pixel_at(x, y),
        },
    )


def six_points(manager, adapter):
    state = None
    for x, y in POSES:
        state = record(manager, adapter, x, y)
    assert state["calibration"]["xy"]["progress"]["5x"]["fit"] is None
    return manager.mutate("page", "calibration/fit", {"objective": "5x"})


def test_four_manual_positions_calibrate_full_affine_mapping(manual):
    manager, adapter = manual
    for index, pose in enumerate(POSES[:4], start=1):
        state = record(manager, adapter, *pose)
        progress = state["calibration"]["xy"]["progress"]["5x"]
        assert progress["fit"] is None
        if index >= 3:
            state = manager.mutate("page", "calibration/fit", {"objective": "5x"})
            assert state["calibration"]["xy"]["progress"]["5x"]["ready"] is (index == 4)
    progress = state["calibration"]["xy"]["progress"]["5x"]
    assert progress["required_points"] == 4
    assert progress["method"] == "affine_least_squares"
    assert np.allclose(progress["fit"]["matrix_px_per_rotation"], MATRIX)
    assert not adapter.commands


def test_manual_moves_between_captures_fit_all_affine_observations(manual):
    manager, adapter = manual
    state = six_points(manager, adapter)
    progress = state["calibration"]["xy"]["progress"]["5x"]
    assert progress["ready"]
    assert progress["fit"]["sample_count"] == 6
    assert np.allclose(progress["fit"]["matrix_px_per_rotation"], MATRIX)
    assert np.allclose(progress["fit"]["matrix_rotations_per_px"], np.linalg.inv(MATRIX))
    assert len({point["observation_id"] for point in progress["points"]}) == 6
    assert [point["position_rotations"]["x"] for point in progress["points"]] == [
        p[0] for p in POSES
    ]
    assert not adapter.commands


def test_edit_delete_add_and_save_copy_keep_deliberate_profile_identity(manual):
    manager, adapter = manual
    six_points(manager, adapter)
    saved = manager.mutate("page", "profile/save", {"kind": "xy", "name": "Manual XY"})
    profile = saved["calibration"]["xy"]["draft"]
    identifier, first_revision = profile["id"], profile["revision"]
    target = profile["lenses"]["5x"]["points"][-1]
    edited_pixel = [target["pixel"][0] + 30, target["pixel"][1]]
    edited = manager.mutate(
        "page",
        "calibration/point-edit",
        {"objective": "5x", "id": target["id"], "pixel": edited_pixel},
    )
    assert not edited["calibration"]["xy"]["progress"]["5x"]["ready"]
    saved_edit = manager.mutate("page", "profile/save", {"kind": "xy"})
    edit_profile = saved_edit["calibration"]["xy"]["draft"]
    assert edit_profile["id"] == identifier and edit_profile["revision"] != first_revision
    deleted = manager.mutate(
        "page", "calibration/point-delete", {"objective": "5x", "id": target["id"]}
    )
    assert len(deleted["calibration"]["xy"]["progress"]["5x"]["points"]) == 5
    assert deleted["calibration"]["xy"]["progress"]["5x"]["fit"] is None
    assert not deleted["calibration"]["xy"]["progress"]["5x"]["ready"]
    restored = record(manager, adapter, *POSES[-1])
    assert not restored["calibration"]["xy"]["progress"]["5x"]["ready"]
    restored = manager.mutate("page", "calibration/fit", {"objective": "5x"})
    assert restored["calibration"]["xy"]["progress"]["5x"]["ready"]
    assert restored["calibration"]["xy"]["progress"]["5x"]["points"][-1]["id"] != target["id"]
    copied = manager.mutate("page", "profile/save", {"kind": "xy", "as_new": True})
    assert copied["calibration"]["xy"]["draft"]["id"] != identifier
    assert manager.stores["xy"].load(identifier) == edit_profile


def test_selecting_profiles_preserves_both_unsaved_drafts(manual):
    manager, adapter = manual
    six_points(manager, adapter)
    manager.mutate("page", "profile/new", {"kind": "offset", "name": "Unsaved offsets"})
    state = run(manager, "capture", {"kind": "offset"})
    manager.mutate(
        "page", "offset/center", {"observation_id": state["observation"]["id"], "pixel": [320, 240]}
    )
    before = manager.state("page")
    drafts = {
        kind: copy.deepcopy(before["calibration"][kind]["draft"]) for kind in ("xy", "offset")
    }
    pending = copy.deepcopy(before["calibration"]["offset"]["pending_center"])
    for kind in ("xy", "offset"):
        profile = manager.stores[kind].save(
            drafts[kind] if kind == "xy" else new_calibration(kind, "Selected saved profile")
        )
        selected = manager.mutate("page", "profile/select", {"kind": kind, "id": profile["id"]})
        assert selected["calibration"][kind]["selected_id"] == profile["id"]
        for section in ("xy", "offset"):
            assert selected["calibration"][section]["draft"] == drafts[section]
        assert selected["calibration"]["offset"]["pending_center"] == pending
    manager.mutate("page", "profile/select", {"kind": "xy", "id": None})
    assert manager.state("page")["calibration"]["xy"]["draft"] == drafts["xy"]


def test_stop_discards_inflight_capture_without_changing_recorded_points(manual):
    manager, adapter = manual
    first = record(manager, adapter, *POSES[0])
    draft = copy.deepcopy(first["calibration"]["xy"]["draft"])
    entered, release = threading.Event(), threading.Event()

    def blocked(check):
        entered.set()
        assert release.wait(3)
        check()

    adapter.capture_hook = blocked
    manager.start("page", "capture", {"kind": "xy"})
    job = manager.active
    assert entered.wait(1)
    try:
        manager.stop()
    finally:
        release.set()
        job["thread"].join(3)
    state = manager.state("page")
    assert not job["thread"].is_alive()
    assert state["observation"] is None
    assert state["operation"]["status"] == "cancelled"
    assert state["calibration"]["xy"]["draft"] == draft


def test_geometry_change_blocks_calibration_but_not_acquisition_capture(manual):
    manager, adapter = manual
    first = record(manager, adapter, *POSES[0])
    before = copy.deepcopy(first["calibration"]["xy"]["draft"])
    capture = adapter.capture

    def different_geometry(page, check):
        value = capture(page, check)
        value["bindings"]["camera_settings"] = {"crop": [0, 0, 640, 480], "binning": [1, 1]}
        return value

    adapter.capture = different_geometry
    failed = run(manager, "capture", {"kind": "xy"})
    assert failed["operation"]["status"] == "failed"
    assert failed["calibration"]["xy"]["draft"] == before
    acquired = run(manager, "capture")
    assert acquired["operation"]["status"] == "completed"
    assert acquired["observation"]["capture_kind"] is None
    assert not acquired["calibration"]["xy"]["draft_compatibility"]["compatible"]
    with pytest.raises(ValueError, match="this calibration page"):
        manager.mutate(
            "page",
            "calibration/point",
            {"observation_id": acquired["observation"]["id"], "pixel": [320, 240]},
        )


def test_native_insert_noise_tolerance_and_large_change_refusal(manual):
    manager, adapter = manual
    record(manager, adapter, *POSES[0])
    adapter.position["insert"] += 1 / 4096
    accepted = record(manager, adapter, *POSES[1])
    assert len(accepted["calibration"]["xy"]["progress"]["5x"]["points"]) == 2
    adapter.position["insert"] += 0.1
    with pytest.raises(ValueError, match="Insert changed"):
        run(manager, "capture", {"kind": "xy"})


def test_draft_save_and_edit_need_no_device_control(manual):
    manager, adapter = manual
    six_points(manager, adapter)
    adapter.control = False
    state = manager.mutate("page", "profile/save", {"kind": "xy"})
    point = state["calibration"]["xy"]["draft"]["lenses"]["5x"]["points"][0]
    changed = manager.mutate(
        "page",
        "calibration/point-edit",
        {"objective": "5x", "id": point["id"], "pixel": point["pixel"]},
    )
    assert not changed["calibration"]["xy"]["progress"]["5x"]["ready"]
    fitted = manager.mutate("page", "calibration/fit", {"objective": "5x"})
    assert fitted["calibration"]["xy"]["progress"]["5x"]["ready"]
    with pytest.raises(ValueError, match="control"):
        run(manager, "capture", {"kind": "xy"})
