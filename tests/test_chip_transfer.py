"""Chip transfer planning, refusals and sequencing on the simulated bench (no device)."""

import json
import math

import pytest

from orchestrator.chip_transfer import cli, config, plan, preflight, sim, transfer
from orchestrator.chip_transfer.pick_check import PickCheck
from orchestrator.chip_transfer.pick_check import body as pick_body
from orchestrator.chip_transfer.stop import Stop

CFG = config.load()
WORLD = "tests/fixtures/collision_world.json"
NEAR = [-32.7, -197.4]  # a tray chip at reach 200.1 mm, just past reach_min


@pytest.fixture(autouse=True)
def twin_world(monkeypatch):
    """The pick path check reads the joint tree from the collision world."""
    from orchestrator import collision

    monkeypatch.setattr(collision, "WORLD", WORLD)


def make(tmp_path, state=None, *, chip=None, tray=None, pose=None, stage=None, **options):
    bench = sim.SimBench(CFG, pose=pose, stage=stage)
    tray_ = sim.SimTray(bench, tray)
    trench = sim.SimTrench(bench, CFG, chip=chip)
    store = transfer.MemoryStore(state or {"chip_at": "tray", "chip": {}})
    run = transfer.Transfer(
        CFG,
        bench,
        tray_,
        trench,
        store,
        tmp_path / "run",
        transfer.Options(CFG, **options),
        echo=lambda t: None,
    )
    return run, bench, trench, store


def calls(bench, *head):
    return [c for c in bench.calls if tuple(c[: len(head)]) == head]


# ---------------------------------------------------------------- config
def test_config_loads_the_repository_file():
    assert CFG.travel_z == 125.0
    assert CFG.approach_in[-1].xy == "goal" and CFG.approach_out[-1].xy == "PARK"
    assert CFG.tray["release_z"] == 22.7 and CFG.trench["release_z"] == 13.2
    assert CFG.trench["y_bias"] == 0.10


@pytest.mark.parametrize(
    "key, value, text",
    [
        ("arm.speed_cap", 30, "speed_cap"),
        ("trench.release_z", 11.0, "release_z"),
        ("trench.y_bias", 0.7, "y_bias"),
        ("tray.release_z", 40.0, "tray.release_z"),
        ("stage.speed", 0.9, "stage.speed"),
        ("trench.approach.low", [{"z": 45.0, "speed": 3}], "low leg"),
        (
            "trench.approach.in",
            [{"xy": "PARK", "z": 125.0, "speed": 25}, {"xy": "goal", "z": 40.0, "speed": 5}],
            "speed",
        ),
        (
            "trench.approach.in",
            [{"xy": "PARK", "z": 125.0, "speed": 10}, {"xy": "goal", "z": 30.0, "speed": 5}],
            "under Z",
        ),
        ("trench.approach.out", [{"xy": [325.0, -80.0], "z": 125.0, "speed": 5}], "end at PARK"),
    ],
)
def test_config_refuses_unsafe_values(key, value, text):
    with pytest.raises(config.ConfigError, match=text):
        config.load(overrides={key: value})


# ---------------------------------------------------------------- plan
def test_flange_for_turns_only_the_tool_offset():
    assert plan.flange_for((10.0, -300.0), -25.2, -25.2, (0.022, 0.185)) == (10.0, -300.0)
    x, y = plan.flange_for((0.0, 0.0), 0.0, 180.0, (0.1, 0.0))
    assert (x, y) == pytest.approx((-0.2, 0.0), abs=1e-6)


def test_pose_class_ignores_r_and_matches_loosely():
    look = list(CFG.look)
    assert plan.pose_class([look[0] + 3, look[1], look[2], look[3] + 90], CFG) == "look"
    assert plan.pose_class([*CFG.park, 125.0, 12.0], CFG) == "park"
    assert plan.pose_class([*CFG.park, 100.0, -90.0], CFG) == "other"


@pytest.mark.parametrize(
    "pose, speed, check, code",
    [
        ((300.0, -70.0, 125.0, -90.0), 21, True, "SPEED"),
        ((300.0, -70.0, 125.0, -90.0), 0, True, "SPEED"),
        ((382.0, -90.6, 11.0, -90.0), 2, False, "Z_LOW"),
        ((300.0, -70.0, 30.0, -90.0), 5, False, "UNCHECKED_ZONE"),
        ((382.0, -90.6, 41.0, -90.0), 5, False, "UNCHECKED_ZONE"),
        ((0.0, -300.0, 40.0, -25.0), 5, False, "UNCHECKED_ZONE"),
    ],
)
def test_check_target_refuses_before_sending(pose, speed, check, code):
    with pytest.raises(Stop) as stop:
        plan.check_target(pose, speed, check, CFG)
    assert stop.value.code == code


def test_check_target_allows_vertical_legs_in_the_zones():
    plan.check_target((382.0, -90.6, 13.2, -90.0), 2, False, CFG)
    plan.check_target((0.0, -300.0, 22.7, -25.0), 2, False, CFG)


