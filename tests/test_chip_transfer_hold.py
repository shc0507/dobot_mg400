"""Chip transfer: the hold judged by pressure stability and a floor (simulated bench, no device)."""

import math

import pytest
from test_chip_transfer import CFG, make, twin_world  # noqa: F401 - autouse collision world

from orchestrator.chip_transfer import plan, sim, transfer

TRENCH_STATE = {"chip_at": "trench", "chip": {"size": [3.4, 12.9]}}
TIMES = [0.0, 0.25, 0.5, 0.75, 1.0]


def trace(points, noise=4.0):
    """Gauge over the seconds since the seal: piecewise linear through points, plus a
    deterministic ripple of +-noise hPa."""

    def gauge(t):
        if t <= points[0][0]:
            value = points[0][1]
        elif t >= points[-1][0]:
            value = points[-1][1]
        else:
            for (t0, v0), (t1, v1) in zip(points, points[1:], strict=False):
                if t0 <= t <= t1:
                    value = v0 + (v1 - v0) * (t - t0) / (t1 - t0)
                    break
        return value + noise * math.sin(t * 11.3)

    return gauge


# 2026-12-22 trench picks, seconds since the seal in the simulator: hit, lift, PARK, route,
# release. Levels from the run logs; all 3 chips reached the tray.
RUN1_FOREIGN = [(0, -297), (7, -322), (35, -339), (50, -361), (70, -395), (130, -406)]
RUN1_OURS = [(0, -257), (7, -263), (35, -268), (40, -259), (50, -270), (70, -305), (130, -305)]
TAKE2_OURS = [(0, -281), (7, -293), (35, -306), (40, -301), (50, -312), (130, -358)]


def held_moves(bench):
    """Moves sent while the suction was on: between the first suck and the next off."""
    marks, original = [], bench.vacuum

    def vacuum(operation):
        marks.append((operation, len(bench.moves)))
        return original(operation)

    bench.vacuum = vacuum
    return marks


# ---------------------------------------------------------------- the judgement
def judge(reads, history=()):
    return plan.hold_class(reads, TIMES, list(history), CFG)[0]


def window(median):
    return [median + d for d in (0, -2, 2, -1, 1)]


def judged(medians):
    """Classes of a sequence of windows of one hold, each judged with the earlier medians."""
    return [judge(window(m), medians[:i]) for i, m in enumerate(medians)]


def test_hold_class_levels_and_failures():
    assert judge([-300, -296, -303, -299, -301]) == "weak"
    assert judge([-650, -648, -652, -651, -649]) == "sealed"
    assert judge([-190, -186, -192, -188, -190]) == "lost"  # plain air: stable, but over the floor
    assert judge([-300, -295, -300, -219, -300]) == "lost"  # 1 read over the floor
    assert judge([-330, -318, -306, -294, -282]) == "falling"  # +48 hPa/s
    assert judge([-300, -260, -340, -262, -338]) == "noisy"
    # A rise that continues over 2 intervals, and a rise step to near the floor.
    assert judge(window(-280), [-330, -305]) == "falling"
    assert judge(window(-245), [-280]) == "falling"
    # One step to a new steady level away from the floor is still a hold.
    assert judge(window(-379), [-445, -433]) == "sealed"
    assert judge(window(-300), [-345]) == "weak"


def test_hold_class_keeps_the_measured_holds():
    # 2026-12-22 test series 1, cycle 1: sealed -445, a step to -379 at PARK, then steady.
    assert judged([-444.8, -432.9, -379.1, -392.4]) == ["sealed"] * 4
    # Run 1 foreign chip, run 1 our chip, take 2 our chip: weak holds that got stronger.
    assert judged([-322, -339, -342, -361, -395, -406])[:3] == ["weak"] * 3
    assert judged([-263, -268, -259, -270, -305]) == ["weak"] * 5
    assert judged([-293, -306, -301, -312, -358]) == ["weak"] * 4 + ["sealed"]


