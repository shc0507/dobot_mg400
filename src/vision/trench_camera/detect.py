"""Trench and chip detection in a trench camera frame (base view, 3840x2160 pixels).

Steps:

1. Crucible outer long edges (white crucible on the dark stage): strongest brightness step per row.
2. Trench rims: the step from the wall top to the darker inner wall face, searched in a band
   inside each outer edge. The near-end wall (+X) and the -Y step (wide to narrow part) are rows of
   the strongest step along columns.
3. Chip: the largest dark component inside the rims; its rectangle in the wall-top plane.
4. Homography image -> wall-top plane from the 4 wide-part corners (outer edges x step/near end)
   and the trench model. Arm-frame numbers are as good as the trench model at this stage-out;
   the trench-frame numbers (chip to rims, chip to the step) do not depend on it.
5. The chip top is under the wall tops (depth - chip thickness). The plane homography puts a
   point d under the plane d / tan(elevation) too far toward the camera (+X); the elevation comes
   from the foreshortening of the homography.
"""

import cv2
import numpy as np


def robust_line(ys, xs, iters=3, k=2.5):
    """Fit x = a*y + b with repeated MAD rejection. Return (a, b, residual MAD px, kept count)."""
    ys, xs = np.asarray(ys, float), np.asarray(xs, float)
    keep = np.ones(len(ys), bool)
    for _ in range(iters):
        a, b = np.polyfit(ys[keep], xs[keep], 1)
        r = xs - (a * ys + b)
        mad = np.median(np.abs(r[keep])) + 1e-6
        keep = np.abs(r) < k * 1.4826 * mad + 0.5
    a, b = np.polyfit(ys[keep], xs[keep], 1)
    r = xs[keep] - (a * ys[keep] + b)
    return float(a), float(b), float(np.median(np.abs(r))), int(keep.sum())


def subpix(profile, i):
    """Parabolic peak refinement of a profile around index i."""
    if 0 < i < len(profile) - 1:
        y0, y1, y2 = profile[i - 1], profile[i], profile[i + 1]
        den = y0 - 2 * y1 + y2
        if den != 0:
            return i + 0.5 * (y0 - y2) / den
    return float(i)


def intersect(l1, l2):
    """l1: x = a*y + b (a long edge); l2: y = c*x + d (a cross edge). Return (x, y)."""
    a, b = l1[:2]
    c, d = l2[:2]
    y = (c * b + d) / (1 - c * a)
    return a * y + b, y


def _bands(settings, shift):
    d = settings.detect
    dx, dy = shift

    def band(key, by):
        return int(d[key][0]) + by, int(d[key][1]) + by

    return {
        "rows": band("rows", dy),
        "out_l": band("out_left", dx),
        "out_r": band("out_right", dx),
        "near_y": band("near_y", dy),
        "step_y": band("step_y", dy),
    }


def detect(image, settings, shift=(0, 0), ref_ends=None, out_prefix=None):
    """Trench lines, homography to the wall-top plane and the chip in one frame.

    shift: crucible shift (dx, dy) in px of the search bands. ref_ends: near/step lines of the last
    reference, already moved by the crucible shift, as {"near": {"a", "b", "mad_px", "n"},
    "step": {...}}; used only when the near-end fit here is poor (the caller checks that the outer
    walls agree with that reference). out_prefix: write <prefix>_overlay.jpg and _topview.jpg.
    """
    if image.shape[1] != 3840:
        height = int(round(image.shape[0] * 3840 / image.shape[1]))
        image = cv2.resize(image, (3840, height), interpolation=cv2.INTER_CUBIC)
    fixed = None
    if ref_ends is not None:
        fixed = {k: (v["a"], v["b"], v["mad_px"], v["n"]) for k, v in ref_ends.items()}
    dx, dy = (int(v) for v in shift)
    return _detect(image, settings, _bands(settings, (dx, dy)), (dx, dy), fixed, out_prefix)