def test_choose_tray_chip_filters_and_prefers_narrow_then_long():
    chips = [
        {"xy": [-96.0, -228.0], "size": [3.2, 12.0], "yaw_deg": 0},  # x <= -90: tube snag
        {"xy": [-10.0, -180.0], "size": [3.2, 12.0], "yaw_deg": 0},  # reach < 200
        {"xy": [0.0, -300.0], "size": [4.0, 12.0], "yaw_deg": 0},  # too wide
        {"xy": [10.0, -300.0], "size": [3.4, 12.0], "yaw_deg": 0},
        {"xy": [20.0, -260.0], "size": [3.2, 10.0], "yaw_deg": 0},
        {"xy": [-20.0, -260.0], "size": [3.2, 14.0], "yaw_deg": 0},
    ]
    assert plan.choose_tray_chip(chips, CFG)["xy"] == [-20.0, -260.0]
    assert plan.choose_tray_chip(chips, CFG, only=(10.0, -300.0))["xy"] == [10.0, -300.0]
    assert plan.choose_tray_chip(chips, CFG, foreign=[(-20.0, -261.0)])["xy"] == [20.0, -260.0]
    with pytest.raises(Stop, match="NO_CHIP"):
        plan.choose_tray_chip(chips[:3], CFG)


def test_classify_trench_chip():
    chip = sim.trench_chip(CFG, length=12.9, width=3.4)
    ours = {"size": [3.4, 12.9], "trench_xy": chip["centre_arm"]}
    assert plan.classify_trench_chip(chip, ours, "trench", CFG)[0] == "ours"
    assert plan.classify_trench_chip(chip, ours, "tray", CFG)[0] == "foreign"
    assert plan.classify_trench_chip(chip, {"size": [3.4, 8.0]}, "trench", CFG)[0] == "foreign"
    # Wrist size only: the length tolerances are wider by wrist_length_extra_mm.
    assert plan.classify_trench_chip(chip, {"size": [3.4, 10.9]}, "trench", CFG)[0] == "ours"
    assert plan.classify_trench_chip(chip, {"size": [3.4, 9.4]}, "trench", CFG)[0] == "unknown"
    assert plan.classify_trench_chip(chip, {}, "unknown", CFG)[0] == "unknown"
    assert plan.classify_trench_chip(chip, {}, "unknown", CFG, told="ours")[0] == "ours"


def test_classify_trench_chip_uses_the_trench_camera_size_of_our_place():
    # 2026-12-22 test series 1, cycle 1: wrist size 3.45 x 12.2 on the tray, trench camera
    # 3.05 x 10.19 at the place, 3.07 x 10.28 at the to-tray start, 0.30 mm away.
    chip = sim.trench_chip(CFG, length=10.28, width=3.07)
    pos = chip["centre_arm"]
    placed = {"length": 10.19, "width": 3.05}
    record = {"size": [3.45, 12.2], "result": placed, "trench_xy": [pos[0] + 0.3, pos[1]]}
    kind, why = plan.classify_trench_chip(chip, record, "trench", CFG)
    assert (kind, why["size_from"]) == ("ours", "trench camera")
    # The same camera keeps the normal tolerances and the position check.
    longer = {**record, "result": {"length": 12.2, "width": 3.05}}
    assert plan.classify_trench_chip(chip, longer, "trench", CFG)[0] == "unknown"
    moved = {**record, "trench_xy": [pos[0] + 3.0, pos[1]]}
    assert plan.classify_trench_chip(chip, moved, "trench", CFG)[0] == "unknown"
    # No trench size in the record (no chip found at the place): the wrist size, wider.
    empty = {**record, "result": {"length": None, "width": None}}
    kind, why = plan.classify_trench_chip(chip, empty, "trench", CFG)
    assert (kind, why["size_from"]) == ("ours", "wrist camera")


def test_thin_plan_and_cup_reach():
    reach = plan.cup_reach(4.5, CFG)
    assert reach == pytest.approx((5.06 / 2) - 2.25 - 0.12, abs=1e-3)
    cy = CFG.trench["centre"][1]
    assert plan.thin_plan(cy + 0.36, 3.4, 4.5, CFG)[2] is True
    assert plan.thin_plan(cy + 0.8, 3.0, 4.5, CFG)[2] is False


def test_recover_plan_long_chip_near_far_end_and_refusals():
    chip = sim.trench_chip(CFG, dx=1.0, length=12.9)
    (x, y), hs = plan.recover_plan(chip, CFG.trench["centre"], CFG)
    assert hs == CFG.trench["servo_z_long"]
    assert x < CFG.trench["centre"][0] + CFG.trench["taught"][0]
    assert y == pytest.approx(CFG.trench["centre"][1] + CFG.trench["taught"][1])
    with pytest.raises(Stop, match="NO_TRENCH_CHIP"):
        plan.recover_plan(sim.trench_chip(CFG, length=20.0), CFG.trench["centre"], CFG)
    with pytest.raises(Stop, match="NO_TRENCH_CHIP"):
        plan.recover_plan(None, CFG.trench["centre"], CFG)


def test_servo_step_limits():
    assert plan.servo_step(2.0, 0.0, CFG) == (1.0, 1.0)
    with pytest.raises(Stop, match="SERVO"):
        plan.servo_step(-0.8, 1.0, CFG)


