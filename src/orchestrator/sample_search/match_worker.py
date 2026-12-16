"""Bounded image-only subprocess. It has no device adapter or command interface."""

import json
import platform
import sys
from pathlib import Path

import cv2

from .match_confidence import DEFAULT_CONFIDENCE_THRESHOLD
from .matching import match_images


def main(directory):
    directory = Path(directory)
    request = json.loads((directory / "request.json").read_text(encoding="utf-8"))
    cv2.setNumThreads(1)
    lens = request["reference"]["lens"]
    result = match_images(
        cv2.imread(str(directory / "reference.png")),
        cv2.imread(str(directory / "test.png")),
        anchor=lens["anchor"],
        roi=lens["roi"],
        exclusions=lens["exclusions"],
        confidence_threshold=request.get("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD),
    )
    result["environment"] = {"opencv": cv2.__version__, "python": platform.python_version()}
    temporary = directory / "result.tmp"
    temporary.write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    temporary.replace(directory / "result.json")


if __name__ == "__main__":
    main(sys.argv[1])
