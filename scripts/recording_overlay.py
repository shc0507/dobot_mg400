"""Draw the furnace temperature curve on a recorded microscope video.

A microscope recording run folder holds ``video.mp4`` or ``video_0001.mp4``,
``video_0002.mp4`` ... and ``video.timestamps.csv``. The CSV has 1 row per
frame with ``unix_time``, ``temperature_c`` (PV) and ``target_c`` (SV). This
script reads the segments in order and draws, in the lower-left corner of each
frame, the PV and SV of the last ``--minutes`` minutes up to that frame. It
writes 1 new MP4 and does not change the run folder's own files.

    uv run python scripts/recording_overlay.py RUN_DIR --out demo.mp4 --minutes 30 --speed 10

The script reads files only. It sends no device command.
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

TIMESTAMPS = "video.timestamps.csv"
WHITE = (247, 246, 244)
GRAY = (214, 209, 201)
BACK = (17, 14, 10)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def read_rows(run_dir: Path) -> list[dict]:
    """Return the CSV rows in frame order with numbers for time, PV and SV."""
    rows = []
    with (run_dir / TIMESTAMPS).open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            stamp = _number(row.get("unix_time"))
            segment = _number(row.get("segment_index"))
            frame = _number(row.get("segment_frame"))
            if stamp is None or segment is None or frame is None:
                continue
            rows.append(
                dict(
                    segment=int(segment),
                    frame=int(frame),
                    t=stamp,
                    pv=_number(row.get("temperature_c")),
                    sv=_number(row.get("target_c")),
                )
            )
    rows.sort(key=lambda row: (row["segment"], row["frame"]))
    return rows


def segment_files(run_dir: Path) -> list[tuple[int, Path]]:
    """Return (segment_index, path): ``video_0001.mp4`` is segment 0, ``video.mp4`` alone is 0."""
    numbered = []
    for path in run_dir.glob("video_*.mp4"):
        match = re.fullmatch(r"video_(\d+)\.mp4", path.name)
        if match:
            numbered.append((int(match.group(1)) - 1, path))
    if numbered:
        return sorted(numbered)
    single = run_dir / "video.mp4"
    if single.exists():
        return [(0, single)]
    raise FileNotFoundError(f"No video segments in {run_dir}")


def chart_points(rows, now, span_s, box):
    """Scale the rows of the last span_s seconds into the box. The top is 600 °C or more."""
    left, top_y, right, bottom = box
    recent = [row for row in rows if 0 <= now - row["t"] <= span_s]
    values = [row[key] for row in recent for key in ("pv", "sv") if row[key] is not None]
    top = max(600, math.ceil(max([0.0, *values]) / 300) * 300)

    def point(row, key):
        x = left + (right - left) * (1 - (now - row["t"]) / span_s)
        y = bottom - (bottom - top_y) * max(0.0, row[key]) / top
        return (round(x), round(y))

    lines = {
        key: [point(row, key) for row in recent if row[key] is not None] for key in ("pv", "sv")
    }
    return top, lines


def _text(image, text, origin, scale, color, thickness):
    cv2.putText(image, text, origin, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thickness, cv2.LINE_AA)
    (width, _), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)
    return origin[0] + width


def _degrees(image, label, value, origin, scale, color, thickness, *, right=False, digits=1):
    """Write '<label>841.0 °C'; Hershey fonts have no degree sign, so draw a small ring.

    With right=True, origin is the right end of the text."""
    font = cv2.FONT_HERSHEY_SIMPLEX
    head = label + ("-" if value is None else f"{value:.{digits}f} ")
    radius = max(2, round(4 * scale))
    width = cv2.getTextSize(head, font, scale, thickness)[0][0]
    if value is not None:
        width += 3 * radius + cv2.getTextSize("C", font, scale, thickness)[0][0]
    x = origin[0] - width if right else origin[0]
    end = _text(image, head, (x, origin[1]), scale, color, thickness)
    if value is None:
        return end
    cv2.circle(
        image,
        (end + radius, origin[1] - round(22 * scale)),
        radius,
        color,
        max(1, thickness - 1),
        cv2.LINE_AA,
    )
    return _text(image, "C", (end + 3 * radius, origin[1]), scale, color, thickness)


def _dashed(image, points, color, thickness, dash):
    for start, end in zip(points, points[1:]):
        length = math.dist(start, end)
        steps = max(1, int(length // dash))
        for index in range(0, steps, 2):
            a, b = index / steps, min(1.0, (index + 1) / steps)
            p = (
                round(start[0] + (end[0] - start[0]) * a),
                round(start[1] + (end[1] - start[1]) * a),
            )
            q = (
                round(start[0] + (end[0] - start[0]) * b),
                round(start[1] + (end[1] - start[1]) * b),
            )
            cv2.line(image, p, q, color, thickness, cv2.LINE_AA)


def draw_overlay(frame, rows, now, current, span_s):
    """Draw the overlay in place on a BGR frame. current is the frame's own row."""
    height, width = frame.shape[:2]
    unit = max(1.0, width / 1280)
    box_w, box_h = round(300 * unit), round(132 * unit)
    margin = round(12 * unit)
    x0, y0 = margin, height - margin - box_h
    region = frame[y0 : y0 + box_h, x0 : x0 + box_w]
    back = np.empty_like(region)
    back[:] = BACK
    cv2.addWeighted(back, 0.55, region, 0.45, 0, dst=region)
    inner = (
        x0 + round(12 * unit),
        y0 + round(50 * unit),
        x0 + box_w - round(12 * unit),
        y0 + round(112 * unit),
    )
    for y in (inner[1], inner[3]):
        cv2.line(
            frame, (inner[0], y), (inner[2], y), (90, 90, 90), max(1, round(unit)), cv2.LINE_AA
        )
    top, lines = chart_points(rows, now, span_s, inner)
    big, small = 0.75 * unit, 0.42 * unit
    line_y = y0 + round(32 * unit)
    _degrees(
        frame, "PV ", current.get("pv"), (inner[0], line_y), big, WHITE, max(2, round(2 * unit))
    )
    _degrees(
        frame,
        "SV ",
        current.get("sv"),
        (inner[2], line_y),
        0.5 * unit,
        GRAY,
        max(1, round(1.5 * unit)),
        right=True,
    )
    _degrees(
        frame, "", top, (inner[2], inner[1] - round(4 * unit)), small, GRAY, 1, right=True, digits=0
    )
    _text(frame, f"-{span_s / 60:g} min", (inner[0], y0 + box_h - round(6 * unit)), small, GRAY, 1)
    if len(lines["sv"]) > 1:
        _dashed(frame, lines["sv"], GRAY, max(1, round(2 * unit)), round(6 * unit))
    if len(lines["pv"]) > 1:
        cv2.polylines(
            frame,
            [np.array(lines["pv"], np.int32)],
            False,
            WHITE,
            max(2, round(2.5 * unit)),
            cv2.LINE_AA,
        )
    return frame