def test_drop_place_keeps_the_gap_and_reach():
    first = tuple(CFG.tray["drop_targets"][0])
    assert plan.drop_place([], CFG) == first
    busy = [{"xy": t} for t in CFG.tray["drop_targets"]]
    with pytest.raises(Stop, match="NO_TRAY_PLACE"):
        plan.drop_place(busy, CFG)
    for target in CFG.tray["drop_targets"]:
        assert plan.tray_ok(target, CFG)


def test_tube_check():
    assert plan.tube_check(list(CFG.look), [-99.0, 20.0, 20.0, 74.0], CFG) == []
    assert "J4" in plan.tube_check(list(CFG.look), [-99.0, 20.0, 20.0, 125.0], CFG)[0]
    assert "snag" in plan.tube_check([-95.0, -230.0, 163.8, 0.0], None, CFG)[0]


# ---------------------------------------------------------------- sequences
def check_moves(bench):
    """Every move kept the cap, and every unchecked move stayed in a contact zone."""
    for move in bench.moves:
        assert 1 <= move["speed"] <= CFG.arm["speed_cap"]
        if not move["check"]:
            x, y, z, _ = move["to"]
            assert plan.in_trench_zone(x, y, z, CFG) or plan.in_tray_zone(x, y, z, CFG), move


def test_to_crucible_places_the_chip(tmp_path):
    run, bench, trench, store = make(tmp_path)
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["outcome"], summary["chip_at"]) == (0, "done", "trench")
    check_moves(bench)
    assert bench.collision_level == 5
    first_move = bench.calls.index(calls(bench, "robot", "move")[0])
    assert bench.calls.index(["robot", "release"]) < first_move  # level 5 before any move
    assert calls(bench, "robot", "disable") == [["robot", "disable"]]  # only the level-5 cycle
    assert "robot" in bench.holders  # robot kept for the next run of the work
    assert "stage" not in bench.holders and "vision" not in bench.holders
    assert bench.controller.sample.mode == 5 and store.state["kept_enabled"]
    # The stage is out (bottom past the route-clear position) before the first trench leg.
    trench_leg = next(m for m in bench.moves if m["to"][0] > 320 and m["to"][2] <= 45)
    assert trench_leg["stage"]["bottom"] == pytest.approx(0.1101)
    # The tray route runs only with bottom at or over route_clear_bottom.
    for move in bench.moves:
        if move["to"][1] < -200 and move["to"][2] >= 100:
            assert move["stage"]["bottom"] >= CFG.stage["route_clear_bottom"] - 1e-9
    result = json.loads((tmp_path / "run" / "result.json").read_text())
    assert result["timing_s"]["total"] > 0 and "place" in result["timing_s"]
    assert (tmp_path / "run" / "results.jsonl").exists()
    held = [s for s in run.log["steps"] if s["what"] == "place servo"]
    assert held and abs(held[-1]["err"]) <= CFG.trench["tolerance"]


def test_second_run_keeps_the_level_and_the_enable(tmp_path):
    run, bench, trench, store = make(tmp_path)
    transfer.execute(run, "to-crucible")
    level_calls, disables = (
        len(calls(bench, "robot", "release")),
        len(calls(bench, "robot", "disable")),
    )
    trench2 = sim.SimTrench(bench, CFG, chip=trench.chip)
    run2 = transfer.Transfer(
        CFG,
        bench,
        run.tray,
        trench2,
        store,
        tmp_path / "r2",
        transfer.Options(CFG),
        echo=lambda t: None,
    )
    code, summary = transfer.execute(run2, "to-tray")
    assert (code, summary["chip_at"]) == (0, "tray")
    assert len(calls(bench, "robot", "release")) == level_calls
    assert len(calls(bench, "robot", "disable")) == disables
    check_moves(bench)
    assert any(c["xy"] == summary["result"]["tray_place"] for c in bench.tray_chips)


def test_finish_option_disables_once_at_the_end(tmp_path):
    run, bench, _, store = make(tmp_path, finish=True)
    code, _ = transfer.execute(run, "to-crucible")
    assert code == 0
    assert calls(bench, "robot", "disable") == [["robot", "disable"]] * 2  # level-5 cycle, end
    assert bench.calls[-1] == ["robot", "disable"] and bench.controller.sample.mode == 4
    assert "kept_enabled" not in store.state and "robot" not in bench.holders


def test_foreign_chip_goes_to_the_tray_first(tmp_path):
    chip = sim.trench_chip(CFG, length=14.4, width=3.5)
    state = {"chip_at": "tray", "chip": {"size": [3.4, 12.9], "tray_xy": [2.65, -323.88]}}
    run, bench, trench, store = make(tmp_path, state, chip=chip, foreign_owner="Mark", force=True)
    code, summary = transfer.execute(run, "to-tray")
    assert code == 0 and summary["result"]["foreign_to_tray"]
    assert store.state["chip_at"] == "tray"  # ours unchanged
    (foreign,) = store.state["foreign_chips"]
    assert foreign["owner"] == "Mark" and foreign["at"] == "tray"