def test_hold_class_fails_a_slow_leak_and_a_lost_chip():
    # A leak of about 2 hPa/s, judged every 10 to 20 s: falling at the 3rd window.
    assert judged([-400, -370, -340]) == ["sealed", "sealed", "falling"]
    # A slow leak that is judged only once before it nears the floor.
    assert judged([-300, -240]) == ["weak", "falling"]
    # The chip is off the cup: plain air over the floor.
    assert judged([-300, -190]) == ["weak", "lost"]


def test_hold_class_reports_the_numbers():
    cls, info = plan.hold_class([-300, -296, -303, -299, -301], TIMES, [-310, -305], CFG)
    assert cls == "weak"
    assert info["median"] == -300 and info["rise_hpa"] == 5
    assert abs(info["slope_hpa_s"]) < 10 and info["noise_hpa"] < 5


# ---------------------------------------------------------------- weak holds carry
@pytest.mark.parametrize("points", [RUN1_FOREIGN, RUN1_OURS, TAKE2_OURS])
def test_trench_pick_replays_of_the_weak_holds_reach_the_tray(tmp_path, points):
    run, bench, trench, store = make(tmp_path, dict(TRENCH_STATE), chip=sim.trench_chip(CFG))
    bench.gauge_fn = trace(points)
    code, summary = transfer.execute(run, "to-tray")
    assert (code, summary["chip_at"]) == (0, "tray"), summary
    hold = summary["hold"]
    assert hold["first"]["level"] == "weak" and "failing" not in hold
    lifted = next(s for s in run.log["steps"] if s["what"] == "lifted")
    assert lifted["hold"] == "weak"


def test_weak_hold_is_carried_slowly_without_stage_overlap(tmp_path):
    run, bench, trench, store = make(tmp_path, dict(TRENCH_STATE), chip=sim.trench_chip(CFG))
    bench.gauge_fn = trace(RUN1_OURS)
    marks = held_moves(bench)
    code, summary = transfer.execute(run, "to-tray")
    assert code == 0, summary
    start = next(i for op, i in marks if op == "suck")
    end = next(i for op, i in marks if op == "off" and i > start)
    held = bench.moves[start:end]
    assert held and max(m["speed"] for m in held) <= CFG.vacuum["weak_speed"]
    # The stage is in before the arm goes along the tray route.
    for move in held:
        if move["to"][1] < -200 and move["to"][2] >= 100:
            assert move["stage"]["top"] == pytest.approx(dict(CFG.stage["in"])["top"])


def test_stable_weak_tray_hold_is_placed_at_weak_speed(tmp_path):
    run, bench, *_ = make(tmp_path)
    bench.gauge_fn = trace([(0, -420), (1, -300)])
    marks = held_moves(bench)
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["chip_at"]) == (0, "trench"), summary
    assert summary["hold"]["level"] == "weak"
    start = next(i for op, i in marks if op == "suck")
    end = next(i for op, i in marks if op == "off" and i > start)
    assert max(m["speed"] for m in bench.moves[start:end]) <= CFG.vacuum["weak_speed"]
    for move in bench.moves[start:end]:  # stage out only after the arm route: no overlap
        if move["to"][1] < -200 and move["to"][2] >= 100:
            assert move["stage"]["bottom"] == pytest.approx(dict(CFG.stage["in"])["bottom"])


# ---------------------------------------------------------------- failing holds
@pytest.mark.parametrize(
    "points, noise, where",
    [
        ([(0, -380), (6, -380), (12, -80)], 4.0, "after the lift"),  # fast leak: slope
        ([(0, -300), (10, -300), (50, -200)], 4.0, "at PARK"),  # leak: a rise to near the floor
        ([(0, -300)], 40.0, "after the lift"),  # noisy
    ],
)
def test_failing_trench_hold_puts_the_chip_back_in_the_trench(tmp_path, points, noise, where):
    run, bench, trench, store = make(tmp_path, dict(TRENCH_STATE), chip=sim.trench_chip(CFG))
    bench.gauge_fn = trace(points, noise)
    marks = held_moves(bench)
    code, summary = transfer.execute(run, "to-tray")
    assert (code, summary["stop"]["code"]) == (3, "HOLD_FAILING"), summary
    message = summary["stop"]["message"]
    assert where in message and "back in the trench" in message
    assert store.state["chip_at"] == "trench" and summary["stop"]["held"] is False
    assert summary["hold"]["failing"]["where"] == where
    off = next(i for op, i in marks if op == "off")  # the first off: the put back
    release = bench.moves[off - 1]["to"]
    assert release[0] > 300 and release[2] == pytest.approx(CFG.trench["release_z"])
    assert plan.pose_class(bench.pose, CFG) == "park"