class _Writer:
    """Write BGR frames to MP4: H.264 through ffmpeg when it exists, else OpenCV mp4v."""

    def __init__(self, path: Path, fps: float, size: tuple[int, int], use_ffmpeg: bool):
        self.process = self.writer = None
        if use_ffmpeg and shutil.which("ffmpeg"):
            command = [
                "ffmpeg",
                "-loglevel",
                "error",
                "-n",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-s",
                f"{size[0]}x{size[1]}",
                "-r",
                f"{fps:g}",
                "-i",
                "-",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-vf",
                "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-movflags",
                "+faststart",
                str(path),
            ]
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE)
        else:
            self.writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
            if not self.writer.isOpened():
                raise RuntimeError(f"OpenCV cannot write {path}")

    def write(self, frame):
        if self.process:
            self.process.stdin.write(frame.tobytes())
        else:
            self.writer.write(frame)

    def close(self):
        if self.process:
            self.process.stdin.close()
            if self.process.wait() != 0:
                raise RuntimeError("ffmpeg failed to write the video")
        else:
            self.writer.release()


def render(run_dir: Path, out: Path, *, minutes=30.0, speed=1.0, use_ffmpeg=True) -> int:
    """Write the overlaid video and return the number of frames written."""
    if minutes <= 0 or speed <= 0:
        raise ValueError("minutes and speed must be positive")
    if out.exists():
        raise FileExistsError(f"{out} exists")
    rows = read_rows(run_dir)
    by_key = {(row["segment"], row["frame"]): row for row in rows}
    span_s = minutes * 60
    writer, written = None, 0
    try:
        for segment, path in segment_files(run_dir):
            capture = cv2.VideoCapture(str(path))
            fps = capture.get(cv2.CAP_PROP_FPS) or 1.0
            index = 0
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                row = by_key.get((segment, index), {})
                index += 1
                if row:
                    draw_overlay(frame, rows, row["t"], row, span_s)
                if writer is None:
                    size = (frame.shape[1], frame.shape[0])
                    writer = _Writer(out, fps * speed, size, use_ffmpeg)
                writer.write(frame)
                written += 1
            capture.release()
    finally:
        if writer is not None:
            writer.close()
    if not written:
        raise RuntimeError("No frame was readable")
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_dir", type=Path, help="Recording run folder")
    parser.add_argument(
        "--out", type=Path, required=True, help="New MP4 file; an existing file is refused"
    )
    parser.add_argument(
        "--minutes", type=float, default=30.0, help="Curve window in minutes (default 30)"
    )
    parser.add_argument(
        "--speed", type=float, default=1.0, help="Playback speed factor (default 1)"
    )
    parser.add_argument(
        "--opencv", action="store_true", help="Write with OpenCV mp4v instead of ffmpeg H.264"
    )
    args = parser.parse_args(argv)
    frames = render(
        args.run_dir, args.out, minutes=args.minutes, speed=args.speed, use_ffmpeg=not args.opencv
    )
    print(f"Wrote {frames} frames to {args.out}")


if __name__ == "__main__":
    sys.exit(main())