def test_foreign_round_while_ours_is_held(tmp_path):
    chip = sim.trench_chip(CFG, length=14.4, width=3.5)
    run, bench, trench, store = make(tmp_path, chip=chip)
    code, summary = transfer.execute(run, "to-crucible")
    assert code == 0, summary
    assert store.state["chip_at"] == "trench" and len(store.state["foreign_chips"]) == 1
    phases = [s["what"] for s in run.log["steps"] if s["what"].startswith("-- ")]
    order = [
        "-- tray_pick",
        "-- ours_back_to_tray",
        "-- recover_foreign",
        "-- drop_foreign",
        "-- place",
    ]
    positions = [phases.index(p) for p in order]
    assert positions == sorted(positions)


def test_unknown_trench_chip_stops_at_park(tmp_path):
    chip = sim.trench_chip(CFG, length=9.4)
    state = {"chip_at": "trench", "chip": {"size": [3.4, 12.9]}}
    run, bench, *_ = make(tmp_path, state, chip=chip)
    code, summary = transfer.execute(run, "to-tray")
    assert code == 3 and summary["stop"]["code"] == "CHIP_UNKNOWN"
    assert plan.pose_class(bench.pose, CFG) == "park"


@pytest.mark.parametrize(
    "change, code",
    [
        (lambda b, s: b.controller.update(error_status=True, mode=9), "PRECHECK_ALARM"),
        (lambda b, s: b.furnace_state.update(pv_c=300.0), "PRECHECK_FURNACE_HOT"),
        (lambda b, s: b.furnace_state.update(connected=False), "PRECHECK_FURNACE"),
        (lambda b, s: b.stage.update(insert=0.5), "PRECHECK_INSERT"),
        (lambda b, s: b.stage.update(bottom=1.0), "PRECHECK_STAGE_POS"),
        (lambda b, s: setattr(b.controller, "pose", (100.0, -100.0, 125.0, 0.0)), "PRECHECK_START"),
        (
            lambda b, s: setattr(b.controller, "pose", (-39.0, -236.0, 163.8, 100.0)),
            "PRECHECK_TUBE",
        ),
        (lambda b, s: s.state.update(chip_at="cup"), "PRECHECK_HELD"),
        (lambda b, s: s.state.update(chip_at="trench"), "PRECHECK_TRENCH_FULL"),
    ],
)
def test_prechecks_refuse_without_device_changes(tmp_path, change, code):
    run, bench, _, store = make(tmp_path)
    change(bench, store)
    run.st = store.load()
    exit_code, summary = transfer.execute(run, "to-crucible")
    assert (exit_code, summary["outcome"], summary["stop"]["code"]) == (1, "refused", code)
    assert bench.calls == [] and bench.moves == []


def test_cup_vacuum_before_the_start_is_refused(tmp_path):
    run, bench, *_ = make(tmp_path)
    bench.vacuum("suck")
    bench.calls.clear()
    code, summary = transfer.execute(run, "to-crucible")
    assert summary["stop"]["code"] == "PRECHECK_VACUUM" and code == 1


def test_j4_is_not_strict_with_an_empty_cup(tmp_path):
    look = list(CFG.look)
    run, bench, *_ = make(tmp_path, pose=(look[0] + 2, look[1] - 2, look[2], look[3] - 60))
    code, summary = transfer.execute(run, "to-crucible")
    assert code == 0, summary


def test_twin_refusal_stops_and_keeps_the_held_chip(tmp_path):
    run, bench, *_ = make(tmp_path)
    bench.refuse = lambda start, target: (
        "collision: upper plate" if target[2] == 125.0 and target[0] > 100 else None
    )
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["stop"]["code"]) == (3, "TWIN_REFUSED")
    assert summary["stop"]["held"] is True
    assert calls(bench, "robot", "vacuum", "off") == []  # suction stays on while held
    assert "robot" in bench.holders
    # The stage thread made no move after the route stopped: bottom stays route-clear.
    assert bench.stage["bottom"] >= CFG.stage["route_clear_bottom"]


def test_alarm_after_a_move_is_a_stop_without_verified_safe_state(tmp_path):
    run, bench, *_ = make(tmp_path)
    bench.alarm_on = lambda target: target[2] == 125.0 and target[0] > 250
    code, summary = transfer.execute(run, "to-crucible")
    assert summary["stop"]["code"] == "ALARM"
    assert code == 4 and summary["stop"]["safe_state_verified"] is False


def test_held_reading_failure_resumes_and_places(tmp_path):
    run, bench, trench, store = make(tmp_path)
    trench.fail.add("held")
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["stop"]["code"], summary["stop"]["resume_allowed"]) == (
        3,
        "HELD_READING",
        True,
    )
    assert plan.pose_class(bench.pose, CFG, store.state["run"]["goal"]) == "trench_hover"
    trench.fail.clear()
    run2 = transfer.Transfer(
        CFG,
        bench,
        run.tray,
        trench,
        store,
        tmp_path / "r2",
        transfer.Options(CFG),
        echo=lambda t: None,
    )
    code, summary = transfer.execute(run2, "resume")
    assert (code, summary["chip_at"]) == (0, "trench"), summary


