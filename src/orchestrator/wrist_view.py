"""What the wrist camera sees, from the bench twin: arm X/Y on flat surfaces and the cup height.

The wrist camera (camera5) turns with J1. ``vision.wrist_camera`` gives the line of each
pixel for an arm pose. This module casts those lines against the fixed parts of the
``twin-collision`` world (``orchestrator.collision.WORLD``), with the stage parts at their
model joint values. It returns:

- ``grid``: lines of constant arm X and Y on the main flat, level surface in the middle of the
  picture (the height with most flat hits), in image coordinates, and 1 ruler for each axis:
  the ticks where those lines, on the plane of that surface, meet an image edge.
- ``cup``: the point straight below the cup on the first surface, its pixel and the height
  of the cup tip above it.
- ``up_deg``: the turn of the image that puts arm +X up.
- ``render`` (on request): a small shaded picture of the twin from the camera.

Image coordinates are in image widths from the top-left corner: x to the right from 0 to 1,
y down from 0 to the aspect (height / width). The twin is a model, so the lines and the
height are a guide, not a measurement: a part that the twin does not hold is not there.
"""

from __future__ import annotations

import base64
import json
import math
import threading
from pathlib import Path

import numpy as np

from . import collision

TIP_MM = 40.5  # flange face to the cup tip (SMC ZP3 pad on its adapter)
GRID = (64, 36)  # rays across and down for the grid and the cup
RENDER = (128, 72)  # rays across and down for the picture
LEVEL = 0.97  # |normal z| of a flat, level surface
SAME_SURFACE_MM = 2.0  # height spread of the 4 corners of 1 grid cell on 1 surface
RANGE_MM = 500.0  # the grid covers surfaces nearer than this to the lens
PLANE_MM = 3.0  # the grid covers flat surfaces within this height of the main surface
STEPS_MM = (5, 10, 20, 50, 100)
LINES = 10  # at most this many lines of 1 axis across the image width on that surface
EDGE_SAMPLES = 49
POSE_ROUND = (0.5, 0.5, 0.5, 1.0)  # x, y, z mm and r deg: a smaller change uses the cache
STAGE_ROUND_MM = 0.2


class Unavailable(Exception):
    """The view cannot be made: no twin world or no wrist camera calibration."""


def _hit(origin, directions, shapes, normals=False):
    """Distance to the first surface along each line, and the |z| of the surface normal."""
    count = len(directions)
    origins = np.broadcast_to(np.asarray(origin, float), (count, 3))
    best = np.full(count, np.inf)
    level = np.zeros(count)
    safe = np.where(np.abs(directions) < 1e-12, 1e-12, directions)
    inverse = 1.0 / safe
    for low, high, triangles, up in shapes:
        near = (low - origins) * inverse
        far = (high - origins) * inverse
        enter = np.minimum(near, far).max(1)
        leave = np.maximum(near, far).min(1)
        rows = np.nonzero((leave >= 0) & (enter <= leave) & (enter < best))[0]
        if not len(rows):
            continue
        a, edge1, edge2 = triangles
        d = directions[rows][:, None, :]
        p = np.cross(d, edge2[None])
        det = (edge1[None] * p).sum(-1)
        valid = np.abs(det) > 1e-9
        inv_det = np.where(valid, 1.0 / np.where(valid, det, 1.0), 0.0)
        s = origins[rows][:, None, :] - a[None]
        u = (s * p).sum(-1) * inv_det
        q = np.cross(s, edge1[None])
        v = (d * q).sum(-1) * inv_det
        t = (edge2[None] * q).sum(-1) * inv_det
        t = np.where(valid & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6), t, np.inf)
        first = t.argmin(1)
        distance = t[np.arange(len(rows)), first]
        better = distance < best[rows]
        if better.any():
            chosen = rows[better]
            best[chosen] = distance[better]
            if normals:
                level[chosen] = up[first[better]]
    return best, level