def _detect(im, settings, b, roi_shift, fixed_ends, out_prefix):
    d, t = settings.detect, settings.trench
    wide_x, wide_y = tuple(t["wide_x"]), tuple(t["wide_y"])
    outer_y, centre = tuple(t["outer_y"]), tuple(t["centre"])
    rows_band, out_l, out_r = b["rows"], b["out_l"], b["out_r"]
    near_y, step_y = b["near_y"], b["step_y"]
    rim_in = tuple(int(v) for v in d["rim_in"])

    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.GaussianBlur(gray, (7, 7), 0)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=5)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=5)

    # Chip mask first, so its rows and columns are not used for the rim fits. The threshold is
    # relative to the crucible white, so it holds for any exposure.
    white = float(np.percentile(g[rows_band[0] : rows_band[1], out_l[1] : out_r[0]], 75))
    dark = (g < float(d["dark_fraction"]) * white).astype(np.uint8)

    pts = {k: ([], []) for k in ("outL", "outR", "rimL", "rimR")}
    for y in np.arange(*rows_band, 4):
        seg_l, seg_r = gx[y, out_l[0] : out_l[1]], gx[y, out_r[0] : out_r[1]]
        xl = out_l[0] + int(np.argmax(seg_l))
        xr = out_r[0] + int(np.argmin(seg_r))
        pts["outL"][0].append(y)
        pts["outL"][1].append(out_l[0] + subpix(seg_l, xl - out_l[0]))
        pts["outR"][0].append(y)
        pts["outR"][1].append(out_r[0] + subpix(-seg_r, xr - out_r[0]))
        lo, hi = xl + rim_in[0], xl + rim_in[1]
        seg = gx[y, lo:hi]
        if dark[y, lo:hi].sum() == 0:
            i = int(np.argmin(seg))
            pts["rimL"][0].append(y)
            pts["rimL"][1].append(lo + subpix(-seg, i))
        lo, hi = xr - rim_in[1] - 30, xr - rim_in[0]
        seg = gx[y, lo:hi]
        if dark[y, lo:hi].sum() == 0:
            i = int(np.argmin(seg))
            pts["rimR"][0].append(y)
            pts["rimR"][1].append(lo + subpix(-seg, i))
    lines = {k: robust_line(*v) for k, v in pts.items()}

    def x_at(name, y):
        a, b0 = lines[name][:2]
        return a * y + b0

    # A chip close to a rim spoils that rim's fit. When a rim is not parallel to its outer edge,
    # place the end search columns from the outer edges instead of the rims.
    rim_tilt = max(
        abs(lines["rimL"][0] - lines["outL"][0]), abs(lines["rimR"][0] - lines["outR"][0])
    )
    if rim_tilt > float(d["rim_parallel_max"]):
        span = outer_y[1] - outer_y[0]
        rim_l = (wide_y[0] - outer_y[0]) / span
        rim_r = (wide_y[1] - outer_y[0]) / span

        def x_at(name, y, _o=x_at):  # noqa: F811
            left, right = _o("outL", y), _o("outR", y)
            f = rim_l if name == "rimL" else rim_r
            return left + f * (right - left)

    near, step = ([], []), ([], [])
    for frac in np.linspace(0.15, 0.85, 15):
        ym = 0.5 * (near_y[0] + near_y[1])
        x = int(round(x_at("rimL", ym) + frac * (x_at("rimR", ym) - x_at("rimL", ym))))
        col = gy[near_y[0] : near_y[1], x]
        i = int(np.argmin(col))
        near[0].append(x)
        near[1].append(near_y[0] + subpix(-col, i))
    for frac in np.linspace(0.05, 0.25, 6):
        ym = 0.5 * (step_y[0] + step_y[1])
        x = int(round(x_at("rimL", ym) + frac * (x_at("rimR", ym) - x_at("rimL", ym))))
        col = gy[step_y[0] : step_y[1], x]
        i = int(np.argmin(col))
        step[0].append(x)
        step[1].append(step_y[0] + subpix(-col, i))
    lines["near"] = robust_line(*near)  # here y = c*x + d
    # The step is short: keep the near-end slope, fit only its offset.
    c_near = lines["near"][0]
    off = np.array(step[1]) - c_near * np.array(step[0])
    med = float(np.median(off))
    lines["step"] = (c_near, med, float(np.median(np.abs(off - med))), len(off))
    ends_fit = {"near_mad_px": float(lines["near"][2]), "step_mad_px": float(lines["step"][2])}
    ends_max = float(d["ends_mad_max_px"])
    ends_from_reference = bool(fixed_ends) and max(lines["near"][2], lines["step"][2]) > ends_max
    if ends_from_reference:
        lines["near"], lines["step"] = fixed_ends["near"], fixed_ends["step"]

    # Homography from the outer top edges (high contrast) and the near/step lines. The inner rims
    # (white on white) are only a cross-check: their fit depends on exposure.
    c_img = np.array(
        [
            intersect(lines["outL"], lines["step"]),
            intersect(lines["outL"], lines["near"]),
            intersect(lines["outR"], lines["near"]),
            intersect(lines["outR"], lines["step"]),
        ],
        np.float32,
    )
    c_mod = np.array(
        [
            [wide_x[0], outer_y[0]],
            [wide_x[1], outer_y[0]],
            [wide_x[1], outer_y[1]],
            [wide_x[0], outer_y[1]],
        ],
        np.float32,
    )
    H, _ = cv2.findHomography(c_img, c_mod)
    Hinv = np.linalg.inv(H)

    def to_plane(p):
        q = cv2.perspectiveTransform(np.array([[p]], np.float32), H)[0, 0]
        return float(q[0]), float(q[1])

    def px(xy):
        return cv2.perspectiveTransform(np.array([[xy]], np.float32), Hinv)[0, 0]

    c0 = px(centre)
    s_x = float(np.linalg.norm(px((centre[0] + 1, centre[1])) - c0))
    s_y = float(np.linalg.norm(px((centre[0], centre[1] + 1)) - c0))
    elev = float(np.degrees(np.arcsin(min(1.0, s_x / s_y))))

    rim_mod = np.array(
        [
            [[wide_x[0], wide_y[0]]],
            [[wide_x[1], wide_y[0]]],
            [[wide_x[1], wide_y[1]]],
            [[wide_x[0], wide_y[1]]],
        ],
        np.float32,
    )
    poly = np.round(cv2.perspectiveTransform(rim_mod, Hinv).reshape(-1, 2)).astype(np.int32)
    chip = _chip(dark, poly, H, elev, settings)

    x0, y0 = int(poly[:, 0].min()), int(poly[:, 1].min())
    x1, y1 = int(poly[:, 0].max()), int(poly[:, 1].max())
    roi = gray[y0:y1, x0:x1]
    focus = {
        "laplacian_var_trench": float(cv2.Laplacian(roi, cv2.CV_32F).var()),
        "mean_trench": float(roi.mean()),
        "saturated_pct_trench": float((roi >= 250).mean() * 100),
    }
    # Edge width (10-90 %) of the -Y outer edge at the trench centre row, px: a blur measure.
    yc = int(round(c0[1]))
    xe = lines["outL"][0] * yc + lines["outL"][1]
    prof = g[yc, int(xe) - 25 : int(xe) + 25]
    lo_, hi_ = prof[:8].mean(), prof[-8:].mean()
    t10, t90 = lo_ + 0.1 * (hi_ - lo_), lo_ + 0.9 * (hi_ - lo_)
    focus["edge_10_90_px"] = float(np.argmax(prof > t90) - np.argmax(prof > t10))

    res = {
        "shift_px": list(roi_shift),
        "lines_px": {
            k: {"a": v[0], "b": v[1], "mad_px": v[2], "n": v[3]} for k, v in lines.items()
        },
        "ends_from_reference": ends_from_reference,
        "ends_fit": ends_fit,
        "corners_px": c_img.tolist(),
        "scale_px_per_mm": {"along_x": s_x, "across_y": s_y},
        "elevation_deg_from_foreshortening": elev,
        "rims_from_image_Y_at_centre_row": [
            to_plane((x_at("rimL", c0[1]), c0[1]))[1],
            to_plane((x_at("rimR", c0[1]), c0[1]))[1],
        ],
        "rims_model_Y": list(wide_y),
        "chip": chip,
        "focus": focus,
        "H_img_to_walltop": H.tolist(),
    }
    if out_prefix:
        _write_overlays(im, res, lines, b, c_img, poly, c0, (x0, y0, x1, y1), out_prefix)
    return res


