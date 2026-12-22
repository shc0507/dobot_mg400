"""Fit one dark chip on a bright surface in a wrist camera frame.

fit() maps a window aligned to yaw0 (degrees counterclockwise from arm +X) on the plane at
height z into an orthographic image (0.04 mm per pixel), takes the dark blob nearest the
window centre, then fits each long edge by gradient scans with sub-pixel peaks. It returns the
chip centre and size in mm (arm frame) and the long-edge yaw folded to (-90, 90].
"""

import math

import cv2
import numpy as np

from vision import wrist_camera

STEP_MM = 0.04


def fold(degrees):
    while degrees <= -90:
        degrees += 180
    while degrees > 90:
        degrees -= 180
    return degrees


def ortho(model, image, pose, z, centre, yaw0, half_l, half_w):
    """Rows run across the chip (-half_w..half_w), columns along it (-half_l..half_l)."""
    a = math.radians(yaw0)
    u, n = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
    s = np.arange(-half_l, half_l, STEP_MM)
    t = np.arange(-half_w, half_w, STEP_MM)
    grid_s, grid_t = np.meshgrid(s, t)
    points = (
        np.asarray(centre, float)[None, :]
        + grid_s.ravel()[:, None] * u
        + grid_t.ravel()[:, None] * n
    )
    pixels = wrist_camera.surface_pixels(model, points, pose, z).astype(np.float32)
    out = cv2.remap(
        image,
        pixels[:, 0].reshape(grid_s.shape),
        pixels[:, 1].reshape(grid_s.shape),
        cv2.INTER_CUBIC,
    )
    return out, u, n, s, t


def _edge(gray, side, centre_local, length, width, angle, s, t):
    d = np.diff(cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 1.2), axis=0)
    cs, ct = centre_local
    tan = math.tan(math.radians(angle))
    sign = -1 if side == "minus" else 1
    out = []
    for sa in np.arange(cs - (length / 2 - 0.8), cs + (length / 2 - 0.8), STEP_MM):
        line = ct + tan * (sa - cs) + sign * width / 2 / math.cos(math.radians(angle))
        i = int(round((sa - s[0]) / STEP_MM))
        ja, jb = int((line - 0.5 - t[0]) / STEP_MM), int((line + 0.5 - t[0]) / STEP_MM)
        if ja < 1 or jb >= d.shape[0] or i < 0 or i >= d.shape[1]:
            continue
        column = -d[ja:jb, i] if side == "minus" else d[ja:jb, i]
        k = int(np.argmax(column))
        if column[k] < 5 or k in (0, len(column) - 1):
            continue
        a0, a1, a2 = column[k - 1], column[k], column[k + 1]
        den = a0 - 2 * a1 + a2
        out.append((sa, t[0] + (ja + k + 0.5 + (0.5 * (a0 - a2) / den if den else 0.0)) * STEP_MM))
    if len(out) < 30:
        return None
    pts = np.array(out)
    for _ in range(4):
        slope, offset = np.polyfit(pts[:, 0], pts[:, 1], 1)
        residual = pts[:, 1] - (slope * pts[:, 0] + offset)
        pts = pts[np.abs(residual) < max(0.05, 2.0 * np.std(residual))]
    return {"slope": slope, "t_at_c": slope * cs + offset, "n": len(pts)}


def fit(model, image, pose, z, centre, yaw0, half_l=11.0, half_w=6.0):
    """Return {"centre", "size": [width, length], "yaw_deg", "taper_deg"}, or None.

    Return {"error": ...} when the chip lies more than 20 degrees from yaw0.
    """
    o, u, n, s, t = ortho(model, image, pose, z, centre, yaw0, half_l, half_w)
    gray = cv2.cvtColor(o, cv2.COLOR_BGR2GRAY) if o.ndim == 3 else o
    white, dark = float(np.percentile(gray, 90)), float(np.percentile(gray, 3))
    mask = (gray < 0.5 * (white + dark)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    contours = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    mid = np.array([len(s) / 2, len(t) / 2])
    good = [c for c in contours if cv2.contourArea(c) * STEP_MM * STEP_MM > 4.0]
    if not good:
        return None
    contour = min(good, key=lambda c: np.linalg.norm(c.reshape(-1, 2).mean(0) - mid))
    pts = contour.reshape(-1, 2).astype(np.float64)
    local = np.column_stack([s[0] + pts[:, 0] * STEP_MM, t[0] + pts[:, 1] * STEP_MM])
    (cs, ct), (w, h), angle = cv2.minAreaRect(local.astype(np.float32))
    if w < h:
        angle += 90.0
    angle = fold(angle)
    if abs(angle) > 20:
        return {"error": f"chip {angle:.1f} deg from the window axis"}
    length, width = max(w, h), min(w, h)
    edges = {}
    for side in ("minus", "plus"):
        edge = _edge(gray, side, (cs, ct), length, width, angle, s, t)
        if edge:
            edges[side] = {"deg": math.degrees(math.atan(edge["slope"])) + yaw0, **edge}
    yaw = float(np.mean([e["deg"] for e in edges.values()])) if edges else angle + yaw0
    if len(edges) == 2:
        ct = float(np.mean([e["t_at_c"] for e in edges.values()]))
        taper = abs(edges["minus"]["deg"] - edges["plus"]["deg"])
    else:
        taper = 9.0
    xy = np.asarray(centre, float) + cs * u + ct * n
    return {
        "centre": [round(float(xy[0]), 3), round(float(xy[1]), 3)],
        "size": [round(float(width), 2), round(float(length), 2)],
        "yaw_deg": round(fold(yaw), 2),
        "taper_deg": round(float(taper), 2),
    }