def test_resume_refuses_when_nothing_stopped(tmp_path):
    run, bench, *_ = make(tmp_path)
    code, summary = transfer.execute(run, "resume")
    assert (code, summary["stop"]["code"]) == (1, "RESUME_NOTHING")


PARK_POSE = (291.6, -70.49, 125.0, -90.0)
STAGE_OUT = {"bottom": 0.1101, "top": 0.2854, "insert": 0.001}


def resumed(run, tmp_path, name="r2", **options):
    return transfer.Transfer(
        CFG,
        run.B,
        run.tray,
        run.T,
        run.store,
        tmp_path / name,
        transfer.Options(CFG, **options),
        echo=lambda t: None,
    )


def hold_on_cup(bench, trace):
    """A chip on the cup with the suction on; the gauge gives the trace, one value per read."""
    bench.vacuum("suck")
    bench.sealed = True
    bench.tray_held = ({"xy": None, "size": [3.49, 12.46], "yaw_deg": 0.0}, (0.0, 0.0))
    bench.gauge_trace = list(trace)


def vacuum_poses(bench):
    """Record the arm pose of each vacuum command."""
    sent, original = [], bench.vacuum

    def vacuum(operation):
        sent.append((operation, bench.pose))
        return original(operation)

    bench.vacuum = vacuum
    return sent


def stopped_state(cmd, phase, code, **extra):
    return {
        "chip_at": "tray",
        "chip": {"size": [3.48, 12.21], "tray_xy": [-17.0, -246.0]},
        "run": {
            "cmd": cmd,
            "phase": phase,
            "goal": [375.964, -90.271],
            "stopped": {"code": code, "message": code, "resume": False},
        },
        "kept_enabled": True,
        **extra,
    }


def test_resume_replay_weak_foreign_hold_at_park_goes_to_the_tray(tmp_path):
    # The 2026-12-22 stop: foreign chip on the cup at PARK, stage out, HOLD_LOST at -338 hPa.
    foreign = {
        "size_camera4": [3.49, 12.46],
        "trench_xy": [378.82, -91.66],
        "owner": "unknown",
        "why": {"by": "trench chip while ours was held"},
        "seal_z": 13.1,
        "at": "cup",
    }
    state = stopped_state(
        "to-crucible", "recover_foreign", "HOLD_LOST", foreign_at="cup", foreign_held=foreign
    )
    run, bench, trench, store = make(tmp_path, state, pose=PARK_POSE, stage=dict(STAGE_OUT))
    hold_on_cup(bench, [-338.0, -362.0])
    sent = vacuum_poses(bench)
    code, summary = transfer.execute(run, "resume")
    assert code == 0, summary
    assert summary["result"]["chip"] == "foreign"
    assert store.state["chip_at"] == "tray"  # ours unchanged
    (chip,) = store.state["foreign_chips"]
    assert chip["at"] == "tray" and chip["trench_xy"] == [378.82, -91.66]
    assert "foreign_at" not in store.state
    assert [s for s in sent if s[0] == "off"], sent
    assert all(pose[1] < -150 for op, pose in sent if op == "off")  # never off at PARK
    assert not [m for m in bench.moves if m["to"][2] < 40 and m["to"][0] > 300]  # no trench


def test_resume_puts_an_unrecorded_chip_on_the_tray_as_unknown(tmp_path):
    state = stopped_state("to-tray", "recover", "NO_SEAL_TRENCH")
    run, bench, trench, store = make(tmp_path, state, pose=PARK_POSE, stage=dict(STAGE_OUT))
    hold_on_cup(bench, [-600.0])
    code, summary = transfer.execute(run, "resume")
    assert code == 0, summary
    assert summary["result"]["chip"] == "unknown"
    (chip,) = store.state["foreign_chips"]
    assert (chip["kind"], chip["owner"], chip["at"]) == ("unknown", "unknown", "tray")
    assert store.state["chip_at"] == "tray"


def test_resume_with_the_record_on_the_cup_and_free_air_stops_as_lost(tmp_path):
    state = stopped_state("to-crucible", "recover_foreign", "HOLD_LOST", foreign_at="cup")
    run, bench, *_ = make(tmp_path, state, pose=PARK_POSE, stage=dict(STAGE_OUT))
    bench.vacuum("suck")  # free air
    sent = vacuum_poses(bench)
    code, summary = transfer.execute(run, "resume")
    assert (code, summary["stop"]["code"]) == (3, "CHIP_LOST")
    assert sent == [] and bench.moves == []


def test_stop_keeps_the_suction_unless_the_cup_reads_free_air(tmp_path):
    run, bench, *_ = make(tmp_path)
    run.took.add("robot")
    hold_on_cup(bench, [-300.0])  # weak, not recorded, run.held False
    sent = vacuum_poses(bench)
    transfer.release_after_stop(run)
    assert sent == [] and run.held is True
    run, bench, *_ = make(tmp_path / "free")
    run.took.add("robot")
    bench.vacuum("suck")  # free air, nothing on the cup
    sent = vacuum_poses(bench)
    transfer.release_after_stop(run)
    assert [op for op, _ in sent] == ["off"] and run.held is False


