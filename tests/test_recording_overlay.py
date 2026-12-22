import csv
import importlib.util
from pathlib import Path

import cv2
import numpy as np
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "recording_overlay.py"
spec = importlib.util.spec_from_file_location("recording_overlay", SCRIPT)
overlay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(overlay)

SIZE = (640, 480)


def _run(tmp_path, segments=2, frames=4, gap_s=60):
    run = tmp_path / "run"
    run.mkdir()
    with (run / "video.timestamps.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "frame_index",
                "segment_index",
                "segment_frame",
                "unix_time",
                "temperature_sample_time",
                "temperature_c",
                "target_c",
            )
        )
        index = 0
        for segment in range(segments):
            video = cv2.VideoWriter(
                str(run / f"video_{segment + 1:04d}.mp4"),
                cv2.VideoWriter_fourcc(*"mp4v"),
                1.0,
                SIZE,
            )
            for frame in range(frames):
                video.write(np.full((SIZE[1], SIZE[0], 3), 200, np.uint8))
                writer.writerow(
                    (index, segment, frame, 1000 + index * gap_s, "", 100 + 10 * index, 300)
                )
                index += 1
            video.release()
    return run


def test_chart_points_keep_only_the_window_and_grow_the_top():
    rows = [dict(t=0, pv=20, sv=0), dict(t=1200, pv=100, sv=300), dict(t=3000, pv=950, sv=900)]
    top, lines = overlay.chart_points(rows, 3000, 1800, (0, 0, 100, 100))
    assert top == 1200
    assert lines["pv"] == [(0, 92), (100, 21)]
    assert lines["sv"] == [(0, 75), (100, 25)]


def test_segments_map_to_their_csv_rows(tmp_path):
    run = _run(tmp_path)
    assert [segment for segment, _ in overlay.segment_files(run)] == [0, 1]
    rows = overlay.read_rows(run)
    assert [(row["segment"], row["frame"], row["pv"]) for row in rows][:5] == [
        (0, 0, 100.0),
        (0, 1, 110.0),
        (0, 2, 120.0),
        (0, 3, 130.0),
        (1, 0, 140.0),
    ]


def test_render_draws_the_corner_and_keeps_every_frame(tmp_path):
    run = _run(tmp_path)
    out = tmp_path / "out.mp4"
    assert overlay.render(run, out, minutes=30, speed=4, use_ffmpeg=False) == 8
    capture = cv2.VideoCapture(str(out))
    assert capture.get(cv2.CAP_PROP_FPS) == pytest.approx(4.0)
    ok, frame = capture.read()
    capture.release()
    assert ok
    corner = frame[SIZE[1] - 100 : SIZE[1] - 20, 20:300]
    # The translucent backing darkens the corner; the rest of the frame stays as recorded.
    assert corner.mean() < 150
    assert frame[20:100, 400:600].mean() == pytest.approx(200, abs=8)
    with pytest.raises(FileExistsError):
        overlay.render(run, out, use_ffmpeg=False)
