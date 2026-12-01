"""The chip shuffle and the training folder run offline: a simulated bench, no detector."""

import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from vision import wrist_camera

ROOT = Path(__file__).resolve().parents[1]
WORLD = Path(__file__).parent / "fixtures/collision_world.json"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_test", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def shuffle():
    return load("wrist_chip_shuffle")


def clear(pick, place, turn):
    return None


def sim_run(shuffle, out, seed=1, **options):
    rng = np.random.default_rng(seed)
    bench = shuffle.Sim(wrist_camera.load(), rng)
    edit = options.pop("edit", None)
    if edit:
        edit(bench)
    log = shuffle.run(bench, out, rng, clear, nap=lambda seconds: None, **options)
    return bench, log


def test_a_run_moves_the_chips_and_takes_the_looks_of_each_layout(shuffle, tmp_path):
    bench, log = sim_run(shuffle, tmp_path, layouts=2, move=2)

    assert log["result"] == "done"
    assert [move["result"] for move in log["moves"]] == ["placed"] * 4
    assert [move["layout"] for move in log["moves"]] == [0, 0, 1, 1]
    # The 3 chips take turns: the first chip moves again only after the 2 others.
    assert [move["chip"] for move in log["moves"]][3] == log["moves"][0]["chip"]
    for move in log["moves"]:
        assert move["tries"] == [[0.0, -700.0]] and move["error_mm"] == [0.0, 0.0]
        assert abs(move["turn"]) <= shuffle.TURN
    assert bench.lowest >= shuffle.PLATE + shuffle.CHIP_MM  # the cup stays at or above the chip top
    assert bench.pose == list(shuffle.LOOK) and not bench.on
    for layout in ("L000", "L001"):
        frames = json.loads((tmp_path / layout / "frames.json").read_text())
        assert len(frames) == 16 and len({tuple(frame["pose"]) for frame in frames}) == 16
        assert {frame["pose"][2] for frame in frames} == {shuffle.LOOK[2]}
        image = cv2.imread(str(tmp_path / layout / frames[0]["image"]))
        assert image.shape[:2] == (2160, 3840)
    assert json.loads((tmp_path / "shuffle.json").read_text())["result"] == "done"


def test_a_pick_test_takes_no_looks_and_moves_a_chip_more_than_once(shuffle, tmp_path):
    _, log = sim_run(shuffle, tmp_path, move=5, looks=False)

    assert log["result"] == "done" and len(log["moves"]) == 5
    assert not list(tmp_path.glob("L*"))


def test_without_a_seal_at_the_pick_point_the_cup_tries_across_the_width(shuffle, tmp_path):
    def off_centre(bench):
        # The service gives each chip 0.7 mm from its real place, across the chip width.
        bench.chips = bench.chips[:1]
        bench.chips[0][4] = 0.0  # the width is along x
        bench.error = np.array([0.7, 0.0])
        bench.reach = 0.4

    _, log = sim_run(shuffle, tmp_path, move=1, looks=False, edit=off_centre)

    (move,) = log["moves"]
    offsets = [offset for offset, _ in move["tries"]]
    assert offsets[0] == 0.0 and abs(offsets[-1]) == 0.5 and move["offset"] == offsets[-1]
    assert move["tries"][0][1] == shuffle.FREE_AIR and move["result"] == "placed"
    assert move["picked_at"] == pytest.approx(np.add(move["pick"], [-0.5, 0.0]), abs=0.01)


def test_2_missed_picks_in_a_row_stop_the_run(shuffle, tmp_path):
    def far_off(bench):
        bench.error = np.array([4.0, 4.0])

    bench, log = sim_run(shuffle, tmp_path, move=3, looks=False, edit=far_off)

    assert [move["result"] for move in log["moves"]] == ["missed", "missed"]
    assert "2 picks in a row failed" in log["result"]
    assert not bench.on and bench.held is None


def test_a_stop_file_ends_the_run_before_the_next_chip(shuffle, tmp_path):
    (tmp_path / "STOP").write_text("")

    _, log = sim_run(shuffle, tmp_path)

    assert log["moves"] == [] and "STOP" in log["result"]


def test_a_chip_that_moved_without_a_pick_stops_the_run(shuffle):
    before = [{"xy": [0.0, 0.0]}, {"xy": [30.0, 0.0]}]
    moved = [{"xy": [0.0, 20.0]}, {"xy": [34.0, 0.0]}]

    assert shuffle.match(before, [{"xy": [30.5, 0.0]}, {"xy": [0.0, 20.0]}], 0, (0.0, 21.0)) == [
        {"xy": [0.0, 20.0]},
        {"xy": [30.5, 0.0]},
    ]
    with pytest.raises(shuffle.Stop, match="chip 1 is not at"):
        shuffle.match(before, moved, 0, (0.0, 21.0))
    with pytest.raises(shuffle.Stop, match="2 chips before, 1 after"):
        shuffle.match(before, moved[:1])