def _chip(dark, poly, H, elev, settings):
    """The largest dark component inside the rims, as a rectangle in the wall-top plane."""
    t = settings.trench
    wide_x, wide_y, centre = t["wide_x"], t["wide_y"], t["centre"]
    inside = np.zeros(dark.shape, np.uint8)
    cv2.fillPoly(inside, [poly], 1)
    mask = cv2.morphologyEx(dark * inside, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(mask)
    if n <= 1:
        return None
    k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    if st[k, cv2.CC_STAT_AREA] <= int(settings.detect["min_chip_area_px"]):
        return None
    cnt, _ = cv2.findContours((lab == k).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    hull = cv2.convexHull(cnt[0])
    hp = cv2.perspectiveTransform(hull.reshape(-1, 1, 2).astype(np.float32), H).reshape(-1, 2)
    depth = float(t["depth"]) - float(t["chip_thickness"])
    shift = depth / np.tan(np.radians(elev))
    hp_true = hp - np.array([shift, 0], np.float32)  # parallax: the chip top is under the plane
    (cx, cy), (w, h), ang = cv2.minAreaRect(hp_true)
    if w < h:
        w, h, ang = h, w, ang + 90
    ang = ((ang + 90) % 180) - 90  # long side angle to +X, deg
    box = cv2.boxPoints(((cx, cy), (w, h), ang))
    return {
        "image_centroid_px": [float(cen[k][0]), float(cen[k][1])],
        "area_px": int(st[k, cv2.CC_STAT_AREA]),
        "centre_arm": [float(cx), float(cy)],
        "centre_plane_no_parallax": [float(cx + shift), float(cy)],
        "length": float(w),
        "width": float(h),
        "yaw_to_arm_x_deg": float(ang),
        "gap_to_rims_mm": {
            "-Y": float(np.min(box[:, 1]) - wide_y[0]),
            "+Y": float(wide_y[1] - np.max(box[:, 1])),
        },
        "gap_to_step_mm": float(np.min(box[:, 0]) - wide_x[0]),
        "gap_to_near_end_mm": float(wide_x[1] - np.max(box[:, 0])),
        "offset_from_trench_centre": [float(cx - centre[0]), float(cy - centre[1])],
        "box_arm": box.tolist(),
        "parallax_shift_x_mm": float(shift),
    }


def chip_polygon_px(det):
    """Image polygon (int32, 4 x 2) of the detected chip box, or None."""
    chip = det.get("chip")
    if not chip:
        return None
    Hinv = np.linalg.inv(np.array(det["H_img_to_walltop"], np.float64))
    box = np.array(chip["box_arm"], np.float32) + [chip["parallax_shift_x_mm"], 0]
    poly = cv2.perspectiveTransform(box.reshape(-1, 1, 2), Hinv).reshape(-1, 2)
    return poly.astype(np.int32)


def _write_overlays(im, res, lines, b, c_img, poly, c0, box, out_prefix):
    rows_band = b["rows"]
    H = np.array(res["H_img_to_walltop"], np.float64)
    Hinv = np.linalg.inv(H)
    vis = im.copy()
    for name, colour in (
        ("outL", (255, 0, 0)),
        ("outR", (255, 0, 0)),
        ("rimL", (0, 255, 0)),
        ("rimR", (0, 255, 0)),
    ):
        a, b0 = lines[name][:2]
        p0 = (int(a * rows_band[0] + b0), rows_band[0])
        p1 = (int(a * rows_band[1] + b0), rows_band[1])
        cv2.line(vis, p0, p1, colour, 2)
    for name in ("near", "step"):
        c, d = lines[name][:2]
        xa, xb = int(c_img[:, 0].min()) - 20, int(c_img[:, 0].max()) + 20
        cv2.line(vis, (xa, int(c * xa + d)), (xb, int(c * xb + d)), (0, 200, 255), 2)
    cv2.polylines(vis, [poly], True, (0, 255, 255), 1)
    chip = res["chip"]
    if chip:
        cv2.polylines(vis, [chip_polygon_px(res)], True, (255, 0, 255), 2)
        q = cv2.perspectiveTransform(
            np.array([[chip["centre_plane_no_parallax"]]], np.float32), Hinv
        )[0, 0]
        cv2.drawMarker(vis, (int(q[0]), int(q[1])), (255, 0, 255), cv2.MARKER_CROSS, 30, 2)
    cv2.drawMarker(vis, (int(c0[0]), int(c0[1])), (0, 255, 0), cv2.MARKER_CROSS, 30, 2)
    x0, y0, x1, y1 = box
    crop = vis[max(0, y0 - 150) : y1 + 200, max(0, x0 - 150) : x1 + 150]
    cv2.imwrite(out_prefix + "_overlay.jpg", crop)
    # Top view of the wall-top plane: 40 px/mm, +X up (camera at the bottom), +Y right.
    S, X1, Y0 = 40, 394.0, -95.5
    A = np.array([[0, S, -S * Y0], [-S, 0, S * X1], [0, 0, 1]], np.float64)
    top = cv2.warpPerspective(im, A @ H, (int((-86.5 - Y0) * S), int((X1 - 368.0) * S)))
    cv2.imwrite(out_prefix + "_topview.jpg", top)