def test_falling_tray_hold_puts_the_chip_back_on_the_tray(tmp_path):
    run, bench, *_ = make(tmp_path)
    bench.gauge_fn = trace([(0, -650), (3, -650), (13, -50)])
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["stop"]["code"]) == (3, "HOLD_FAILING"), summary
    assert "back on the tray" in summary["stop"]["message"]
    assert summary["chip_at"] == "tray" and summary["stop"]["held"] is False
    assert plan.pose_class(bench.pose, CFG) == "look"
    assert not [m for m in bench.moves if m["to"][0] > 300]  # never went to the trench


def test_plain_air_during_a_carry_stops_as_hold_lost_with_the_suction_on(tmp_path):
    run, bench, *_ = make(tmp_path)
    bench.gauge_fn = trace([(0, -650), (20, -650), (20.1, -190)], 2.0)
    marks = held_moves(bench)
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["stop"]["code"]) == (3, "HOLD_LOST"), summary
    assert "over the floor" in summary["stop"]["message"]
    assert summary["stop"]["held"] is True
    assert [op for op, _ in marks] == ["suck"]  # no suction off after the stop


def test_resume_judges_the_start_window_and_carries_a_weak_hold(tmp_path):
    state = {
        "chip_at": "cup",
        "chip": {"size": [3.4, 12.9]},
        "run": {
            "cmd": "to-tray",
            "phase": "recover",
            "goal": [375.964, -90.271],
            "stopped": {"code": "HOLD_LOST", "message": "x", "resume": False},
        },
        "kept_enabled": True,
    }
    park = (*CFG.park, CFG.travel_z, float(CFG.arm["place_r"]))
    stage_out = dict(CFG.stage["out"])
    run, bench, *_ = make(tmp_path, state, pose=park, stage={**stage_out, "insert": 0.0})
    bench.vacuum("suck")
    bench.sealed = True
    bench.seal_t = bench.clock
    bench.tray_held = ({"xy": None, "size": [3.4, 12.9], "yaw_deg": 0.0}, (0.0, 0.0))
    bench.gauge_fn = trace([(0, -306), (5, -311), (60, -358)])
    code, summary = transfer.execute(run, "resume")
    assert (code, summary["chip_at"]) == (0, "tray"), summary
    start = next(s for s in run.log["steps"] if s.get("where") == "at the resume start")
    assert start["cls"] == "weak"


# 2026-12-22 test series 1, cycle 1 (tray pick, seconds since the seal in the simulator):
# sealed -445, about -433 on the route, a step to -379 before PARK, then -392 steady.
CYCLE1 = [(0, -445), (8, -445), (31, -433), (35, -379), (60, -392), (130, -391)]


def test_cycle1_step_to_a_steady_sealed_level_is_held(tmp_path):
    run, bench, *_ = make(tmp_path)
    bench.gauge_fn = trace(CYCLE1, 2.0)
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["chip_at"]) == (0, "trench"), summary
    assert summary["hold"]["level"] == "sealed" and "failing" not in summary["hold"]
    classes = [s["cls"] for s in run.log["steps"] if s["what"] == "hold"]
    assert classes == ["sealed"] * 4


def test_a_continuing_leak_in_a_carry_is_falling(tmp_path):
    run, bench, *_ = make(tmp_path)
    bench.gauge_fn = trace([(0, -460), (8, -460), (98, -235)], 2.0)  # +2.5 hPa/s
    code, summary = transfer.execute(run, "to-crucible")
    assert code == 0, summary  # the goal is the nearest safe place: placed, at weak speed
    failing = summary["hold"]["failing"]
    assert failing["class"] == "falling" and failing["where"] in ("at PARK", "above the target")
