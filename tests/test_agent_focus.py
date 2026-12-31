"""Focus from known lens heights, with a simulated microscope that has real focus curves."""

import http.server
import json
import threading

import cv2
import numpy as np
import pytest
from test_agent_search import console as console
from test_agent_search import fifty as fifty
from test_agent_search import refinement as refinement
from test_agent_search import scan as scan

from microscope.autofocus import focus_score
from orchestrator import agent_focus
from orchestrator.agent import Http
from orchestrator.agent_focus import Heights, peak

# Focus height of each lens in pulses, half-width of its peak, and peak score: from the real runs.
CURVES = {0: (0, 600, 15.0), 2: (-3980, 140, 16.0), 3: (-4385, 120, 4.3)}
RANGES = {0: 5000, 2: 5000, 3: 3000}


class Bench:
    """Add the focus motor, the native autofocus and the camera to the simulated Console."""

    def __init__(self, console, monkeypatch):
        self.console, self.adapter = console, console.adapter
        self.z, self.curves, self.shift = 0.0, dict(CURVES), 0.0
        self.picture_number, self.camera, self.travel, self.origin = 0, True, [], 0.0
        read, command = self.adapter.microscope, self.adapter.command
        self.result = None

        def microscope():
            return {
                **read(),
                "last_result": self.result,
                "autofocus_settings": {
                    "five_x_half_range_pulses": RANGES[0],
                    "twenty_x_half_range_pulses": RANGES[2],
                    "fifty_x_half_range_pulses": RANGES[3],
                },
            }

        def run(page, action, params, check):
            value = command(page, action, params, check)
            self.result = None
            if action == "select_objective":
                self.origin = self.z
            elif action == "focus_move":
                self.z += params["steps"]
                self.travel.append((self.adapter.lens, self.z - self.origin))
            elif action == "autofocus":
                self.travel.append(("native", self.z - self.origin))
                before, target = self.z, self.curves[self.adapter.lens][0] + self.shift
                if abs(target - before) >= RANGES[self.adapter.lens]:
                    self.adapter.last.update(result="failed", message="No focus peak.")
                else:
                    self.z = target
                    self.result = {
                        "focus_position_pulses": round(target - before),
                        "measurement": {"score": self.score()},
                    }
            return value

        def picture(url):
            if not self.camera:
                return None, None
            self.picture_number += 1
            return self.picture_number, repr(self.score()).encode()

        monkeypatch.setattr(self.adapter, "microscope", microscope)
        monkeypatch.setattr(self.adapter, "command", run)
        monkeypatch.setattr(agent_focus, "sharpness", lambda data: float(data))
        console.picture = picture

    def score(self):
        height, width, top = self.curves[self.adapter.lens]
        return 1.6 + (top - 1.6) / (1 + ((self.z - height - self.shift) / width) ** 2)

    def off(self):
        return abs(self.z - self.curves[self.adapter.lens][0] - self.shift)

    def focus(self, last="50x"):
        self.adapter.commands.clear()
        self.travel.clear()
        code, result = self.console.labctl("focus", "--to", last)
        return code, result, [step["focused_by"] for step in result["steps"]]

    def sent(self, action):
        return [params for name, params in self.adapter.commands if name == action]


@pytest.fixture
def bench(console, monkeypatch):
    return Bench(console, monkeypatch)


def test_the_first_run_measures_the_heights_and_the_next_run_uses_them(bench):
    # The 5x lens is selected already, so its height needs no measurement.
    code, result, methods = bench.focus()
    assert code == 0 and methods == ["known_height", "autofocus", "autofocus"], result
    assert Heights().read() == {"20x": -3980, "50x": -405}

    # The next run starts at the 50x height.
    code, result, methods = bench.focus()
    assert code == 0 and methods == ["known_height"] * 3, result
    assert bench.sent("autofocus") == [] and bench.off() < 10
    assert [step["lens"] for step in result["steps"]] == ["5x", "20x", "50x"]
    assert result["steps"][0]["expected_pulses"] == 4385
    assert bench.adapter.moves == [] and bench.console.held == []
    limits = {0: 5000, 2: 5000, 3: 3000}
    assert all(abs(position) <= limits[lens] for lens, position in bench.travel)
    assert max(len(step["samples"]) for step in result["steps"]) <= 10


def test_the_final_approach_is_always_downward(bench):
    bench.focus()
    bench.focus("20x")
    for lens in (0, 2):
        positions = [position for name, position in bench.travel if name == lens]
        assert positions[-1] < positions[-2]
        assert positions[-2] - positions[-1] == agent_focus.BACKLASH


def test_another_sample_height_starts_the_native_autofocus_only_at_5x(bench):
    bench.focus()
    bench.shift = -1500.0
    code, result, methods = bench.focus()
    assert code == 0 and methods == ["autofocus", "known_height", "known_height"], result
    assert result["steps"][0]["known_height"] == "no clear peak"
    # The native autofocus starts from the height at the lens change, as before.
    assert ("native", 0) in bench.travel
    assert bench.off() < 10


