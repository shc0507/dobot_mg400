"""Wrist camera overlay from the bench twin: grid, cup height, turn and the Motion route."""

import json

import numpy as np
import pytest
from test_console_motion import fake  # noqa: F401  (fixture)

from orchestrator import collision, wrist_view
from orchestrator.web.workspaces import motion
from orchestrator.wrist_view import TIP_MM, Unavailable, WristView, _segments


def box(low, high):
    corners = [
        [high[0] if i else low[0], high[1] if j else low[1], high[2] if k else low[2]]
        for i in (0, 1)
        for j in (0, 1)
        for k in (0, 1)
    ]
    return {"body": "env", "node": None, "verts": corners, "faces": collision.BOX_FACES}


@pytest.fixture
def floor(tmp_path):
    """A flat floor at z -100 and a 40 mm block on it at x 380."""
    world = {
        "nodes": [],
        "shapes": [
            box((-1000, -1000, -110), (1000, 1000, -100)),
            box((370, -10, -100), (390, 10, -60)),
            {**box((0, 0, 0), (1, 1, 1)), "body": "arm"},
        ],
    }
    path = tmp_path / "world.json"
    path.write_text(json.dumps(world))
    return path


def test_the_cup_height_is_the_drop_from_the_tip_to_the_first_surface(floor):
    view = WristView(floor).view((300.0, 0.0, 50.0, 0.0))
    assert view["cup"]["height_mm"] == pytest.approx(50.0 - TIP_MM + 100.0, abs=0.05)
    x, y = view["cup"]["x"], view["cup"]["y"]
    assert 0 < x < 1 and 0 < y < view["aspect"]
    over_block = WristView(floor).view((380.0, 0.0, 50.0, 0.0))
    assert over_block["cup"]["height_mm"] == pytest.approx(50.0 - TIP_MM + 60.0, abs=0.05)


def test_grid_lines_follow_arm_x_and_y_on_the_floor(floor):
    view = WristView(floor).view((300.0, 0.0, 50.0, 0.0))
    step = view["grid"]["step_mm"]
    assert step in wrist_view.STEPS_MM
    lines = view["grid"]["lines"]
    assert {line["axis"] for line in lines} == {"x", "y"}
    assert all(line["mm"] % step == 0 for line in lines)
    for line in lines:
        for segment in line["segments"]:
            assert all(-1e-6 <= value <= 1 + 1e-6 for value in segment[0::2])
            assert all(-1e-6 <= value <= view["aspect"] + 1e-6 for value in segment[1::2])
    # The camera looks down at J1 = 0: lines of 1 X value cross the picture, so the X values
    # change across the picture and every X line has its own place.
    xs = [line for line in lines if line["axis"] == "x"]
    assert len(xs) >= 3
    # The block top at z -60 is a flat surface too, but the grid keeps to the floor.
    rulers = {ruler["axis"]: ruler for ruler in view["grid"]["rulers"]}
    assert set(rulers) == {"x", "y"} and rulers["x"]["edge"] != rulers["y"]["edge"]
    for ruler in rulers.values():
        assert all(tick["mm"] % step == 0 for tick in ruler["ticks"])
        side = {
            "top": ("y", 0.0),
            "bottom": ("y", view["aspect"]),
            "left": ("x", 0.0),
            "right": ("x", 1.0),
        }
        key, value = side[ruler["edge"]]
        assert all(abs(tick[key] - value) < 1e-6 for tick in ruler["ticks"])
    # A tick lies on its grid line: the lines of 1 axis end near their ruler ticks.
    assert {tick["mm"] for tick in rulers["x"]["ticks"]} & {line["mm"] for line in xs}


def test_up_turn_follows_j1_and_the_cache_rounds_the_pose(floor):
    view = WristView(floor)
    first = view.view((300.0, 0.0, 50.0, 0.0))["up_deg"]
    # J1 + 90 deg turns the camera with the arm: arm X now runs 90 deg the other way.
    turned = view.view((0.0, 300.0, 50.0, 0.0))["up_deg"]
    assert ((turned - first + 180) % 360 - 180) == pytest.approx(-90.0, abs=1.0)
    assert view.view((300.1, 0.1, 50.1, 0.2)) is view.view((300.0, 0.0, 50.0, 0.0))


def test_render_is_a_png_data_url(floor):
    view = WristView(floor).view((300.0, 0.0, 50.0, 0.0), render=True)
    assert view["render"].startswith("data:image/png;base64,")


def test_marching_squares_finds_a_straight_line():
    x, y = np.meshgrid(np.arange(4.0), np.arange(3.0))
    values = x * 10.0
    segments = _segments(x, y, values, np.ones_like(values, bool), 15.0)
    assert len(segments) == 2
    assert all(segment[0] == segment[2] == 1.5 for segment in segments)
    holes = np.ones_like(values, bool)
    holes[:, 2] = False
    assert _segments(x, y, values, holes, 15.0) == []


def test_missing_world_or_calibration_is_unavailable(tmp_path, floor):
    with pytest.raises(Unavailable):
        WristView(tmp_path / "none.json")
    with pytest.raises(Unavailable):
        WristView(floor, calibration=tmp_path / "none.json")


def test_wrist_route_needs_a_pose_and_a_twin(fake, floor, monkeypatch):  # noqa: F811
    def get():
        return fake.client.get("/lab/api/console/ws/motion/wrist").get_json()

    monkeypatch.setattr(motion, "_wrist", {"view": None, "reason": None, "at": None})
    monkeypatch.setattr(collision, "WORLD", floor.parent / "none.json")
    body = get()
    assert body["available"] is False and body["reason"] == "no twin"
    monkeypatch.setattr(motion, "_wrist", {"view": None, "reason": None, "at": None})
    monkeypatch.setattr(collision, "WORLD", floor)
    body = get()
    assert body["available"] is True
    assert body["pose"] == [232.5, -33.0, 99.0, 45.0]  # rounded to 0.5 mm and 1 deg
    assert body["cup"]["height_mm"] == pytest.approx(99.0 - TIP_MM + 100.0, abs=0.6)
    assert "render" not in body
    assert "render" in fake.client.get("/lab/api/console/ws/motion/wrist?render=1").get_json()
