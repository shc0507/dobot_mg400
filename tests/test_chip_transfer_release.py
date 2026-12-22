"""Chip transfer: the release shift record and --release-z (simulated bench, no device)."""

import json

import pytest
from test_chip_transfer import CFG, make, resumed, twin_world  # noqa: F401 - autouse world

from orchestrator.chip_transfer import cli, config, plan, transfer
from orchestrator.chip_transfer.stop import Stop


def scripted_verify(trench, first):
    """The first verify call (after the vent) gives first, or raises it; later calls are
    the simulator's own."""
    calls, original = [], trench.verify

    def verify(path, ref):
        calls.append((str(path), trench.B.pose[2]))
        if len(calls) == 1:
            if isinstance(first, Exception):
                raise first
            return first
        return original(path, ref)

    trench.verify = verify
    return calls


CHIP_FIT = {"length": 10.2, "width": 3.05, "gap_to_rims_mm": {"-Y": 1.0, "+Y": 0.5}}


def placed(summary):
    return summary["result"]["placed"]


def test_release_shifts_separate_the_release_and_the_lift():
    vented = {"offset_from_trench_centre": [-0.2, 0.55], "yaw_to_arm_x_deg": -0.5}
    lifted = {"offset_from_trench_centre": [-0.38, 0.65], "yaw_to_arm_x_deg": -0.98}
    out = plan.release_shifts(0.1, vented, lifted, 13.2)
    assert out["offset_after_vent"] == [-0.2, 0.55] and out["offset_after_lift"] == [-0.38, 0.65]
    assert out["release_shift_y"] == pytest.approx(0.45)
    assert out["lift_shift"] == pytest.approx([-0.18, 0.1, -0.48])
    missing = plan.release_shifts(0.1, None, lifted, 13.2)
    assert missing["offset_after_vent"] is None and missing["lift_shift"] is None
    assert missing["offset_after_lift"] == [-0.38, 0.65]


def lift_after_release(bench, release_z):
    """The moves from the trench release to the first move off the vertical line."""
    i = next(
        i
        for i, m in enumerate(bench.moves)
        if m["to"][0] > 300 and m["to"][2] == pytest.approx(release_z)
    )
    x, y = bench.moves[i]["to"][:2]
    legs = []
    for m in bench.moves[i + 1 :]:
        if m["to"][:2] != [x, y]:
            break
        legs.append(m)
    return bench.moves[i], legs


def test_place_takes_one_frame_after_the_vent_before_the_lift(tmp_path):
    run, bench, trench, store = make(tmp_path)
    vented = {**CHIP_FIT, "offset_from_trench_centre": [0.05, 0.4], "yaw_to_arm_x_deg": 0.1}
    calls = scripted_verify(trench, vented)
    code, summary = transfer.execute(run, "to-crucible")
    assert code == 0, summary
    assert [p.rsplit("/", 1)[1] for p, _ in calls] == ["t_pl_vent.jpg", "t_pl_after.jpg"]
    assert calls[0][1] == pytest.approx(CFG.trench["hover_z"])  # a pause of the lift
    assert calls[1][1] == pytest.approx(CFG.trench["checked_low"])
    # The same vertical lift as before, at the same speed, with 1 stop at the hover height.
    release, legs = lift_after_release(bench, CFG.trench["release_z"])
    assert [m["to"][2] for m in legs] == [CFG.trench["hover_z"], CFG.trench["checked_low"]]
    assert all(m["speed"] == 3 and m["check"] is False for m in legs)
    assert all(m["to"][3] == release["to"][3] for m in legs)
    steps = [s["what"] for s in run.log["steps"]]
    assert steps.index("released") < steps.index("after-vent frame")
    result = placed(summary)
    assert result["offset_after_vent"] == [0.05, 0.4]
    assert result["after_vent_z"] == CFG.trench["hover_z"]
    assert result["offset_after_lift"] == result["offset_from_trench_centre"]
    assert result["release_shift_y"] == pytest.approx(0.4 - result["held_offset_y"])
    assert len(result["lift_shift"]) == 3
    assert store.state["chip"]["result"]["offset_after_vent"] == [0.05, 0.4]