def _segments(x, y, values, valid, level):
    """Marching squares: the segments where values = level, over cells of 4 valid corners."""
    a, b = values[:-1, :-1] - level, values[:-1, 1:] - level
    c, d = values[1:, 1:] - level, values[1:, :-1] - level
    ok = valid[:-1, :-1] & valid[:-1, 1:] & valid[1:, 1:] & valid[1:, :-1]
    out = []
    corners = (
        (a, b, x[:-1, :-1], y[:-1, :-1], x[:-1, 1:], y[:-1, 1:]),
        (b, c, x[:-1, 1:], y[:-1, 1:], x[1:, 1:], y[1:, 1:]),
        (c, d, x[1:, 1:], y[1:, 1:], x[1:, :-1], y[1:, :-1]),
        (d, a, x[1:, :-1], y[1:, :-1], x[:-1, :-1], y[:-1, :-1]),
    )
    points = []
    for p, q, px, py, qx, qy in corners:
        cross = ok & ((p < 0) != (q < 0))
        f = np.where(cross, p / np.where(cross, p - q, 1.0), 0.0)
        points.append((cross, px + f * (qx - px), py + f * (qy - py)))
    found = sum(cross.astype(int) for cross, _, _ in points)
    for i, j in zip(*np.nonzero(found >= 2)):
        ends = [(float(px[i, j]), float(py[i, j])) for cross, px, py in points if cross[i, j]]
        out.append([*ends[0], *ends[1]])
        if len(ends) == 4:
            out.append([*ends[2], *ends[3]])
    return out


def _step(span):
    for step in STEPS_MM:
        if span / step <= LINES:
            return step
    return STEPS_MM[-1]


