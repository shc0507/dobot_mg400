"""Click centering uses saved XY mappings and native motion without visual verification."""

import copy
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from test_sample_search_manager import Adapter, run
from test_sample_search_settlement import Clock

from orchestrator.sample_search.acquisition import LiveAcquisition
from orchestrator.sample_search.calibration_profiles import (
    calculate_profile,
    new_calibration,
    set_points,
    validate_calibration,
)
from orchestrator.sample_search.manager import SampleSearchManager
from orchestrator.sample_search.profiles import RegistrationProfileStore
from orchestrator.transfer_profiles import TransferProfileStore
from orchestrator.web.sample_transfer import SampleTransfer

MATRIX = [[-100.0, 30.0], [20.0, 200.0]]


def xy_profile(lens, bindings, matrix=MATRIX):
    profile = new_calibration("xy", bindings=bindings, objective=lens)
    points = []
    for index, (x, y) in enumerate(((1, 2), (1.1, 2), (1.1, 2.1), (1, 2.1))):
        points.append(
            {
                "id": f"{index + 1:032x}",
                "observation_id": f"{index + 1:032x}",
                "captured_at": 1700000000.0 + index,
                "position_rotations": {"x": x, "y": y, "insert": 3.0},
                "width": 640,
                "height": 480,
                "pixel": (np.array([320, 240]) + np.array(matrix) @ [x - 1, y - 2]).tolist(),
            }
        )
    return calculate_profile(set_points(profile, lens, points), lens)


class CenterAdapter(Adapter):
    def __init__(self):
        super().__init__()
        self.clock = Clock()
        self.sleep = self.clock.sleep
        self.seq = 0

    def stage(self):
        value = super().stage()
        self.seq += 1
        value.update(seq=self.seq, sampled_at=self.clock())
        for axis in value["motors"]:
            axis.update(telemetry_age_ms=0, limit_telemetry_age_ms=0)
        return value


@pytest.fixture
def centering(tmp_path, monkeypatch):
    adapter = CenterAdapter()
    manager = SampleSearchManager(RegistrationProfileStore(tmp_path), adapter, demo=True)
    observation = adapter.capture("page", lambda: None)
    profiles = {
        lens: xy_profile(lens, observation["bindings"], (np.array(MATRIX) * scale).tolist())
        for lens, scale in (("5x", 1), ("20x", 4), ("50x", 10))
    }
    monkeypatch.setattr(manager.stores["xy"], "selected", lambda lens="5x": profiles.get(lens))
    yield manager, adapter, profiles
    manager.close()


def capture(manager, adapter, lens="5x"):
    adapter.lens = {"5x": 0, "20x": 2, "50x": 3}[lens]
    state = run(manager, "capture", {"kind": "offset"})
    assert state["operation"]["status"] == "completed", state["operation"]
    return state["observation"]


def center(manager, observation, pixel=(280, 180)):
    return run(
        manager, "offset/center", {"observation_id": observation["id"], "pixel": list(pixel)}
    )


def test_off_center_click_uses_full_rotated_matrix_and_consumes_source(centering):
    manager, adapter, profiles = centering
    frame = capture(manager, adapter)
    readiness = manager.state("page")["calibration"]["offset"]["centering"]
    assert readiness["ready"] and not readiness.get("warning")
    result = center(manager, frame)
    assert result["operation"]["status"] == "completed", result["operation"]
    expected = np.array([1, 2]) + np.linalg.solve(np.array(MATRIX), [40, 60])
    assert len(adapter.moves) == 1
    assert adapter.moves[0] == pytest.approx(dict(zip(("x", "y"), expected, strict=True)))
    assert adapter.commands == []
    assert result["observation"] is None
    assert not any(result["calibration"]["offset"]["positions"].values())
    proof = result["operation"]["centering"]
    assert proof["centering_assumed"] is True and proof["visually_verified"] is False
    assert proof["source_observation_id"] == frame["id"]
    assert proof["selected_pixel"] == [280, 180]
    assert proof["xy_profile"]["id"] == profiles["5x"]["id"]
    with pytest.raises(ValueError, match="Capture a new image"):
        center(manager, frame)
    assert len(adapter.moves) == 1