def test_trench_full_then_resume_stops_without_a_place(tmp_path):
    run, bench, trench, store = make(tmp_path, chip=sim.trench_chip(CFG), foreign_removal=False)
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["stop"]["code"], summary["stop"]["held"]) == (3, "TRENCH_FULL", True)
    start = len(bench.moves)
    sent = vacuum_poses(bench)
    code, summary = transfer.execute(resumed(run, tmp_path), "resume")
    assert (code, summary["stop"]["code"]) == (3, "TRENCH_FULL")
    assert not [m for m in bench.moves[start:] if m["to"][2] < 100]
    assert sent == [] and summary["stop"]["held"] is True


def test_resume_into_the_trench_refuses_a_hot_furnace(tmp_path):
    run, bench, trench, store = make(tmp_path)
    trench.fail.add("held")
    code, summary = transfer.execute(run, "to-crucible")
    assert summary["stop"]["code"] == "HELD_READING"
    trench.fail.clear()
    bench.furnace_state["pv_c"] = 60.0
    start = len(bench.moves)
    sent = vacuum_poses(bench)
    code, summary = transfer.execute(resumed(run, tmp_path), "resume")
    assert (code, summary["stop"]["code"]) == (1, "PRECHECK_FURNACE_HOT")
    assert bench.moves[start:] == [] and sent == []
    bench.furnace_state["pv_c"] = 22.0
    code, summary = transfer.execute(resumed(run, tmp_path, "r3"), "resume")
    assert (code, summary["chip_at"]) == (0, "trench"), summary


def test_to_tray_cup_reading_stop_resumes_and_recovers(tmp_path):
    state = {"chip_at": "trench", "chip": {"size": [3.4, 12.9]}}
    run, bench, trench, store = make(tmp_path, state, chip=sim.trench_chip(CFG))
    trench.fail.add("cup")
    code, summary = transfer.execute(run, "to-tray")
    assert (code, summary["stop"]["code"], summary["stop"]["resume_allowed"]) == (
        3,
        "CUP_READING",
        True,
    )
    trench.fail.clear()
    bench.furnace_state["pv_c"] = 60.0
    code, summary = transfer.execute(resumed(run, tmp_path), "resume")
    assert (code, summary["stop"]["code"]) == (1, "PRECHECK_FURNACE_HOT")
    bench.furnace_state["pv_c"] = 22.0
    code, summary = transfer.execute(resumed(run, tmp_path, "r3"), "resume")
    assert (code, summary["chip_at"]) == (0, "tray"), summary


def test_large_yaw_is_turned_out_with_either_sign(tmp_path):
    for sign in (1.0, -1.0):
        run, bench, trench, _ = make(tmp_path / str(sign))
        trench.held_yaw, trench.yaw_sign = 15.0, sign
        code, summary = transfer.execute(run, "to-crucible")
        assert code == 0, summary
    run, bench, trench, _ = make(tmp_path / "big")
    trench.held_yaw = 25.0
    code, summary = transfer.execute(run, "to-crucible")
    assert summary["stop"]["code"] in ("HELD_READING", "YAW") and summary["stop"]["resume_allowed"]


def test_no_seal_in_the_trench_stops_at_park(tmp_path):
    state = {"chip_at": "trench", "chip": {"size": [3.4, 12.9]}}
    run, bench, trench, _ = make(tmp_path, state, chip=sim.trench_chip(CFG), thin_drag=False)
    bench.seal_trench_z = 10.0
    code, summary = transfer.execute(run, "to-tray")
    assert (code, summary["stop"]["code"]) == (3, "NO_SEAL_TRENCH")
    assert plan.pose_class(bench.pose, CFG) == "park"
    assert summary["stop"]["held"] is False


def test_sequence_passes_the_joint_guards(tmp_path):
    run, bench, *_ = make(tmp_path)
    transfer.execute(run, "to-crucible")
    assert sim.joint_guard_problems(bench, WORLD) == []


# ---------------------------------------------------------------- pick check
def pick_run(tmp_path, chips=None, **kw):
    bench = sim.SimBench(CFG)
    tray = sim.SimTray(
        bench,
        chips
        or [
            {"xy": [-20.0, -260.0], "size": [3.4, 12.0], "yaw_deg": 10.0},
            {"xy": [10.0, -300.0], "size": [3.3, 13.0], "yaw_deg": -15.0},
        ],
    )
    store = transfer.MemoryStore(kw.pop("state", None))
    run = PickCheck(
        CFG, bench, tray, None, store, tmp_path / "pc", transfer.Options(CFG), echo=lambda t: None
    )
    return run, bench


def test_pick_check_counts_first_touch_and_placed(tmp_path):
    run, bench = pick_run(tmp_path)
    code, summary = transfer.execute(run, "pick-check", pick_body(4))
    assert code == 0, summary
    result = summary["result"]
    assert (result["picks"], result["first_touch"], result["placed"]) == (4, 4, 4)
    check_moves(bench)
    for row in result["rows"]:
        assert math.dist(row["chip"], row["target"]) >= CFG.tray["drop_gap"]


