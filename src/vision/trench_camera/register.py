"""Trench registration from ambient wrist-camera frames at 1 pose (the registration pose).

The frames are orthorectified on the wall-top plane (arm X/Y grid) with the wrist camera model;
their median gives 1 log-brightness image. Edges in it: the crucible -Y outer edge (a line), the
wide-part rims, the far end and the step. The centre Y follows the outer -Y edge + rule; the rim
centre is a cross-check. The bands are for the registration pose (330, -95, 110, -90).
"""

import math

import cv2
import numpy as np

from vision import wrist_camera


class Grid:
    """Ortho grid on the wall-top plane: columns run toward -X, rows toward +Y."""

    def __init__(self, window, step):
        self.x0, self.x1, self.y0, self.y1 = (float(v) for v in window)
        self.step = float(step)

    def col(self, x):
        return (self.x0 - x) / self.step

    def row(self, y):
        return (y - self.y0) / self.step

    def remap(self, model, pose, z):
        xs = np.arange(self.x0, self.x1, -self.step)
        ys = np.arange(self.y0, self.y1, self.step)
        X, Y = np.meshgrid(xs, ys)
        points = np.column_stack([X.ravel(), Y.ravel()])
        px = wrist_camera.surface_pixels(model, points, pose, z).astype(np.float32)
        return px[:, 0].reshape(X.shape), px[:, 1].reshape(X.shape)


def _sub_peak(g, k):
    if 0 < k < len(g) - 1:
        a, b, c = g[k - 1], g[k], g[k + 1]
        den = a - 2 * b + c
        return k + (float(np.clip(0.5 * (a - c) / den, -1.0, 1.0)) if den < 0 else 0.0)
    return float(k)


def _profile_peak(prof, lo, hi, sign):
    blurred = cv2.GaussianBlur(prof.reshape(-1, 1).astype(np.float64), (1, 0), 1.2).ravel()
    g = np.gradient(blurred)
    g = np.abs(g) if sign == 0 else g * sign
    a, b = int(lo), int(math.ceil(hi))
    k = a + int(np.argmax(g[a:b]))
    return _sub_peak(g, k), float(g[k])


def y_edge(L, grid, spec):
    """Y of a long edge: profile across Y, averaged over the X spans."""
    lo, hi = spec["y"]
    cols = np.concatenate(
        [np.arange(int(grid.col(x1)), int(grid.col(x0))) for x0, x1 in spec["x_spans"]]
    )
    prof = L[:, cols].mean(1)
    k, s = _profile_peak(prof, grid.row(lo), grid.row(hi), int(spec["sign"]))
    return grid.y0 + k * grid.step, s


def x_edge(L, grid, spec):
    """X of a cross edge: profile along X (toward -X), averaged over the Y band."""
    hi, lo = spec["x"]
    y0, y1 = spec["y_band"]
    prof = L[int(grid.row(y0)) : int(grid.row(y1)), :].mean(0)
    k, s = _profile_peak(prof, grid.col(hi), grid.col(lo), int(spec["sign"]))
    return grid.x0 - k * grid.step, s