class WristView:
    def __init__(self, world=None, calibration=None):
        from vision import wrist_camera

        self._camera = wrist_camera
        try:
            self._model = wrist_camera.load(
                wrist_camera.CONFIG if calibration is None else calibration
            )
        except (OSError, ValueError, KeyError) as error:
            raise Unavailable(f"No wrist camera calibration: {error}") from error
        path = Path(collision.WORLD if world is None else world)
        try:
            document = json.loads(path.read_text())
            self._nodes = {node["name"]: node for node in document["nodes"]}
            self._env = [shape for shape in document["shapes"] if shape["body"] == "env"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise Unavailable(f"Cannot read the twin world {path}: {error}") from error
        self._size = self._camera.IMAGE_SIZE
        self._lock = threading.Lock()
        self._stage_key = None
        self._shapes = []
        self._cache = {}

    @property
    def aspect(self):
        return self._size[1] / self._size[0]

    def _frame(self, name, values, frames):
        if name in frames:
            return frames[name]
        node = self._nodes[name]
        parent = self._frame(node["parent"], values, frames) if node["parent"] else np.eye(4)
        value = values.get(node["joint"]) or 0.0
        if node["type"] == "revolute":
            move = collision._rotation(node["axis"], value)
        else:
            move = collision._translation(np.asarray(node["axis"], float) * value)
        frames[name] = parent @ np.array(node["rest"], float) @ move
        return frames[name]

    def _place(self, stage):
        """Env triangles in the arm frame for these stage joints. An unknown joint stays at 0."""
        values = {
            name: round(float(stage[name]) / STAGE_ROUND_MM) * STAGE_ROUND_MM
            for name in collision.STAGE_JOINTS
            if type(stage.get(name)) in (int, float) and math.isfinite(stage[name])
        }
        key = tuple(sorted(values.items()))
        if key == self._stage_key:
            return
        frames, shapes = {}, []
        for shape in self._env:
            verts = np.array(shape["verts"], float)
            if shape["node"]:
                matrix = self._frame(shape["node"], values, frames)
                verts = verts @ matrix[:3, :3].T + matrix[:3, 3]
            triangles = verts[np.array(shape["faces"], int)]
            edge1 = triangles[:, 1] - triangles[:, 0]
            edge2 = triangles[:, 2] - triangles[:, 0]
            normal = np.cross(edge1, edge2)
            length = np.linalg.norm(normal, axis=1)
            up = np.abs(normal[:, 2]) / np.where(length > 0, length, 1.0)
            shapes.append((verts.min(0), verts.max(0), (triangles[:, 0], edge1, edge2), up))
        self._shapes, self._stage_key = shapes, key
        self._cache.clear()

    def _rays(self, pose, across, down):
        width, height = self._size
        u = (np.arange(across) + 0.5) / across * width
        v = (np.arange(down) + 0.5) / down * height
        pixels = np.stack(np.meshgrid(u, v), -1).reshape(-1, 2)
        start, directions = self._camera.rays(self._model, pixels, pose)
        # rays() puts the line start at the flange height of the pose; the lens is
        # camera_above_tip_mm above the cup tip.
        origin = np.array(start, float)
        origin[2] += self._model["mount"]["camera_above_tip_mm"] - TIP_MM
        directions = directions / np.linalg.norm(directions, axis=1, keepdims=True)
        return origin, directions, pixels / width

    def view(self, pose, stage=None, render=False):
        pose = tuple(round(float(v) / s) * s for v, s in zip(pose, POSE_ROUND))
        with self._lock:
            self._place(stage or {})
            key = (pose, render)
            if key not in self._cache:
                if len(self._cache) > 32:
                    self._cache.clear()
                self._cache[key] = self._view(pose, render)
            return self._cache[key]

    def _view(self, pose, render):
        across, down = GRID
        origin, directions, image = self._rays(pose, across, down)
        distance, level = _hit(origin, directions, self._shapes, normals=True)
        hits = origin + np.where(np.isfinite(distance), distance, 0.0)[:, None] * directions
        flat = (np.isfinite(distance) & (distance < RANGE_MM) & (level >= LEVEL)).reshape(
            down, across
        )
        z = hits[:, 2].reshape(down, across)
        spread = np.zeros_like(flat)
        spread[:-1, :-1] = (
            np.maximum.reduce([z[:-1, :-1], z[:-1, 1:], z[1:, 1:], z[1:, :-1]])
            - np.minimum.reduce([z[:-1, :-1], z[:-1, 1:], z[1:, 1:], z[1:, :-1]])
        ) < SAME_SURFACE_MM
        ix, iy = image[:, 0].reshape(down, across), image[:, 1].reshape(down, across)
        grid = {"step_mm": None, "lines": [], "rulers": []}
        surface = self._main_surface(z, flat)
        if surface is not None:
            # Only the corners of cells on the flat surface at the height below the cup.
            valid = flat & (np.abs(z - surface) < PLANE_MM)
            valid[:-1, :-1] &= spread[:-1, :-1]
            lens = origin[2] - surface
            step = _step(max(lens * self._size[0] / self._model["camera_matrix"][0, 0], 1.0))
            grid["step_mm"] = step
            xs, ys = hits[:, 0].reshape(down, across), hits[:, 1].reshape(down, across)
            if valid.any():
                for axis, values in (("x", xs), ("y", ys)):
                    low, high = np.nanmin(values[valid]), np.nanmax(values[valid])
                    for mm in range(int(math.ceil(low / step)) * step, int(high) + 1, step):
                        segments = _segments(ix, iy, values, valid, mm)
                        if segments:
                            grid["lines"].append({"axis": axis, "mm": mm, "segments": segments})
            grid["rulers"] = self._rulers(pose, surface, step)
        result = {
            "aspect": self.aspect,
            "pose": list(pose),
            "grid": grid,
            "cup": self._cup(pose),
            "up_deg": self._up(pose),
        }
        if render:
            result["render"] = self._render(pose)
        return result

    @staticmethod
    def _main_surface(z, flat):
        """The height (2 mm bins) with most flat hits in the middle half of the picture."""
        down, across = z.shape
        middle = (slice(down // 4, 3 * down // 4), slice(across // 4, 3 * across // 4))
        heights = z[middle][flat[middle]]
        if not len(heights):
            heights = z[flat]
        if not len(heights):
            return None
        bins = np.round(heights / 2.0)
        values, counts = np.unique(bins, return_counts=True)
        mode = values[counts.argmax()]
        return float(np.median(heights[bins == mode]))

    def _surface_below(self, pose):
        """The z of the first surface straight below the cup tip, or None."""
        tip = np.array([pose[0], pose[1], pose[2] - TIP_MM])
        distance, _ = _hit(tip, np.array([[0.0, 0.0, -1.0]]), self._shapes)
        return float(tip[2] - distance[0]) if np.isfinite(distance[0]) else None

    def _cup(self, pose):
        """The surface below the cup tip, its pixel and the height of the tip above it."""
        surface = self._surface_below(pose)
        if surface is None:
            return None
        pixel = self._pixel(pose, pose[:2], surface)
        height = round(float(pose[2] - TIP_MM - surface), 1)
        return {"x": pixel[0], "y": pixel[1], "height_mm": height} if pixel else None

    def _rulers(self, pose, surface, step):
        """Ticks where the grid lines on the plane z = surface meet the image edges.

        Each axis gets the edge that its lines cross most often; the 2 axes get different
        edges, 1 of top/bottom and 1 of left/right when the counts allow it.
        """
        width, height = self._size
        t = np.linspace(0.0, 1.0, EDGE_SAMPLES)
        edges = {
            "top": np.column_stack([t * width, np.zeros_like(t)]),
            "bottom": np.column_stack([t * width, np.full_like(t, height)]),
            "left": np.column_stack([np.zeros_like(t), t * height]),
            "right": np.column_stack([np.full_like(t, width), t * height]),
        }
        ticks = {}
        for edge, pixels in edges.items():
            try:
                points = self._camera.surface_points(self._model, pixels, pose, surface + TIP_MM)
            except ValueError:
                continue
            image = pixels / width
            for index, axis in enumerate(("x", "y")):
                values = points[:, index]
                found = []
                for k in range(len(values) - 1):
                    a, b = values[k], values[k + 1]
                    first = int(math.ceil(min(a, b) / step)) * step
                    for mm in range(first, int(math.floor(max(a, b) / step)) * step + 1, step):
                        if not ((a - mm) * (b - mm) < 0 or a == mm):
                            continue
                        f = (mm - a) / (b - a) if b != a else 0.0
                        x, y = image[k] + f * (image[k + 1] - image[k])
                        found.append({"x": round(float(x), 5), "y": round(float(y), 5), "mm": mm})
                ticks[(axis, edge)] = found
        best, chosen = -1.0, None
        for ex in edges:
            for ey in edges:
                if ex == ey:
                    continue
                score = len(ticks.get(("x", ex), ())) + len(ticks.get(("y", ey), ()))
                if {ex, ey} & {"top", "bottom"} and {ex, ey} & {"left", "right"}:
                    score += 0.5
                if score > best:
                    best, chosen = score, (ex, ey)
        if not chosen:
            return []
        return [
            {"axis": axis, "edge": edge, "ticks": ticks.get((axis, edge), [])}
            for axis, edge in zip(("x", "y"), chosen)
            if ticks.get((axis, edge))
        ]

    def _pixel(self, pose, point, surface_z):
        try:
            u, v = self._camera.surface_pixels(self._model, [point], pose, surface_z + TIP_MM)[0]
        except ValueError:
            return None
        width, height = self._size
        if not (0 <= u <= width and 0 <= v <= height):
            return None
        return [round(float(u) / width, 5), round(float(v) / width, 5)]

    def _up(self, pose):
        """Degrees to turn the image (clockwise on screen) so that arm +X points up."""
        surface = pose[2] - TIP_MM - 150.0
        try:
            a, b = self._camera.surface_pixels(
                self._model, [pose[:2], (pose[0] + 10.0, pose[1])], pose, surface + TIP_MM
            )
        except ValueError:
            return None
        angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        return round((-90.0 - angle + 180.0) % 360.0 - 180.0, 1)

    def _render(self, pose):
        """A grey picture of the twin: light from the camera, darker with distance."""
        import cv2

        across, down = RENDER
        origin, directions, _ = self._rays(pose, across, down)
        distance, level = _hit(origin, directions, self._shapes, normals=True)
        seen = np.isfinite(distance)
        shade = np.zeros(len(distance))
        if seen.any():
            near, far = np.percentile(distance[seen], [2, 98])
            depth = np.clip((distance - near) / max(far - near, 1.0), 0, 1)
            shade = np.where(seen, (0.35 + 0.45 * level) * (1.0 - 0.45 * depth), 0.0)
        picture = np.clip(shade * 255, 0, 255).astype(np.uint8).reshape(down, across)
        colour = cv2.applyColorMap(picture, cv2.COLORMAP_BONE)
        colour[~seen.reshape(down, across)] = (24, 19, 16)
        ok, data = cv2.imencode(".png", colour)
        return "data:image/png;base64," + base64.b64encode(data.tobytes()).decode() if ok else None