def test_no_move_goes_below_the_floor(shuffle):
    bench = shuffle.Sim(wrist_camera.load(), np.random.default_rng(1))

    with pytest.raises(shuffle.Stop, match="below the floor"):
        bench.move((0.0, -250.0, shuffle.FLOOR - 0.1, 0.0), 2, check=False)
    with pytest.raises(shuffle.Stop, match="below the floor"):
        shuffle.Bench(None).move((0.0, -250.0, shuffle.FLOOR - 0.1, 0.0), 2, check=False)


def test_the_tray_frame_comes_from_marker_0_and_1_other_marker(shuffle):
    origin, first, second = shuffle.tray_frame({0: [40.0, -186.0], 2: [-109.0, -186.0]})
    assert origin.tolist() == [40.0, -186.0]
    assert first.tolist() == [0.0, -1.0] and second.tolist() == [-1.0, 0.0]

    origin, first, second = shuffle.tray_frame({0: [40.0, -186.0], 1: [40.0, -335.0]})
    assert first.tolist() == [0.0, -1.0] and second.tolist() == [-1.0, 0.0]

    with pytest.raises(shuffle.Stop, match="only the tray markers"):
        shuffle.tray_frame({1: [40.0, -335.0], 2: [-109.0, -186.0]})


def test_the_width_direction_of_an_outline(shuffle):
    across, size = shuffle.across_width(cv2.boxPoints(((10.0, 20.0), (4.0, 13.0), 30.0)))

    assert size == [4.0, 13.0]
    angle = np.radians(30.0)
    assert abs(np.dot(across, [np.cos(angle), np.sin(angle)])) == pytest.approx(1.0, abs=1e-4)


def test_a_path_with_the_wrist_joint_above_its_limit_is_refused(shuffle):
    pytest.importorskip("fcl")
    r0 = shuffle.LOOK[3]
    start = (0.0, -250.0, shuffle.CLEAR, r0)
    j4 = shuffle.collision.World(WORLD, None).solve(start)[3]

    assert shuffle.out_of_range(WORLD, start, start) is None
    high = (0.0, -250.0, shuffle.CLEAR, r0 + (shuffle.J4_MAX - j4) + 5.0)
    assert "J4" in shuffle.out_of_range(WORLD, start, high)


def test_the_training_folder_has_the_frames_as_the_detector_gets_them(tmp_path):
    train = load("wrist_chip_train")
    dataset = tmp_path / "set"
    (dataset / "images").mkdir(parents=True)
    (dataset / "labels").mkdir()
    image = np.full((90, 160, 3), 160, np.uint8)  # the centre 4:3 region is x 20 to 140
    image[:, 80:] = (0, 0, 255)
    inside = "0 0.5 0.2 0.75 0.2 0.75 0.6"
    outside = "0 0.05 0.2 0.3 0.2 0.3 0.6"
    for name in ("L000_v00", "L000_v01", "L001_v00"):
        cv2.imwrite(str(dataset / "images" / f"{name}.png"), image)
        (dataset / "labels" / f"{name}.txt").write_text(f"{inside}\n{outside}\n")

    counts = train.prepare(dataset, tmp_path / "data", ["L001"], size=64)

    assert counts == {"train": [2, 2], "val": [1, 1]}
    view = cv2.imread(str(tmp_path / "data/images/val/L001_v00.jpg"))
    assert view.shape == (64, 64, 3)
    assert view[32, 8, 2] < 200 < view[32, 56, 2] and view[32, 56, 0] < 60
    (label,) = (tmp_path / "data/labels/train/L000_v01.txt").read_text().splitlines()
    assert [float(value) for value in label.split()[1:]] == pytest.approx(
        [0.5, 0.2, 5 / 6, 0.2, 5 / 6, 0.6], abs=1e-5
    )
    assert "0: Chip\n  1: Robotic Arm" in (tmp_path / "data/data.yaml").read_text()


def test_the_training_folder_takes_more_than_1_set(tmp_path, capsys):
    train = load("wrist_chip_train")
    image = np.full((90, 160, 3), 160, np.uint8)
    for folder, names in (("tray", ("L000_v00", "L001_v00")), ("paste", ("pt_0", "pv_0", "pv_1"))):
        (tmp_path / folder / "images").mkdir(parents=True)
        (tmp_path / folder / "labels").mkdir()
        for name in names:
            cv2.imwrite(str(tmp_path / folder / "images" / f"{name}.png"), image)
            (tmp_path / folder / "labels" / f"{name}.txt").write_text(
                "0 0.5 0.2 0.75 0.2 0.75 0.6\n"
            )

    arguments = [str(tmp_path / "tray"), str(tmp_path / "out"), "--weights", "none.pt"]
    train.main(
        [*arguments, "--add", str(tmp_path / "paste"), "--val", "L001", "pv_", "--prepare-only"]
    )

    assert (
        "'train': {'images': 2, 'labels': 2}, 'val': {'images': 3, 'labels': 3}"
        in capsys.readouterr().out
    )
    assert len(list((tmp_path / "out/data/images/val").iterdir())) == 3