@pytest.mark.parametrize(
    ("lens", "saved"),
    [
        ("5x", {"turret_profile_id": "old", "turret_profile_revision": "old-digest"}),
        ("20x", {"turret_profile_revision": "old-digest"}),
        ("50x", {"turret_profile_id": "old"}),
    ],
)
def test_only_rough_centering_can_reuse_xy_from_a_different_turret(centering, lens, saved):
    manager, adapter, profiles = centering
    profiles[lens]["bindings"].update(saved)
    original = copy.deepcopy(profiles[lens])
    frame = capture(manager, adapter, lens)
    calibration = manager.state("page")["calibration"]
    strict = calibration["xy"]["compatibility_by_objective"][lens]
    assert not strict["compatible"] and strict["mismatches"] == sorted(saved)
    readiness = calibration["offset"]["centering"]
    assert readiness["ready"] and readiness["warning"] == "saved_turret_changed"
    assert adapter.moves == []

    result = center(manager, frame)
    assert result["operation"]["status"] == "completed"
    matrix = original["lenses"][lens]["fit"]["matrix_px_per_rotation"]
    expected = np.array([1, 2]) + np.linalg.solve(matrix, [40, 60])
    assert len(adapter.moves) == 1
    assert adapter.moves[0] == pytest.approx(dict(zip(("x", "y"), expected, strict=True)))
    assert result["calibration"]["offset"]["positions"][lens] is None
    proof = result["operation"]["centering"]
    assert proof["source_image"]["bindings"]["turret_profile_id"] == "turret-a"
    assert proof["xy_profile"]["revision"] == original["revision"]
    assert profiles[lens] == original


@pytest.mark.parametrize(
    "change",
    [
        {"turret_profile_id": None},
        {"turret_profile_revision": None},
        {"turret_profile_id": ""},
        {"camera_settings": {"binning": 2}},
        {"stage_reference_revision": None},
    ],
)
def test_old_turret_does_not_excuse_missing_bindings_or_changed_geometry(centering, change):
    manager, adapter, profiles = centering
    frame = capture(manager, adapter)
    bindings = profiles["5x"]["bindings"]
    bindings.update(turret_profile_id="old", turret_profile_revision="old-digest")
    bindings.update(change)
    assert not manager.state("page")["calibration"]["offset"]["centering"]["ready"]
    with pytest.raises(ValueError):
        center(manager, frame)
    assert adapter.moves == []


@pytest.mark.parametrize(
    "change",
    [{"id": "new"}, {"digest": "new-digest"}, {"id": None}, {"digest": None}, {"ready": False}],
)
def test_live_turret_must_still_match_the_capture(centering, change):
    manager, adapter, profiles = centering
    profiles["5x"]["bindings"].update(turret_profile_id="old", turret_profile_revision="old-digest")
    frame = capture(manager, adapter)
    live = adapter.microscope()
    live["turret_profile"].update(change)
    adapter.microscope = lambda: live
    assert not manager.state("page")["calibration"]["offset"]["centering"]["ready"]
    with pytest.raises(ValueError):
        center(manager, frame)
    assert adapter.moves == []


def test_each_actual_lens_uses_its_own_selected_mapping_and_saves_provenance(centering):
    manager, adapter, profiles = centering
    for lens in ("20x", "50x", "5x"):
        frame = capture(manager, adapter, lens)
        result = center(manager, frame)
        assert result["operation"]["status"] == "completed", result["operation"]
        proof = result["operation"]["centering"]
        assert proof["xy_profile"]["id"] == profiles[lens]["id"]
        matrix = profiles[lens]["lenses"][lens]["fit"]["matrix_px_per_rotation"]
        expected = np.array([frame["position_rotations"][a] for a in ("x", "y")])
        expected += np.linalg.solve(matrix, [40, 60])
        assert [proof["requested_target_rotations"][a] for a in ("x", "y")] == pytest.approx(
            expected
        )
        assert result["calibration"]["offset"]["positions"][lens] is None
        adapter.position["x"] += 0.0125  # Human final adjustment after the rough move.
        recorded = manager.mutate("page", "offset/record", {"objective": lens})
        draft = recorded["calibration"]["offset"]["draft"]
        record = draft["positions"][lens]
        assert record["centering"] == proof
        assert record["position_rotations"] == adapter.position
        assert validate_calibration(draft) == draft
    assert recorded["calibration"]["offset"]["complete"]


