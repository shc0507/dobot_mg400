"""Make labeled wrist camera frames of chips on other surfaces: paste known chips onto empty frames.

    python scripts/wrist_chip_paste.py OUT --chips DATASET [DATASET ...] --empty DIR [DIR ...]
        [--count N] [--prefix NAME] [--seed S] [--scale MIN MAX] [--bare SHARE]

DATASET has `images/` and `labels/` of chips on the plain grey tray, as
`scripts/wrist_chip_dataset.py` writes them. Each DIR holds `3840x2160` frames of a surface
with no chip in view. OUT gets `images/` and `labels/` in the same form as DATASET.

The script cuts each labeled chip out of its tray frame. It pastes chips at random places,
turns, sizes and brightness into the region of an empty frame that the detector gets. The
label is the outline of the pasted chip, so no person and no model marks a chip. A share of
the frames gets no chip: holes, screws and markers are not chips.
"""

import argparse
from pathlib import Path

import cv2
import numpy as np

REACH_PX = 2  # a label can be this far inside the real edge of its chip
RING_PX = 14  # the tray around a chip, for its grey
CONTRAST = (14.0, 30.0)  # Lab distance from the grey: not the chip, fully the chip
DARKER = 10.0  # Lab lightness below the grey
COLOUR = 8.0  # Lab colour distance from the grey
POINTS = 32  # the most corners of a label
ARM = (2400, 1400)  # the arm is in view right of this x and above this y
GAP_PX = 6  # the least distance between 2 pasted chips
SUFFIXES = {".jpg", ".jpeg", ".png"}


def cutout(image, polygon):
    """Return the pixels of 1 labeled chip and its mask (0 to 1), or None at the frame edge.

    The tray is plain grey. The mask is the pixels in and near the label that differ from the
    grey around the chip, so the cut has no pixel of the tray.
    """
    polygon = np.asarray(polygon, np.float32)
    reach = REACH_PX + RING_PX
    x0, y0 = np.floor(polygon.min(0)).astype(int) - reach
    x1, y1 = np.ceil(polygon.max(0)).astype(int) + reach + 1
    if x0 < 0 or y0 < 0 or x1 > image.shape[1] or y1 > image.shape[0]:
        return None
    patch = image[y0:y1, x0:x1]
    label = np.zeros(patch.shape[:2], np.uint8)
    cv2.fillPoly(label, [np.round(polygon - [x0, y0]).astype(np.int32)], 1)
    near = cv2.dilate(label, np.ones((2 * REACH_PX + 1,) * 2, np.uint8))
    lab = cv2.cvtColor(patch, cv2.COLOR_BGR2LAB).astype(np.float32)
    grey = np.median(lab[near == 0], axis=0)
    low, high = CONTRAST
    mask = np.clip((np.linalg.norm(lab - grey, axis=2) - low) / (high - low), 0, 1) * near
    # The camera makes a bright line around a dark object. That line is the tray, so a pixel
    # of the chip is darker than the tray or has a colour.
    colour = np.linalg.norm(lab[..., 1:] - grey[1:], axis=2) > COLOUR
    mask = mask * ((lab[..., 0] < grey[0] - DARKER) | colour)
    count, parts = cv2.connectedComponents((mask > 0.5).astype(np.uint8))
    if count < 2:
        return None
    main = max(range(1, count), key=lambda part: int((label[parts == part]).sum()))
    mask = (mask * (parts == main)).astype(np.float32)
    # A glint on the chip can have the grey of the tray: the chip has no hole.
    contours = cv2.findContours((mask > 0.5).astype(np.uint8), cv2.RETR_EXTERNAL, 2)[0]
    solid = cv2.fillPoly(np.zeros_like(label), contours, 1)
    mask = np.maximum(mask, cv2.erode(solid, np.ones((3, 3), np.uint8)).astype(np.float32))
    # The colour test gives a ragged edge. A chip has straight edges: smooth the edge.
    mask = cv2.GaussianBlur((mask > 0.5).astype(np.float32), (0, 0), 1.5)
    return patch.copy(), np.clip((mask - 0.5) * 2.5 + 0.5, 0, 1)


