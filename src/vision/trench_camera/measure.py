"""Cup and held-chip measurement in a trench camera frame against a reference of the same view.

Positions are in the trench model frame of detect.py (wall-top plane, mm; X along the trench, Y
across). A point h mm above the wall tops maps to Y_true + h * sY, where sY is the cup parallax of
the chip transfer settings. The yaw of a horizontal chip maps without error at any height.
"""

import cv2
import numpy as np

from .detect import chip_polygon_px


def _H(det):
    return np.array(det["H_img_to_walltop"], np.float64)


def to_plane(det, pts):
    p = np.asarray(pts, np.float32).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(p, _H(det)).reshape(-1, 2)


def _gray(im):
    return cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32), (5, 5), 0)


def _roi(det, shape):
    """Image box around the trench: outer edges +-120 px; step - 700 px (the cup and the arm rise
    above it) to near end + 80 px."""
    c = np.array(det["corners_px"])
    x0, x1 = int(c[:, 0].min()) - 120, int(c[:, 0].max()) + 120
    y0, y1 = int(c[:, 1].min()) - 700, int(c[:, 1].max()) + 80
    return max(0, x0), max(0, y0), min(shape[1], x1), min(shape[0], y1)


def dark_blob(im, ref, det, frac):
    """New dark object pixels where the reference shows the white crucible (cup, held chip).
    Return (largest component mask or None, reference white mask)."""
    g, gr = _gray(im), _gray(ref)
    x0, y0, x1, y1 = _roi(det, g.shape)
    tr = np.zeros(g.shape, np.uint8)
    cv2.fillPoly(tr, [np.round(np.array(det["corners_px"])).astype(np.int32)], 1)
    white = float(np.percentile(gr[tr.astype(bool)], 60))  # crucible floor and walls
    wref = gr > 0.6 * white
    m = wref & (g < frac * white)
    roi = np.zeros(m.shape, bool)
    roi[y0:y1, x0:x1] = True
    m = (m & roi).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    if n < 2:
        return None, wref
    k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    if st[k, cv2.CC_STAT_AREA] < 2000:
        return None, wref
    return lab == k, wref


def _rows(mask, lo, hi):
    out = []
    for v in range(max(0, lo), hi + 1):
        cols = np.flatnonzero(mask[v])
        if len(cols):
            out.append((v, cols[0], cols[-1]))
    return out


def _bounded(wref, v, left, right, gap=4, run=6):
    """Both edges have the white crucible beside them in the reference (the outline is the
    object, not a clip)."""
    w = wref.shape[1]
    return (
        left - gap - run >= 0
        and right + gap + run < w
        and wref[v, left - gap - run : left - gap].all()
        and wref[v, right + gap + 1 : right + gap + run + 1].all()
    )


def cup(im, ref, det, settings, out=None):
    """Cup lip reading. When the shaded floor joins the cup blob (no lip rows), read again with a
    darker threshold. Return None (no cup) or a dict with ok."""
    c = settings.cup
    res = _cup(im, ref, det, settings, float(c["dark_fraction"]), out)
    if res is not None and res.get("ok"):
        return res
    retry = float(c["retry_fraction"])
    res2 = _cup(im, ref, det, settings, retry, out)
    if res2 is not None and res2.get("ok"):
        res2["frac"] = retry
        return res2
    return res