def test_pick_check_scan_after_a_miss(tmp_path):
    run, bench = pick_run(tmp_path, [{"xy": [-20.0, -260.0], "size": [3.4, 12.0], "yaw_deg": 0.0}])
    bench.tray_seal_mm = 0.3
    real = run.tray.refine
    run.tray.refine = lambda chip, image, pose: {
        **real(chip, image, pose),
        "centre": [-20.0, -260.5],
    }
    code, summary = transfer.execute(run, "pick-check", pick_body(1))
    row = summary["result"]["rows"][0]
    assert code == 0 and row["first_touch"] is False and len(row["tries"]) == 2


def test_pick_check_stop_file_and_refusals(tmp_path):
    run, bench = pick_run(tmp_path)
    (tmp_path / "pc").mkdir(parents=True, exist_ok=True)
    (tmp_path / "pc" / "STOP").write_text("")
    code, summary = transfer.execute(run, "pick-check", pick_body(3, tmp_path / "pc" / "STOP"))
    assert (code, summary["stop"]["code"]) == (3, "STOP_FILE")
    run, bench = pick_run(tmp_path / "b", state={"chip_at": "cup"})
    code, summary = transfer.execute(run, "pick-check", pick_body(1))
    assert (code, summary["stop"]["code"]) == (1, "PRECHECK_HELD") and bench.moves == []


def guard(start, target):
    from orchestrator import collision

    return collision.check(start, target, path=WORLD, obstacles=False)


def test_approach_goes_down_first_for_a_chip_at_reach_200():
    look = tuple(CFG.look)
    hz = CFG.tray["hover_z"]
    # The direct line from the look pose enters the J2 < -19 / J3 <= 0 zone at reach 200.
    assert guard(look, (*NEAR, hz, look[3]))["guard"].startswith("J2=")
    legs, problems = plan.approach_legs(look, NEAR, look[3], CFG, guard)
    assert legs == [(look[0], look[1], hz, look[3]), (*NEAR, hz, look[3])]
    assert len(problems) == 1
    # A chip farther out keeps the direct line.
    legs, problems = plan.approach_legs(look, (-20.0, -260.0), look[3], CFG, guard)
    assert legs == [(-20.0, -260.0, hz, look[3])] and problems == []


def test_approach_checks_the_after_poses():
    look = tuple(CFG.look)
    lift = [(*NEAR, CFG.tray["clear_z"], look[3])]  # outside the target margin of J2
    legs, problems = plan.approach_legs(look, NEAR, look[3], CFG, guard, lift)
    assert legs is None and len(problems) == 3


def test_to_crucible_picks_a_chip_at_reach_200_down_first(tmp_path):
    run, bench, *_ = make(tmp_path, tray=[{"xy": NEAR, "size": [3.4, 12.0], "yaw_deg": 0.0}])
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["chip_at"]) == (0, "trench"), summary
    assert sim.joint_guard_problems(bench, WORLD) == []
    check_moves(bench)


def test_pick_check_skips_a_chip_whose_path_breaks_a_guard(tmp_path):
    chips = [
        {"xy": NEAR, "size": [3.4, 12.0], "yaw_deg": 0.0},
        {"xy": [-20.0, -260.0], "size": [3.4, 12.0], "yaw_deg": 10.0},
    ]
    run, bench = pick_run(tmp_path, chips)
    code, summary = transfer.execute(run, "pick-check", pick_body(2))
    assert code == 0, summary
    assert all(row["chip"] != NEAR for row in summary["result"]["rows"])
    assert sim.joint_guard_problems(bench, WORLD) == []
    skipped = [s for s in run.log["steps"] if s["what"].startswith("chips skipped")]
    assert skipped and skipped[0]["skipped"][0]["chip"] == NEAR


def test_pick_check_stops_when_no_chip_has_a_guarded_path(tmp_path):
    run, bench = pick_run(tmp_path, [{"xy": NEAR, "size": [3.4, 12.0], "yaw_deg": 0.0}])
    code, summary = transfer.execute(run, "pick-check", pick_body(1))
    assert (code, summary["stop"]["code"]) == (3, "NO_PATH")
    assert "J2=" in summary["stop"]["message"]
    assert plan.pose_class(bench.pose, CFG) == "look"
    assert calls(bench, "robot", "vacuum") == [["robot", "vacuum", "off"]]  # the stop only
    assert min(m["to"][2] for m in bench.moves) >= CFG.look[2] - 0.01  # no descent


def test_path_check_without_a_world_stops(tmp_path, monkeypatch):
    from orchestrator import collision

    monkeypatch.setattr(collision, "WORLD", str(tmp_path / "missing.json"))
    run, bench = pick_run(tmp_path)
    code, summary = transfer.execute(run, "pick-check", pick_body(1))
    assert (code, summary["stop"]["code"]) == (3, "PATH_CHECK")