def read_chips(dataset):
    """Return the cutouts of all labeled chips of 1 dataset."""
    dataset, chips = Path(dataset), []
    for path in sorted((dataset / "images").iterdir()):
        if path.suffix.lower() not in SUFFIXES:
            continue
        image = cv2.imread(str(path))
        height, width = image.shape[:2]
        for line in (dataset / "labels" / f"{path.stem}.txt").read_text().splitlines():
            points = np.array(line.split()[1:], float).reshape(-1, 2) * [width, height]
            chip = cutout(image, points)
            if chip is not None:
                chips.append(chip)
    return chips


def outline(mask):
    """Return the outline of a mask as POINTS corners or fewer, or None."""
    contours = cv2.findContours(
        (mask > 0.5).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
    )[0]
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    step = 0.25
    points = contour
    while len(points) > POINTS:
        points = cv2.approxPolyDP(contour, step, True)
        step *= 1.5
    return points.reshape(-1, 2).astype(float) if len(points) >= 3 else None


def paste(frame, taken, chip, centre, degrees, scale, gain, tint, span=None, veil=0.0, edge=0.0):
    """Paste 1 chip into `frame` at `centre`. Return its outline, or None if the place is taken.

    `taken` is the mask of the chips that the frame has; the function adds the new chip to it.
    `span` is the x range that the outline must stay in. `veil` mixes this share of the surface
    brightness into the chip: a bright surface makes a dark chip lighter in the camera. `edge`
    is the strength of the sharpening that the camera does: it makes a bright line around a
    dark chip on a bright surface.
    """
    pixels, mask = chip
    height, width = mask.shape
    side = int(np.ceil(np.hypot(height, width) * scale)) + 4
    turn = cv2.getRotationMatrix2D((width / 2, height / 2), degrees, scale)
    turn[:, 2] += side / 2 - np.array([width / 2, height / 2])
    if scale < 1:  # smooth before the frame gets smaller, as a lens does
        sigma = 0.5 * (1 / scale - 1) + 1e-3
        pixels, mask = (
            cv2.GaussianBlur(pixels, (0, 0), sigma),
            cv2.GaussianBlur(mask, (0, 0), sigma),
        )
    pixels = cv2.warpAffine(pixels, turn, (side, side), flags=cv2.INTER_LINEAR)
    mask = cv2.warpAffine(mask, turn, (side, side), flags=cv2.INTER_LINEAR)
    x0, y0 = int(round(centre[0] - side / 2)), int(round(centre[1] - side / 2))
    if x0 < 0 or y0 < 0 or x0 + side > frame.shape[1] or y0 + side > frame.shape[0]:
        return None
    space = taken[y0 : y0 + side, x0 : x0 + side]
    solid = (mask > 0.5).astype(np.uint8)
    if (cv2.dilate(solid, np.ones((2 * GAP_PX + 1,) * 2, np.uint8)) & space).any():
        return None
    points = outline(mask)
    if points is None:
        return None
    points += [x0, y0]
    if span is not None and not (span[0] <= points[:, 0].min() and points[:, 0].max() < span[1]):
        return None
    space |= solid
    region = frame[y0 : y0 + side, x0 : x0 + side]
    colour = pixels.astype(np.float32) * gain * np.asarray(tint, np.float32)
    surface = region[solid == 0].reshape(-1, 3).mean(0) if (solid == 0).any() else 0.0
    colour = (1 - veil) * colour + veil * surface
    mixed = mask[..., None] * colour + (1 - mask[..., None]) * region
    if edge > 0:
        sharp = mixed + edge * (mixed - cv2.GaussianBlur(mixed, (0, 0), 2.0))
        near = cv2.dilate(solid, np.ones((9, 9), np.uint8)).astype(np.float32)
        near = cv2.GaussianBlur(near, (0, 0), 2.0)[..., None]
        mixed = near * sharp + (1 - near) * mixed
    region[:] = np.round(np.clip(mixed, 0, 255))
    return points