def line_fit(L, grid, spec, at_x=381.5):
    """Column-wise peaks of 1 long edge over its X spans, robust line: slope (deg) and Y at at_x."""
    lo, hi = spec["y"]
    sign = int(spec["sign"])
    g = np.gradient(cv2.GaussianBlur(L.astype(np.float64), (0, 0), 1.2), axis=0)
    g = np.abs(g) if sign == 0 else g * sign
    pts = []
    a, b = int(grid.row(lo)), int(math.ceil(grid.row(hi)))
    for x0, x1 in spec["x_spans"]:
        for c in range(int(grid.col(x1)), int(grid.col(x0)), 3):
            column = g[:, max(0, c - 6) : c + 7].mean(1).reshape(-1, 1)
            prof = cv2.GaussianBlur(column, (1, 0), 0.8).ravel()
            k = a + int(np.argmax(prof[a:b]))
            if 0 < k - a < b - a - 1:
                pts.append((grid.x0 - c * grid.step, grid.y0 + _sub_peak(prof, k) * grid.step))
    if len(pts) < 10:
        return None
    p = np.array(pts)
    for _ in range(4):
        sl, b0 = np.polyfit(p[:, 0], p[:, 1], 1)
        r = p[:, 1] - (sl * p[:, 0] + b0)
        p = p[np.abs(r) < max(0.04, 2.5 * np.std(r))]
    sl, b0 = np.polyfit(p[:, 0], p[:, 1], 1)
    return {
        "deg": round(math.degrees(math.atan(sl)), 2),
        "y_at_381.5": round(sl * at_x + b0, 3),
        "n": len(p),
        "rms": round(float(np.std(p[:, 1] - (sl * p[:, 0] + b0))), 3),
    }


def log_median(images, pose, model, grid, z):
    """Log brightness of the median of the orthorectified frames, and the median itself."""
    mx, my = grid.remap(model, pose, z)
    stack = np.array(
        [cv2.cvtColor(cv2.remap(im, mx, my, cv2.INTER_LINEAR), cv2.COLOR_BGR2GRAY) for im in images]
    )
    med = np.median(stack, 0).astype(np.float32)
    return np.log(med + 8.0), med


def register(images, pose, model, settings):
    """Trench centre, axis and width from wrist frames at pose. Return (result, median image)."""
    r, t = settings.registration, settings.trench
    grid = Grid(r["window"], r["grid_mm"])
    plane = float(r["plane_z"])
    L, med = log_median(images, pose, model, grid, plane)
    e = r["edges"]
    outer = line_fit(L, grid, e["outer_minus_y"])
    plus = line_fit(L, grid, e["wide_plus_y_rim"])
    minus = y_edge(L, grid, e["wide_minus_y_rim"])[0]
    far = x_edge(L, grid, e["far_end_rim"])[0]
    step = x_edge(L, grid, e["step"])[0]
    res = {
        "pose": [round(float(v), 3) for v in pose],
        "plane": plane,
        "outer": outer,
        "plus_rim": plus,
        "minus_rim": round(minus, 3),
        "far": round(far, 3),
        "step": round(step, 3),
        "notes": [],
    }
    if not outer:
        res["ok"] = False
        res["notes"].append("no outer -Y edge line")
        return res, med
    centre = [float(v) for v in t["centre"]]
    nominal_axis = float(r["axis_deg"])
    cy_rule = outer["y_at_381.5"] + float(r["rule"])
    cy_rims = (minus + plus["y_at_381.5"]) / 2 if plus else None
    cx = (far + step) / 2
    if abs(cx - centre[0]) > float(r["x_tolerance"]):
        res["notes"].append(f"X centre {cx:.2f} off nominal: nominal X used")
        cx = centre[0]
    degs = [outer["deg"]] + ([plus["deg"]] if plus else [])
    axis = float(np.mean(degs))
    axis_tol = float(r["axis_tolerance"])
    if abs(axis - nominal_axis) > axis_tol:
        res["notes"].append(f"axis {axis:.2f} more than {axis_tol} off nominal: nominal used")
        axis = nominal_axis
    res.update(
        {
            "centre": [round(cx, 3), round(cy_rule, 3)],
            "centre_y_rims": round(cy_rims, 3) if cy_rims else None,
            "axis_deg": round(axis, 3),
            "stage_repeat_dy": round(outer["y_at_381.5"] - float(r["outer_y"]), 3),
            "width": round(plus["y_at_381.5"] - minus, 3) if plus else None,
        }
    )
    y_tol = float(r["y_tolerance"])
    res["ok"] = bool(abs(cy_rule - centre[1]) < y_tol)
    if not res["ok"]:
        res["notes"].append(f"centre Y {cy_rule:.2f} more than {y_tol} from nominal")
    return res, med