@pytest.mark.parametrize(
    "first", [Stop("CAMERA_VIEW", "sim: no frame"), {"offset_from_trench_centre": None}]
)
def test_a_failed_after_vent_frame_is_noted_and_the_place_goes_on(tmp_path, first):
    run, bench, trench, store = make(tmp_path)
    scripted_verify(trench, first)
    code, summary = transfer.execute(run, "to-crucible")
    assert (code, summary["chip_at"]) == (0, "trench"), summary
    result = placed(summary)
    assert result["offset_after_vent"] is None and result["release_shift_y"] is None
    assert result["offset_after_lift"] is not None
    steps = [s["what"] for s in run.log["steps"]]
    assert "after-vent frame failed" in steps or "after-vent frame: no chip found" in steps


def test_release_z_option_sets_the_release_height_of_the_place_and_of_resume(tmp_path):
    run, bench, *_ = make(tmp_path, release_z=12.8)
    code, summary = transfer.execute(run, "to-crucible")
    assert code == 0, summary
    assert placed(summary)["release_z"] == 12.8
    assert any(m["to"][2] == pytest.approx(12.8) and m["to"][0] > 300 for m in bench.moves)
    # A place from resume uses the option of the resume run.
    run, bench, trench, _ = make(tmp_path / "resume")
    trench.fail.add("held")
    code, summary = transfer.execute(run, "to-crucible")
    assert summary["stop"]["resume_allowed"], summary
    trench.fail.clear()
    again = resumed(run, tmp_path, release_z=13.0)
    code, summary = transfer.execute(again, "resume")
    assert code == 0, summary
    assert placed(summary)["release_z"] == 13.0


@pytest.mark.parametrize("value", ["11.4", "17.6"])
def test_release_z_outside_the_envelope_is_refused(tmp_path, capsys, value):
    text = config.CONFIG.read_text()
    head = text[: text.index("[paths]")]
    cfg_file = tmp_path / "chip_transfer.toml"
    paths = f'runs = "{tmp_path / "runs"}"\nstate = "{tmp_path / "state.json"}"\n'
    cfg_file.write_text(head + "[paths]\n" + paths + 'trench_camera = ""\n')
    for cmd in ("to-crucible", "resume"):
        argv = [cmd, "--sim", "--release-z", value, "--config", str(cfg_file)]
        assert cli.chip_transfer_main(argv) == 1
        last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert last["stop"]["code"] == "ARGS" and "release Z" in last["stop"]["message"]


# 2026-12-22 test series 1, cycle 1: with the cup at Z 13.2 the fit found the cup or the tube.
CUP_FIT = {
    "centre_arm": [377.369, -91.122],
    "length": 15.176,
    "width": 5.049,
    "yaw_to_arm_x_deg": -0.32,
    "offset_from_trench_centre": [-4.341, -0.002],
    "gap_to_rims_mm": {"-Y": -0.039, "+Y": -0.035},
    "gap_to_step_mm": -2.773,
    "gap_to_near_end_mm": 5.919,
}


def test_chip_fit_problems_reject_the_cup_fit():
    problems = plan.chip_fit_problems(CUP_FIT, CFG)
    assert any("width" in p for p in problems) and any("rim -Y" in p for p in problems)
    assert any("step" in p for p in problems)
    landing = {**CHIP_FIT, "offset_from_trench_centre": [-0.296, 0.68], "gap_to_step_mm": 3.7}
    assert plan.chip_fit_problems(landing, CFG) == []
    assert plan.chip_fit_problems({"offset_from_trench_centre": None}, CFG) == ["no chip"]


def test_a_cup_fit_after_the_vent_is_not_valid_and_gives_no_shifts(tmp_path):
    run, bench, trench, store = make(tmp_path)
    scripted_verify(trench, dict(CUP_FIT))
    code, summary = transfer.execute(run, "to-crucible")
    assert code == 0, summary
    result = placed(summary)
    assert result["after_vent_status"].startswith("not valid: width 5.049")
    assert result["offset_after_vent"] is None
    assert result["release_shift_y"] is None and result["lift_shift"] is None
    assert result["offset_after_lift"] is not None and result["after_lift_status"] == "ok"
    assert "after-vent frame: not valid" in [s["what"] for s in run.log["steps"]]


def test_a_release_over_the_hover_height_takes_the_frame_there(tmp_path):
    run, bench, trench, _ = make(tmp_path, release_z=17.0)
    calls = scripted_verify(trench, {**CHIP_FIT, "offset_from_trench_centre": [0.0, 0.2]})
    code, summary = transfer.execute(run, "to-crucible")
    assert code == 0, summary
    assert calls[0][1] == pytest.approx(17.0) and placed(summary)["after_vent_z"] == 17.0
    _, legs = lift_after_release(bench, 17.0)
    assert [m["to"][2] for m in legs] == [CFG.trench["checked_low"]]  # no move down