# ---------------------------------------------------------------- status
def test_status_is_read_only_and_names_blockers():
    bench = sim.SimBench(CFG)
    report = preflight.status(bench, CFG, {"chip_at": "trench"})
    assert report["robot"]["where"] == "look" and report["stage"]["at"] == "in"
    assert report["ready"]["to-tray"] == [] and report["ready"]["pick-check"] == []
    assert "state says a chip is in the trench" in report["ready"]["to-crucible"]
    bench.controller.update(error_status=True, mode=9)
    bench.furnace_state["pv_c"] = 400.0
    report = preflight.status(bench, CFG, {})
    assert any("alarm" in r for r in report["ready"]["to-crucible"])
    assert any("furnace" in r for r in report["ready"]["to-tray"])
    assert bench.calls == [] and bench.moves == []


# ---------------------------------------------------------------- entrypoints
@pytest.fixture
def cfg_file(tmp_path):
    text = config.CONFIG.read_text()
    head = text[: text.index("[paths]")]
    path = tmp_path / "chip_transfer.toml"
    paths = f'runs = "{tmp_path / "runs"}"\nstate = "{tmp_path / "state.json"}"\n'
    path.write_text(head + "[paths]\n" + paths + 'trench_camera = ""\n')
    return path


def test_cli_sim_runs_print_one_json_line(cfg_file, capsys):
    assert cli.chip_transfer_main(["to-crucible", "--sim", "--config", str(cfg_file)]) == 0
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last["outcome"] == "done" and last["simulated"]["arm_moves"] > 10
    assert cli.pick_check_main(["--sim", "--count", "2", "--config", str(cfg_file)]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["result"]["picks"] == 2
    assert cli.arm_status_main(["--sim", "--config", str(cfg_file)]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["outcome"] == "status"


def test_cli_real_run_refuses_without_the_trench_camera(cfg_file, capsys, monkeypatch):
    class NoDevice:
        def __init__(self, *args, **kwargs):
            pass

        def __getattr__(self, name):
            pytest.fail(f"device access: {name}")

    monkeypatch.setattr(cli, "LabctlBench", NoDevice)
    monkeypatch.setattr(
        "vision.wrist_camera.load", lambda *a, **k: {"tool": {"offset_xy_mm": [0, 0]}}
    )
    assert cli.chip_transfer_main(["to-crucible", "--config", str(cfg_file)]) == 1
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last["stop"]["code"] == "TRENCH_CAMERA_NOT_INSTALLED"


def test_bench_echoes_each_call_and_logs_timing(tmp_path):
    from orchestrator.chip_transfer.bench import LabctlBench

    class Done:
        stdout, stderr = '{"ok": true, "state": {"actual": [1, 2, 3, 4]}}', ""

    seen, lines = [], []
    log = open(tmp_path / "calls.jsonl", "w")
    bench = LabctlBench(
        "bench-test", echo=lines.append, calls=log, run=lambda argv, **kw: seen.append(argv) or Done
    )
    assert bench.state()["actual"] == [1, 2, 3, 4]
    bench.move((1, 2, 30, 4), 5, check=False)
    log.close()
    assert seen[-1][-9:] == [
        "1.000",
        "2.000",
        "30.000",
        "4.000",
        "--speed",
        "5",
        "--no-collision-check",
        "--session",
        "bench-test",
    ]
    assert lines[-1].startswith("> labctl robot move")
    assert len((tmp_path / "calls.jsonl").read_text().splitlines()) == 2


def test_trench_camera_loads_from_its_settings_file(tmp_path, monkeypatch):
    import hashlib

    import cv2
    import numpy as np

    from orchestrator.chip_transfer import perception
    from vision.trench_camera import camera
    from vision.trench_camera import config as camera_config

    missing = tmp_path / "missing.jpg"
    text = (config.ROOT / "config" / "trench_camera.toml").read_text()
    settings = tmp_path / "trench_camera.toml"
    settings.write_text(
        text.replace("/var/lib/mg400/cameras/trench-base.jpg", str(missing)).replace(
            "/home/olares/console-work/mark/investigations/bench-runs/chip_transfer/camera4",
            str(tmp_path / "camera4"),
        )
    )
    cfg = config.load(overrides={"paths.trench_camera": str(settings)})
    with pytest.raises(Stop) as stop:
        perception.load_trench_camera(cfg, None)
    assert stop.value.code == "TRENCH_CAMERA_NOT_INSTALLED" and stop.value.refused
    cv2.imwrite(str(missing), np.zeros((2160, 3840, 3), np.uint8))
    with pytest.raises(Stop, match="not the frame"):
        perception.load_trench_camera(cfg, None)
    view = json.loads(camera_config.VIEW.read_text())
    view["base_frame_sha256"] = hashlib.sha256(missing.read_bytes()).hexdigest()
    (tmp_path / "trench.json").write_text(json.dumps(view))
    monkeypatch.setattr(camera_config, "VIEW", tmp_path / "trench.json")
    trench = perception.load_trench_camera(cfg, None)
    assert isinstance(trench, camera.TrenchCamera) and trench.stop is Stop
    bad = config.load(overrides={"paths.trench_camera": str(tmp_path / "none.toml")})
    with pytest.raises(Stop) as stop:
        perception.load_trench_camera(bad, None)
    assert stop.value.code == "TRENCH_CAMERA_CONFIG"