def test_native_success_records_settled_measured_xy_without_target_comparison(centering):
    manager, adapter, _ = centering
    original_move = adapter.move

    def imprecise(page, target, check):
        original_move(page, target, check)
        adapter.position.update(x=1.25, y=2.5)

    adapter.move = imprecise
    result = center(manager, capture(manager, adapter))
    assert result["operation"]["status"] == "completed", result["operation"]
    proof = result["operation"]["centering"]
    assert proof["measured_position_rotations"] == {"x": 1.25, "y": 2.5, "insert": 3}
    assert result["calibration"]["offset"]["positions"]["5x"] is None
    assert len(adapter.moves) == 1


def test_old_offset_pairs_remain_readable_and_invalid_evidence_is_rejected(centering):
    manager, adapter, _ = centering
    frame = capture(manager, adapter)
    base = center(manager, frame)["operation"]["centering"]
    result = center(manager, capture(manager, adapter, "20x"))["operation"]["centering"]
    draft = new_calibration("offset")
    draft.update(schema_version=1, bindings=frame["bindings"] | {"insert_rotations": 3}, lenses={})
    draft.pop("positions")
    from orchestrator.sample_search.calibration_profiles import set_offset_pairs

    draft = set_offset_pairs(
        draft,
        "20x",
        [
            {
                "base_5x_rotations": [base["measured_position_rotations"][a] for a in ("x", "y")],
                "lens_rotations": [result["measured_position_rotations"][a] for a in ("x", "y")],
                "centering": {"base_5x": base, "lens": result},
            }
        ],
    )
    assert draft["schema_version"] == 1
    legacy = copy.deepcopy(draft)
    del legacy["lenses"]["20x"]["pairs"][0]["centering"]
    assert validate_calibration(legacy) == legacy
    invalid = copy.deepcopy(draft)
    invalid["lenses"]["20x"]["pairs"][0]["centering"]["lens"]["measured_position_rotations"] = None
    with pytest.raises(ValueError, match="measured stage coordinates"):
        validate_calibration(invalid)
    for malformed in (None, 1, []):
        invalid["lenses"]["20x"]["pairs"] = [malformed]
        with pytest.raises(ValueError):
            validate_calibration(invalid)


@pytest.mark.parametrize("change", ["missing", "wrong_lens", "geometry", "incomplete"])
def test_selected_ready_compatible_xy_is_required_before_any_move(centering, change):
    manager, adapter, profiles = centering
    frame = capture(manager, adapter)
    if change == "missing":
        profiles["5x"] = None
    elif change == "wrong_lens":
        profiles["5x"] = profiles["20x"]
    elif change == "geometry":
        profiles["5x"]["bindings"]["width"] = 800
    else:
        profiles["5x"]["lenses"]["5x"]["fit"] = None
    with pytest.raises(ValueError, match="compatible saved XY"):
        center(manager, frame)
    assert adapter.moves == []


@pytest.mark.parametrize("change", ["pose", "objective", "reference", "stop", "camera"])
def test_stale_capture_cannot_start_centering(centering, change):
    manager, adapter, _ = centering
    frame = capture(manager, adapter)
    if change == "pose":
        adapter.position["x"] += 0.1
    elif change == "objective":
        adapter.lens = 2
    elif change == "reference":
        adapter.revision += 1
    elif change == "stop":
        adapter.epoch += 1
    else:
        adapter.instance = "restarted"
    with pytest.raises(ValueError):
        center(manager, frame)
    assert adapter.moves == []


