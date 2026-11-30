"""Train the chip weights of the wrist camera further on a labeled set.

    python scripts/wrist_chip_train.py DATASET OUT --weights WEIGHTS --val PREFIX [PREFIX ...]
        [--add DATASET ...] [--epochs N] [--batch N] [--prepare-only]

DATASET has `images/` and `labels/`, as `scripts/wrist_chip_dataset.py` writes them. `--add`
gives more sets of the same form, such as the sets of `scripts/wrist_chip_paste.py`. OUT gets
`data/`, the frames as the detector gets them, and `runs/`, the result of the training. The
new weights are `OUT/runs/weights/best.pt`. Datasets and weights do not go into Git.

The vision service cuts the centre 4:3 region of a wrist camera frame and stretches it to
1280 x 1280 (`vision.localizer`). The script does the same to each image and moves the labels
with it. An image whose name starts with a PREFIX goes to the validation part. A file name
starts with the name of its layout, so the split is by layout.

The training starts from WEIGHTS and keeps their 2 classes, Chip and Robotic Arm. Run the
script in an environment that has `ultralytics`, such as the vision environment.
"""

import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from vision.service import WRIST_INPUT_SIZE


def prepare(dataset, out, prefixes, size=WRIST_INPUT_SIZE):
    """Write the training folder. Return {"train": [images, labels], "val": [images, labels]}."""
    dataset, out = Path(dataset), Path(out)
    counts = {"train": [0, 0], "val": [0, 0]}
    for part in counts:
        (out / "images" / part).mkdir(parents=True, exist_ok=True)
        (out / "labels" / part).mkdir(parents=True, exist_ok=True)
    for path in sorted((dataset / "images").iterdir()):
        part = "val" if path.stem.startswith(tuple(prefixes)) else "train"
        image = cv2.imread(str(path))
        height, width = image.shape[:2]
        crop = min(width, round(height * 4 / 3))
        left = (width - crop) // 2
        # The same resize as `Localizer.predict`: it smooths when it makes the frame smaller.
        region = Image.fromarray(image[:, left : left + crop, ::-1].copy())
        view = np.asarray(region.resize((size, size), Image.Resampling.BILINEAR))[:, :, ::-1]
        target = out / "images" / part / f"{path.stem}.jpg"
        cv2.imwrite(str(target), view, [cv2.IMWRITE_JPEG_QUALITY, 95])
        lines = []
        for line in (dataset / "labels" / f"{path.stem}.txt").read_text().splitlines():
            points = np.array(line.split()[1:], float).reshape(-1, 2)
            points[:, 0] = (points[:, 0] * width - left) / crop
            if points[:, 0].min() < 0 or points[:, 0].max() > 1:
                continue  # the chip is not fully inside the region that the detector gets
            lines.append("0 " + " ".join(f"{value:.6f}" for value in points.ravel()))
        (out / "labels" / part / f"{path.stem}.txt").write_text("".join(f"{x}\n" for x in lines))
        counts[part][0] += 1
        counts[part][1] += len(lines)
    names = "names:\n  0: Chip\n  1: Robotic Arm\n"
    (out / "data.yaml").write_text(
        f"path: {out.resolve()}\ntrain: images/train\nval: images/val\n{names}"
    )
    return counts


def train(weights, data, runs, epochs, batch, size=WRIST_INPUT_SIZE):
    """Chips lie at any angle, so the frames are turned and flipped. The frames have no arm."""
    from ultralytics import YOLO

    YOLO(str(weights), task="segment").train(
        data=str(Path(data) / "data.yaml"),
        imgsz=size,
        epochs=epochs,
        batch=batch,
        project=str(Path(runs).parent.resolve()),
        name=Path(runs).name,
        exist_ok=True,
        device=0,
        workers=4,
        amp=False,  # the check of mixed precision downloads a model
        mosaic=0.0,  # as for the weights that the training starts from
        degrees=180.0,
        flipud=0.5,
        fliplr=0.5,
        scale=0.2,
        translate=0.1,
        hsv_v=0.5,
        hsv_s=0.5,
        overlap_mask=False,
        patience=0,
        plots=False,
        verbose=False,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset")
    parser.add_argument("out")
    parser.add_argument(
        "--weights", required=True, help="the weights that the training starts from"
    )
    parser.add_argument("--val", nargs="+", required=True, metavar="PREFIX")
    parser.add_argument("--add", nargs="+", default=[], metavar="DATASET", help="more sets")
    parser.add_argument("--epochs", type=int, default=60)
    parser.add_argument("--batch", type=int, default=4)
    parser.add_argument("--prepare-only", action="store_true")
    arguments = parser.parse_args(argv)
    out = Path(arguments.out)
    counts = {"train": [0, 0], "val": [0, 0]}
    for dataset in (arguments.dataset, *arguments.add):
        for part, added in prepare(dataset, out / "data", arguments.val).items():
            counts[part] = [counts[part][0] + added[0], counts[part][1] + added[1]]
    print({part: {"images": n, "labels": m} for part, (n, m) in counts.items()})
    if min(count[0] for count in counts.values()) == 0:
        parser.error("The training part or the validation part has no image.")
    if not arguments.prepare_only:
        train(arguments.weights, out / "data", out / "runs", arguments.epochs, arguments.batch)


if __name__ == "__main__":
    main()
