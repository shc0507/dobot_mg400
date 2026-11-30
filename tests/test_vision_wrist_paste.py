import importlib.util
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SIZE = (1280, 720)
GREY = (150, 152, 148)


def load():
    path = ROOT / "scripts/wrist_chip_paste.py"
    spec = importlib.util.spec_from_file_location("wrist_chip_paste_test", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def corners(centre, size, degrees):
    return cv2.boxPoints((centre, size, degrees)).astype(np.float64)


def tray_frame(chips):
    """A grey tray with dark chips. The camera makes a bright line around each chip."""
    frame = np.full((SIZE[1], SIZE[0], 3), GREY, np.uint8)
    for centre, size, degrees in chips:
        halo = corners(centre, (size[0] + 4, size[1] + 4), degrees)
        cv2.fillPoly(frame, [np.round(halo).astype(np.int32)], (190, 192, 188))
        cv2.fillPoly(
            frame, [np.round(corners(centre, size, degrees)).astype(np.int32)], (25, 20, 30)
        )
    return frame


def area(points):
    return cv2.contourArea(np.asarray(points, np.float32))


def test_cutout_has_the_chip_and_not_the_bright_line_or_the_tray():
    script = load()
    chip = ((400.0, 300.0), (30.0, 90.0), 20.0)
    frame = tray_frame([chip])
    # The label is 2 pixels larger than the chip on each side: it takes in the bright line.
    label = corners(chip[0], (chip[1][0] + 4, chip[1][1] + 4), chip[2])
    pixels, mask = script.cutout(frame, label)
    assert pixels.shape[:2] == mask.shape
    assert (mask > 0.5).sum() == pytest.approx(30 * 90, rel=0.06)
    assert pixels[mask > 0.9].max() < 80
    assert script.cutout(frame, label - [395.0, 0.0]) is None  # at the frame edge


def test_paste_gives_the_outline_of_the_pasted_chip_and_keeps_chips_apart():
    script = load()
    chip = ((400.0, 300.0), (30.0, 90.0), 0.0)
    cut = script.cutout(tray_frame([chip]), corners(*chip))
    frame = np.full((SIZE[1], SIZE[0], 3), (40, 90, 200), np.uint8)
    taken = np.zeros(frame.shape[:2], np.uint8)
    points = script.paste(frame, taken, cut, (700.0, 400.0), 90.0, 0.5, 1.0, (1.0, 1.0, 1.0))
    assert len(points) <= script.POINTS
    assert area(points) == pytest.approx(15 * 45, rel=0.15)
    assert points.mean(0) == pytest.approx([700, 400], abs=1.5)
    assert np.ptp(points[:, 0]) > np.ptp(points[:, 1])  # turned by 90 degrees
    assert frame[400, 700].max() < 80 and tuple(frame[400, 760]) == (40, 90, 200)
    assert taken[400, 700] == 1
    before = frame.copy()
    assert script.paste(frame, taken, cut, (705.0, 402.0), 0.0, 0.5, 1.0, (1.0, 1.0, 1.0)) is None
    assert script.paste(frame, taken, cut, (5.0, 5.0), 0.0, 1.0, 1.0, (1.0, 1.0, 1.0)) is None
    span = (0, 300)
    assert script.paste(frame, taken, cut, (310.0, 200.0), 0.0, 1.0, 1.0, (1, 1, 1), span) is None
    assert (frame == before).all()


def test_build_writes_frames_with_exact_labels_inside_the_detector_region(tmp_path):
    script = load()
    dataset = tmp_path / "tray"
    (dataset / "images").mkdir(parents=True)
    (dataset / "labels").mkdir()
    chips = [((400.0, 300.0), (30.0, 90.0), 20.0), ((800.0, 500.0), (24.0, 70.0), -60.0)]
    cv2.imwrite(str(dataset / "images" / "a.png"), tray_frame(chips))
    lines = ["0 " + " ".join(f"{v:.6f}" for v in (corners(*chip) / SIZE).ravel()) for chip in chips]
    (dataset / "labels" / "a.txt").write_text("\n".join(lines) + "\n")
    empty = tmp_path / "empty"
    empty.mkdir()
    rng = np.random.default_rng(0)
    surface = rng.integers(170, 230, (SIZE[1], SIZE[0], 3), dtype=np.uint8)
    cv2.imwrite(str(empty / "plate.png"), surface)

    counts = script.build(tmp_path / "out", [dataset], [empty], 10, prefix="p", seed=1, bare=0.5)

    with_chips, bare, labels = counts
    assert with_chips + bare == 10 and bare >= 1 and labels >= with_chips >= 1
    left, right = (SIZE[0] - 960) / 2 / SIZE[0], (SIZE[0] + 960) / 2 / SIZE[0]
    found = 0
    for number in range(10):
        image = cv2.imread(str(tmp_path / "out" / "images" / f"p_{number:05d}.jpg"))
        assert image.shape[:2] == (SIZE[1], SIZE[0])
        text = (tmp_path / "out" / "labels" / f"p_{number:05d}.txt").read_text()
        for line in text.splitlines():
            kind, *values = line.split()
            points = np.array(values, float).reshape(-1, 2)
            assert kind == "0" and 3 <= len(points) <= script.POINTS
            assert left <= points[:, 0].min() and points[:, 0].max() <= right
            assert 0 <= points[:, 1].min() and points[:, 1].max() <= 1
            # The chip is dark on the light surface at the place of its label.
            x, y = (points.mean(0) * SIZE).astype(int)
            assert image[y, x].mean() < 120
            found += 1
    assert found == labels
    again = script.build(tmp_path / "again", [dataset], [empty], 10, prefix="p", seed=1, bare=0.5)
    assert again == counts
    with pytest.raises(ValueError):
        script.build(tmp_path / "none", [dataset], [tmp_path / "out" / "labels"], 2)


def test_paste_makes_the_chip_lighter_and_puts_a_bright_line_around_it():
    script = load()
    chip = ((400.0, 300.0), (30.0, 90.0), 0.0)
    cut = script.cutout(tray_frame([chip]), corners(*chip))
    plain = np.full((SIZE[1], SIZE[0], 3), 200, np.uint8)
    frames = []
    for veil, edge in ((0.0, 0.0), (0.3, 0.0), (0.0, 1.5)):
        frame, taken = plain.copy(), np.zeros(plain.shape[:2], np.uint8)
        script.paste(frame, taken, cut, (700.0, 400.0), 0.0, 1.0, 1.0, (1, 1, 1), None, veil, edge)
        frames.append(frame.astype(int))
    bare, veiled, sharp = frames
    assert veiled[400, 700].mean() > bare[400, 700].mean() + 30  # the face of the chip
    assert sharp[400, 716].mean() > bare[400, 716].mean() + 15  # the surface beside the long edge
    assert (sharp[400, 780] == bare[400, 780]).all()  # far from the chip nothing changes