@pytest.mark.parametrize(
    "change", ["profile", "coefficients", "limits", "stop", "control", "failure"]
)
def test_context_change_or_failed_motion_never_appends_a_pair(centering, change):
    manager, adapter, profiles = centering
    assert center(manager, capture(manager, adapter))["operation"]["status"] == "completed"
    frame = capture(manager, adapter, "20x")
    before = copy.deepcopy(manager.state("page")["calibration"]["offset"]["draft"])

    def interrupted(page, target, check):
        check()
        if change == "profile":
            profiles["20x"]["revision"] = profiles["5x"]["revision"]
        elif change == "coefficients":
            profiles["20x"]["lenses"]["20x"]["fit"]["matrix_px_per_rotation"][0][0] += 1
        elif change == "limits":
            read = adapter.stage

            def changed():
                value = read()
                value["motors"][0]["upper_limit_rotations"] += 1
                return value

            adapter.stage = changed
        elif change == "stop":
            manager.stop()
        elif change == "control":
            adapter.control = False
        else:
            raise ValueError("Native position command failed.")
        check()

    adapter.move = interrupted
    result = center(manager, frame)
    assert result["operation"]["status"] in ("failed", "cancelled")
    assert result["calibration"]["offset"]["draft"] == before
    assert result["observation"] is None
    assert result["calibration"]["offset"]["pending_center"] is None


def test_async_center_blocks_other_work_until_motion_finishes(centering):
    manager, adapter, _ = centering
    frame = capture(manager, adapter)
    entered, release = threading.Event(), threading.Event()
    move = adapter.move

    def blocked(page, target, check):
        entered.set()
        assert release.wait(3)
        move(page, target, check)

    adapter.move = blocked
    manager.start("page", "offset/center", {"observation_id": frame["id"], "pixel": [280, 180]})
    job = manager.active
    assert entered.wait(1)
    try:
        assert manager.state("page")["operation"]["status"] == "running"
        assert manager.state("page")["observation"] is None
        with pytest.raises(ValueError, match="current Sample Search operation"):
            manager.mutate("other", "profile/new", {"kind": "xy"})
    finally:
        release.set()
        job["thread"].join(3)
    assert manager.state("page")["operation"]["status"] == "completed"


@pytest.mark.parametrize("outcome", ["ok", "drift", "changed", "wrong_receipt"])
def test_live_center_uses_one_native_y_then_x_and_fences_each_axis(centering, tmp_path, outcome):
    from test_console_sample_transfer import PAGE
    from test_console_sample_transfer import Adapter as TransferAdapter

    manager, adapter, profiles = centering
    native = TransferAdapter()
    native.reference = {"instance": "stage-a", "reference_revision": 1}
    native.epoch = adapter.epoch
    native.values = {"top": 1.0, "bottom": 2.0, "insert": 3.0}
    position = native.position

    def accepted(page, **params):
        result = position(page, **params)
        result.update(instance="stage-a", client="native-client")
        native.last.update(action="move_to_position_guarded", client="native-client")
        if outcome == "wrong_receipt":
            native.last["client"] = "someone-else"
        return result

    native.position = accepted
    transfer = SampleTransfer(TransferProfileStore(tmp_path / "transfer"), native)
    service = SimpleNamespace(sample_transfer=transfer)
    live = LiveAcquisition(service)
    live.stage, live.microscope = adapter.stage, adapter.microscope
    read = adapter.stage

    def stage():
        state = read()
        current = native.stage_state(PAGE)
        state["motors"] = current["motors"]
        state["last_command"] = current["last_command"]
        for axis in state["motors"]:
            axis.update(telemetry_age_ms=0, limit_telemetry_age_ms=0)
        return state

    adapter.stage = stage
    live.stage = stage
    # The existing native handler owns both axes; no direct stage command in the manager.
    adapter.move = lambda page, target, check: live.move(PAGE, target, check)
    if outcome == "changed":
        native.after_complete = lambda: profiles["5x"].update(revision=profiles["20x"]["revision"])
    elif outcome == "drift":

        def drift():
            motor = native.moves[-1]["motor"]
            native.values[motor] += 0.1

        native.after_complete = drift
    result = center(manager, capture(manager, adapter))
    interrupt = outcome in ("changed", "wrong_receipt")
    assert [item["motor"] for item in native.moves] == (
        ["bottom"] if interrupt else ["bottom", "top"]
    )
    assert result["operation"]["status"] == ("failed" if interrupt else "completed")
    if interrupt:
        assert result["calibration"]["offset"]["pending_center"] is None
    elif outcome == "drift":
        proof = result["operation"]["centering"]
        assert proof["measured_position_rotations"]["y"] != proof["requested_target_rotations"]["y"]
    assert not adapter.commands