def _cup(im, ref, det, settings, frac, out):
    """Cup lip: the lowest rows of the dark-on-white blob whose both edges lie on white crucible.
    Centre column = median of the row midpoints, mapped at the lip ring centre row (bottom - half
    the ellipse height). Return the mapped centre (wall-top plane) and the lip width."""
    c = settings.cup
    m, wref = dark_blob(im, ref, det, frac)
    if m is None:
        return None
    bottom = int(np.flatnonzero(m.any(1)).max())
    lip = int(c["lip_rows"])
    rows = [q for q in _rows(m, bottom - lip, bottom - 3) if _bounded(wref, *q)]
    if len(rows) < int(c["min_rows"]):
        return {"ok": False, "rows": len(rows), "bottom_row": bottom}
    w = np.array([r - left for _, left, r in rows], float)
    wmax = float(np.percentile(w, 90))
    mids = np.array([0.5 * (left + r) for _, left, r in rows])
    u = float(np.median(mids))
    ratio = det["scale_px_per_mm"]["along_x"] / det["scale_px_per_mm"]["across_y"]
    v = bottom - 0.5 * wmax * ratio
    pl, pc, pr = to_plane(det, [(u - wmax / 2, v), (u, v), (u + wmax / 2, v)])
    res = {
        "ok": True,
        "px": [u, v],
        "bottom_row": bottom,
        "rows": len(rows),
        "width_px": wmax,
        "mid_spread_px": float(np.std(mids)),
        "mapped": pc.tolist(),
        "width_mm": float(abs(pr[1] - pl[1])),
    }
    if out:
        vis = im.copy()
        for q in rows[::3]:
            cv2.circle(vis, (int(q[1]), int(q[0])), 2, (0, 0, 255), -1)
            cv2.circle(vis, (int(q[2]), int(q[0])), 2, (0, 0, 255), -1)
        cv2.drawMarker(vis, (int(u), int(v)), (0, 0, 255), cv2.MARKER_CROSS, 40, 2)
        _trench_overlay(vis, det, settings.trench)
        _save_crop(vis, det, out)
    return res


def held_chip(im, ref, det, settings, out=None):
    """Held chip under the cup: the chip-wide rows at the bottom of the blob (the part of the chip
    +X of the cup lip). Long edges mapped to the plane, fitted as Y = a X + c. Return yaw (deg, to
    the trench axis), midline Y at the mean X of the points (mapped, no parallax correction), width
    and the rows used."""
    h = settings.held
    # The arm shades the trench: use only the near-black part. The polished chip top reflects the
    # black cup and arm on its near part: that band is near-black with straight long edges.
    m, _ = dark_blob(im, ref, det, float(h["dark_fraction"]))
    if m is None:
        return None
    bottom = int(np.flatnonzero(m.any(1)).max())
    rows = _rows(m, bottom - 500, bottom)
    if len(rows) < 40:
        return None
    rows = rows[::-1]  # from the bottom up
    # Start at the lowest run of chip-wide rows: thin shadow lines at the near chip edge can be
    # the lowest dark pixels.
    s_y = det["scale_px_per_mm"]["across_y"]
    lo_w, hi_w = (float(v) * s_y for v in h["width_mm"])
    run = int(h["run_rows"])
    okw = [lo_w <= (r - left) <= hi_w for _, left, r in rows]
    start = next((i for i in range(len(rows) - run) if all(okw[i : i + run])), None)
    if start is None:
        return {"ok": False, "rows": 0, "why": "no run of chip-wide rows"}
    seed = rows[start + 8 : start + run]  # above the bottom transition of the band
    used = _track_edges(_gray(im), seed, int(h["edge_window_px"]), float(h["edge_min"]))
    if len(used) < int(h["min_rows"]):
        return {"ok": False, "rows": len(used)}
    left = to_plane(det, [(lx, v) for v, lx, _ in used])
    right = to_plane(det, [(rx, v) for v, _, rx in used])
    al, cl = _robust_fit(left)
    ar, cr = _robust_fit(right)
    a = 0.5 * (al + ar)
    xm = float(np.mean(np.r_[left[:, 0], right[:, 0]]))
    yl, yr = al * xm + cl, ar * xm + cr
    res = {
        "ok": True,
        "rows": len(used),
        "yaw_deg": float(np.degrees(np.arctan(a))),
        "edge_yaw_deg": [float(np.degrees(np.arctan(al))), float(np.degrees(np.arctan(ar)))],
        "mid_y": float(0.5 * (yl + yr)),
        "x_mean": xm,
        "width_mm": float(abs(yr - yl) * np.cos(np.arctan(a))),
        "x_range": [
            float(min(left[:, 0].min(), right[:, 0].min())),
            float(max(left[:, 0].max(), right[:, 0].max())),
        ],
    }
    if out:
        vis = im.copy()
        for v, lx, rx in used[::4]:
            cv2.circle(vis, (int(lx), int(v)), 2, (0, 0, 255), -1)
            cv2.circle(vis, (int(rx), int(v)), 2, (0, 0, 255), -1)
        _trench_overlay(vis, det, settings.trench)
        _save_crop(vis, det, out)
    return res