def tone(frame, rng):
    """Change the exposure and the white balance of a frame, as the camera does by itself."""
    gains = rng.uniform(0.88, 1.12, 3) * rng.uniform(0.8, 1.2)
    gamma = rng.uniform(0.75, 1.35)
    table = 255.0 * (np.arange(256)[:, None] / 255.0) ** gamma * gains
    return cv2.LUT(frame, np.clip(table, 0, 255).astype(np.uint8)[:, None, :])


def compose(frame, chips, rng, scale=(0.55, 1.15), most=10):
    """Paste 1 to `most` chips into the region that the detector gets. Return the outlines."""
    height, width = frame.shape[:2]
    crop = min(width, round(height * 4 / 3))
    left = (width - crop) // 2
    taken = np.zeros((height, width), np.uint8)
    outlines = []
    size = rng.uniform(*scale)  # 1 surface height for the frame
    for _ in range(int(rng.integers(1, most + 1))):
        chip = chips[int(rng.integers(len(chips)))]
        if size > 1.0 and rng.uniform() < 0.5:  # the lens is soft when the surface is near
            soft = rng.uniform(0.3, 1.2)
            chip = tuple(cv2.GaussianBlur(part, (0, 0), soft) for part in chip)
        for _ in range(20):
            centre = rng.uniform([left, 0], [left + crop, height])
            if centre[0] > ARM[0] * width / 3840 and centre[1] < ARM[1] * height / 2160:
                continue
            points = paste(
                frame,
                taken,
                chip,
                centre,
                rng.uniform(0, 360),
                size * rng.uniform(0.95, 1.05),
                rng.uniform(0.6, 1.5),
                rng.uniform(0.9, 1.1, 3),
                (left, left + crop),
                rng.uniform(0.0, 0.3),
                rng.uniform(0.0, 1.5),
            )
            if points is not None:
                outlines.append(points)
                break
    return outlines


def build(out, datasets, empties, count, prefix="paste", seed=0, scale=(0.55, 1.15), bare=0.15):
    """Write `count` frames. Return (frames with chips, frames with no chip, labels)."""
    out, rng = Path(out), np.random.default_rng(seed)
    (out / "images").mkdir(parents=True, exist_ok=True)
    (out / "labels").mkdir(parents=True, exist_ok=True)
    chips = [chip for dataset in datasets for chip in read_chips(dataset)]
    frames = sorted(
        p for folder in empties for p in Path(folder).iterdir() if p.suffix.lower() in SUFFIXES
    )
    if not chips or not frames:
        raise ValueError("No chip or no empty frame.")
    with_chips = labels = 0
    for number in range(count):
        frame = cv2.imread(str(frames[number % len(frames)]))
        height, width = frame.shape[:2]
        outlines = [] if rng.uniform() < bare else compose(frame, chips, rng, scale)
        frame = tone(frame, rng)
        name = f"{prefix}_{number:05d}"
        cv2.imwrite(str(out / "images" / f"{name}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
        lines = [
            "0 " + " ".join(f"{value:.6f}" for value in (points / [width, height]).ravel())
            for points in outlines
        ]
        (out / "labels" / f"{name}.txt").write_text("".join(f"{line}\n" for line in lines))
        with_chips += bool(outlines)
        labels += len(outlines)
    return with_chips, count - with_chips, labels


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--chips", nargs="+", required=True, metavar="DATASET")
    parser.add_argument("--empty", nargs="+", required=True, metavar="DIR")
    parser.add_argument("--count", type=int, default=600)
    parser.add_argument("--prefix", default="paste", help="start of each file name")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--scale", nargs=2, type=float, default=(0.55, 1.15), metavar=("MIN", "MAX")
    )
    parser.add_argument("--bare", type=float, default=0.15, help="share of frames with no chip")
    arguments = parser.parse_args(argv)
    try:
        counts = build(
            arguments.out,
            arguments.chips,
            arguments.empty,
            arguments.count,
            arguments.prefix,
            arguments.seed,
            arguments.scale,
            arguments.bare,
        )
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(dict(zip(("frames_with_chips", "frames_with_no_chip", "labels"), counts)))


if __name__ == "__main__":
    main()