def test_a_changed_lens_height_is_measured_again(bench):
    bench.focus()
    bench.curves[2] = (-3000, 140, 16.0)
    code, result, methods = bench.focus("20x")
    assert code == 0 and methods == ["known_height", "autofocus"], result
    assert Heights().read()["20x"] == pytest.approx(-3000, abs=60)
    code, result, methods = bench.focus("20x")
    assert code == 0 and methods == ["known_height"] * 2


def test_a_known_height_outside_the_native_range_is_not_used(bench):
    Heights().save("5x", "20x", -5200)
    code, _, methods = bench.focus("20x")
    assert code == 0 and methods == ["known_height", "autofocus"]
    assert all(abs(position) <= 5000 for _, position in bench.travel)


def test_without_fresh_pictures_the_native_autofocus_runs(bench):
    bench.focus()
    bench.camera = False
    code, result, methods = bench.focus()
    assert code == 0 and methods == ["autofocus"] * 3, result


def test_a_damaged_picture_has_no_score(bench, monkeypatch):
    bench.focus()
    monkeypatch.setattr(agent_focus, "sharpness", lambda data: None)
    code, result, methods = bench.focus()
    assert code == 0 and methods == ["autofocus"] * 3, result


def test_a_height_that_cannot_be_saved_does_not_end_the_search(bench, monkeypatch, tmp_path):
    (tmp_path / "file").write_text("")
    monkeypatch.setenv(agent_focus.STATE_DIR, str(tmp_path / "file"))
    code, result, methods = bench.focus()
    assert code == 0 and methods == ["known_height", "autofocus", "autofocus"], result
    assert result["steps"][1]["height_not_saved"] and bench.console.held == []


def test_a_failed_focus_move_ends_the_command(bench):
    bench.focus()
    bench.console.fail_action = "focus_move"
    code, result, _ = bench.focus()
    assert code == 1 and result["error"]["code"] == "failed"
    assert len(bench.sent("focus_move")) == 1 and bench.sent("autofocus") == []
    assert bench.console.held == []


def test_a_failed_native_autofocus_keeps_the_saved_heights(bench):
    bench.focus()
    saved = Heights().read()
    bench.shift = 9000.0
    code, result, _ = bench.focus()
    assert code == 1 and result["error"]["message"] == "No focus peak."
    assert Heights().read() == saved


def test_focus_does_not_run_beside_the_sample(bench):
    bench.adapter.position["x"] = 9.0
    code, result, _ = bench.focus()
    assert code == 1 and result["hint"] == "labctl transfer microscope"
    assert bench.adapter.commands == []


@pytest.mark.parametrize(
    "scores,position",
    [
        ([2, 4, 10, 4, 2], 0),
        ([2, 4, 10, 8, 2], -12),
        ([2, 3, 4, 5, 6], None),  # Still rising at the end.
        ([6, 5, 4, 3, 2], None),
        ([5, 5, 5, 5, 5], None),
        ([9, 9.2, 10, 9.3, 2], None),  # Only 1 side falls.
        ([1.60, 1.62, 1.66, 1.61, 1.60], None),  # Noise.
    ],
)
def test_peak_needs_lower_scores_on_both_sides(scores, position):
    assert peak([(100 - 50 * i, score) for i, score in enumerate(scores)]) == position


def test_heights(tmp_path):
    heights = Heights(tmp_path / "a" / "heights.json")
    assert heights.difference("5x", "20x") is None and heights.difference("5x", "5x") == 0
    assert heights.difference(None, "5x") is None
    heights.save("5x", "20x", -3980)
    heights.save("50x", "5x", 1)  # Only the change to the next higher lens is a measurement.
    heights.save(None, "20x", 1)
    assert heights.difference("50x", "5x") is None
    heights.save("20x", "50x", -405)
    assert heights.difference("50x", "5x") == 4385 and heights.difference("5x", "50x") == -4385
    assert [item.name for item in heights.path.parent.iterdir()] == ["heights.json"]
    for damaged in ("{", "[]", '{"20x": "x", "50x": true}'):
        heights.path.write_text(damaged)
        assert heights.read() == {}


def test_the_score_is_the_native_score_of_the_picture():
    image = np.random.default_rng(1).integers(0, 255, (480, 640, 3), np.uint8)
    image = cv2.GaussianBlur(image, (5, 5), 0)
    data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()
    assert agent_focus.sharpness(data) == pytest.approx(focus_score(image), rel=0.05)
    assert agent_focus.sharpness(b"no picture") is None


def test_picture_returns_the_frame_number_and_the_image():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if "after_id=7" in self.path else 204)
            self.send_header("X-Frame-Id", "8")
            self.end_headers()
            if "after_id=7" in self.path:
                self.wfile.write(b"jpeg")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_port}/"
        client = Http(base, "agent-t")
        assert client.picture(base + "frame.jpg?after_id=7") == (8, b"jpeg")
        assert client.picture(base + "frame.jpg") == (None, None)
    finally:
        server.shutdown()
        server.server_close()
    assert client.picture(base + "frame.jpg") == (None, None)


def test_the_heights_file_is_plain_json(bench):
    bench.focus()
    assert json.loads(Heights().path.read_text()) == {"20x": -3980, "50x": -405}