def _track_edges(g, seed, window, edge_min):
    """Gradient tracking of the 2 long edges from the seed rows, up and down. Left edge: floor to
    chip (darker); right edge: chip to floor. Return [(row, left x, right x)]."""
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=5) / 48.0  # grey levels per px
    vv = np.array([q[0] for q in seed], float)
    fits = {
        "l": np.polyfit(vv, [q[1] for q in seed], 1),
        "r": np.polyfit(vv, [q[2] for q in seed], 1),
    }
    used = {}

    def track(v_from, v_to, step, refit=True):
        miss = 0
        for v in range(v_from, v_to, step):
            pl = int(round(np.polyval(fits["l"], v)))
            pr = int(round(np.polyval(fits["r"], v)))
            if pl - window < 0 or pr + window + 1 >= g.shape[1] or not 0 <= v < g.shape[0]:
                break
            sl = -gx[v, pl - window : pl + window + 1]
            sr = gx[v, pr - window : pr + window + 1]
            il, ir = int(np.argmax(sl)), int(np.argmax(sr))
            if sl[il] < edge_min or sr[ir] < edge_min:
                miss += 1
                if miss > 8:
                    break
                continue
            miss = 0
            used[v] = (v, pl - window + il, pr - window + ir)
            if refit and len(used) % 10 == 0:
                q = sorted(used.values())
                vq = np.array([x[0] for x in q], float)
                fits["l"] = np.polyfit(vq, [x[1] for x in q], 1)
                fits["r"] = np.polyfit(vq, [x[2] for x in q], 1)

    v_lo, v_hi = int(vv.min()), int(vv.max())
    track(v_hi, v_lo - 300, -1)
    track(v_hi + 1, v_hi + 30, 1, refit=False)
    return sorted(used.values())


def _robust_fit(p):
    a, c = np.polyfit(p[:, 0], p[:, 1], 1)
    res = p[:, 1] - (a * p[:, 0] + c)
    keep = np.abs(res) < 3 * 1.4826 * np.median(np.abs(res)) + 0.02
    return np.polyfit(p[keep, 0], p[keep, 1], 1)


def floor_chip_gone(im, ref, det):
    """Mean brightness inside the chip box of the reference, now and then (a pick makes it
    brighter). None when the reference shows no chip."""
    poly = chip_polygon_px(det)
    if poly is None:
        return None
    mk = np.zeros(im.shape[:2], np.uint8)
    cv2.fillPoly(mk, [poly], 1)
    mk = cv2.erode(mk, np.ones((15, 15), np.uint8)).astype(bool)
    g, gr = _gray(im), _gray(ref)
    return {"now": float(g[mk].mean()), "ref": float(gr[mk].mean())}


def _trench_overlay(vis, det, trench):
    Hinv = np.linalg.inv(_H(det))
    wide_x, wide_y, cy = trench["wide_x"], trench["wide_y"], trench["centre"][1]
    for y, colour in ((wide_y[0], (0, 255, 0)), (cy, (255, 255, 0)), (wide_y[1], (0, 255, 0))):
        p = cv2.perspectiveTransform(
            np.array([[[wide_x[0], y]], [[wide_x[1], y]]], np.float32), Hinv
        )
        cv2.line(vis, tuple(int(v) for v in p[0, 0]), tuple(int(v) for v in p[1, 0]), colour, 1)


def _save_crop(vis, det, out):
    x0, y0, x1, y1 = _roi(det, vis.shape)
    cv2.imwrite(str(out), vis[y0:y1, x0:x1])
