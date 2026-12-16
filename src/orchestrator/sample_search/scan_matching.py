"""Cancellable image matching in a private scan worker, without device access."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

from .match_confidence import (
    DEFAULT_CONFIDENCE_THRESHOLD,
)
from .match_confidence import (
    confidence_threshold as validate_threshold,
)
from .match_jobs import safe_directory, save

MATCH_TIMEOUT = 60


def match_pair(
    reference,
    image,
    lens,
    root,
    check,
    *,
    focus_roi=None,
    confidence_threshold=DEFAULT_CONFIDENCE_THRESHOLD,
):
    threshold = validate_threshold(confidence_threshold)
    directory = safe_directory(root) / uuid4().hex
    directory.mkdir(parents=True)
    request = {
        "reference": str(Path(reference).resolve()),
        "image": str(Path(image).resolve()),
        "lens": lens,
        "focus_roi": focus_roi,
        "confidence_threshold": threshold,
    }
    save(directory / "request.json", request)
    environment = dict(os.environ)
    source = str(Path(__file__).resolve().parents[2])
    environment["PYTHONPATH"] = source + os.pathsep + environment.get("PYTHONPATH", "")
    process = None
    try:
        check()
        with (directory / "worker.log").open("wb") as output:
            process = subprocess.Popen(
                [sys.executable, "-m", "orchestrator.sample_search.scan_matching", str(directory)],
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env=environment,
            )
            deadline = time.monotonic() + MATCH_TIMEOUT
            while process.poll() is None:
                check()
                if time.monotonic() >= deadline:
                    raise ValueError(
                        "Image matching timed out. Use a smaller, clearer reference region."
                    )
                time.sleep(0.05)
            check()
            if process.returncode:
                raise ValueError("Image matching failed. Inspect the reference and captured image.")
        return json.loads((directory / "result.json").read_text(encoding="utf-8"))
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=5)


def worker(directory):
    import cv2

    from .matching import match_images

    request = json.loads((directory / "request.json").read_text(encoding="utf-8"))
    cv2.setNumThreads(1)
    reference = cv2.imread(request["reference"])
    image = cv2.imread(request["image"])
    if image is None or reference is None:
        raise ValueError("Search images could not be decoded.")
    left = top = 0
    region = request.get("focus_roi")
    if region:
        from microscope.autofocus import validate_focus_roi

        region = validate_focus_roi(region)
        height, width = image.shape[:2]
        left, top = int(region["x"] * width), int(region["y"] * height)
        right = min(width, int((region["x"] + region["width"]) * width))
        bottom = min(height, int((region["y"] + region["height"]) * height))
        image = image[top:bottom, left:right]
    lens = request["lens"]
    result = match_images(
        reference,
        image,
        anchor=lens["anchor"],
        roi=lens["roi"],
        exclusions=lens["exclusions"],
        confidence_threshold=request.get("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD),
    )
    for candidate in result["candidates"]:
        candidate["anchor"] = [candidate["anchor"][0] + left, candidate["anchor"][1] + top]
        candidate["polygon"] = [[x + left, y + top] for x, y in candidate["polygon"]]
        for pair in candidate["correspondences"]:
            pair["test"] = [pair["test"][0] + left, pair["test"][1] + top]
    result["test_region"] = region
    save(directory / "result.json", result)


if __name__ == "__main__":
    worker(Path(sys.argv[1]))
