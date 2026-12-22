"""Base view of the trench camera: drift check, turn correction and the crucible shift.

All trench camera geometry (detection bands, measurement masks, stored references) belongs to 1
view: the base frame. A raw camera frame is warped into that view with the stored homography H.
When the camera turns, only H changes.

A turn of the camera about its lens moves every image point by the same homography, at every
depth. A camera that moved sideways shows parallax: near and far parts of the scene move by
different amounts. check_frame() measures that parallax and refuses a turn correction when it is
there. The crucible box is left out of the fit: the crucible shifts between stage-outs.

Conditions for a check: stage out, arm out of the camera view (PARK or the tray look pose).
"""

import datetime
import json
import os
from pathlib import Path

import cv2
import numpy as np


def now_est():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-5)))


def gray(im):
    return im if im.ndim == 2 else cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)


def _grad(g, s):
    g = cv2.resize(g.astype(np.float32), None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    g = cv2.GaussianBlur(g, (5, 5), 0)
    return cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


def _mask(shape, s, box):
    m = np.full((int(round(shape[0] * s)), int(round(shape[1] * s))), 255, np.uint8)
    x0, y0, x1, y1 = (int(v * s) for v in box)
    m[y0:y1, x0:x1] = 0
    return m


def _init(base, frame):
    """Coarse start: phase correlation (translation) at 1/8 size."""
    s = 0.125
    a, b = (cv2.resize(gray(x).astype(np.float32), None, fx=s, fy=s) for x in (base, frame))
    win = cv2.createHanningWindow(a.shape[::-1], cv2.CV_32F)
    (dx, dy), _ = cv2.phaseCorrelate(a, b, win)
    return np.array([[1, 0, -dx / s], [0, 1, -dy / s], [0, 0, 1]], np.float64)


def fit(base, frame, box, H0=None):
    """Homography H (frame -> base view) by ECC on gradient images, coarse to fine; box masked.
    Return (H, correlation) or (None, 0.0)."""
    b, f = gray(base), gray(frame)
    starts = [H0] if H0 is not None else []
    starts.append(_init(b, f))
    best = None
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 150, 1e-6)
    for M0 in starts:
        M, cc = np.array(M0, np.float64), None
        try:
            for s in (0.125, 0.25, 0.5):
                S = np.diag([s, s, 1.0])
                W = (S @ np.linalg.inv(M) @ np.linalg.inv(S)).astype(np.float32)
                cc, W = cv2.findTransformECC(
                    _grad(b, s),
                    _grad(f, s),
                    W,
                    cv2.MOTION_HOMOGRAPHY,
                    criteria,
                    _mask(b.shape, s, box),
                    5,
                )
                M = np.linalg.inv(np.linalg.inv(S) @ W.astype(np.float64) @ S)
        except cv2.error:
            continue
        M /= M[2, 2]
        if best is None or cc > best[1]:
            best = (M, float(cc))
    if best is None:
        return None, 0.0
    return best


def warp(im, H):
    return cv2.warpPerspective(
        im,
        np.asarray(H, np.float64),
        (im.shape[1], im.shape[0]),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def parallax(base, frame, H, box):
    """Patch translations left after the warp (px), outside the box. Turn only: all about 0."""
    o, n = gray(base).astype(np.float32), warp(gray(frame), H).astype(np.float32)
    res = []
    x0, y0, x1, y1 = box
    for y in range(100, o.shape[0] - 300, 250):
        for x in range(100, o.shape[1] - 400, 350):
            if x < x1 and x + 400 > x0 and y < y1 and y + 300 > y0:
                continue
            a, b = o[y : y + 300, x : x + 400], n[y : y + 300, x : x + 400]
            if a.std() < 6 or b.std() < 6:
                continue
            (dx, dy), r = cv2.phaseCorrelate(
                cv2.GaussianBlur(a, (5, 5), 0), cv2.GaussianBlur(b, (5, 5), 0)
            )
            if r > 0.15:
                res.append((x + 200, y + 150, float(dx), float(dy), float(r)))
    return res


def parallax_stats(res):
    """Signed patch shifts after the warp. A turn leaves all near 0. A sideways move leaves the near
    scene (bottom rows: stage plate) shifted against the far scene (top rows: background)."""
    if not res:
        return {"patches": 0, "median_px": 0.0, "p90_px": 0.0}
    a = np.array(res)
    mag = np.hypot(a[:, 2], a[:, 3])
    far, near = a[a[:, 1] < 800], a[a[:, 1] > 1400]
    out = {
        "patches": len(a),
        "median_px": round(float(np.median(mag)), 2),
        "p90_px": round(float(np.percentile(mag, 90)), 2),
    }
    if len(far) >= 3 and len(near) >= 3:
        d = np.median(near[:, 2:4], axis=0) - np.median(far[:, 2:4], axis=0)
        out["near_vs_far_px"] = round(float(np.hypot(*d)), 2)
    return out


def _move(H, p):
    q = np.asarray(H, np.float64) @ np.array([p[0], p[1], 1.0])
    return q[:2] / q[2]


def describe(H_old, H_new, scale, box, focal_px):
    """Drift of a new fit against the stored one at the trench point of the base view."""
    x0, y0, x1, y1 = box
    p = np.array([(x0 + x1) / 2, (y0 + y1) / 2], np.float64)
    a = _move(np.linalg.inv(H_old), p)
    b = _move(np.linalg.inv(H_new), p)
    d = b - a
    rel = np.asarray(H_new, np.float64) @ np.linalg.inv(np.asarray(H_old, np.float64))
    roll = float(np.degrees(np.arctan2(rel[1, 0], rel[0, 0])))
    along = scale.get("along_x") or 22.0
    across = scale.get("across_y") or 35.0
    return {
        "trench_px": round(float(np.hypot(*d)), 1),
        "dx_px": round(float(d[0]), 1),
        "dy_px": round(float(d[1]), 1),
        "pan_deg": round(float(np.degrees(np.arctan2(d[0], focal_px))), 2),
        "tilt_deg": round(float(np.degrees(np.arctan2(d[1], focal_px))), 2),
        "roll_deg": round(roll, 2),
        "across_trench_mm": round(float(abs(d[0]) / across), 2),
        "along_trench_mm": round(float(abs(d[1]) / along), 2),
    }


def check_frame(frame, base, H_old, settings):
    """Drift of a raw frame against the stored view H_old.

    Return a dict with verdict ok | turned | moved | no_fit, why, and the new H (not for no_fit).
    """
    v = settings.view
    box = tuple(int(x) for x in v["crucible_box"])
    H_old = np.array(H_old, np.float64)
    H, cc = fit(base, frame, box, H_old)
    if H is None:
        return {"verdict": "no_fit", "why": "no alignment to the base view found", "cc": cc}
    scale = settings.base_det.get("scale_px_per_mm") or {}
    drift = describe(H_old, H, scale, box, float(v["focal_px"]))
    res = parallax(base, frame, H, box)
    par = parallax_stats(res)
    out = {"cc": round(cc, 3), "drift": drift, "parallax": par, "H": H.tolist()}
    if cc < float(v["min_cc"]) or len(res) < int(v["min_patches"]):
        out.update(
            verdict="no_fit",
            why=f"alignment weak (cc {cc:.2f}, {len(res)} patches): the scene differs from the"
            " base (stage out? arm or a hand in the view? light?)",
        )
    elif drift["trench_px"] > float(v["max_drift_px"]):
        out.update(verdict="no_fit", why=f"drift {drift['trench_px']} px: not the reference scene")
    elif par["p90_px"] > float(v["parallax_px"]) or par.get("near_vs_far_px", 0) > float(
        v["near_far_px"]
    ):
        out.update(
            verdict="moved",
            why=f"parallax after the warp (near vs far {par.get('near_vs_far_px')} px, p90 "
            f"{par['p90_px']} px): the camera moved, not only turned; a turn correction is not"
            " valid",
        )
    elif drift["trench_px"] <= float(v["ok_px"]):
        out.update(
            verdict="ok", why=f"drift {drift['trench_px']} px at the trench (limit {v['ok_px']})"
        )
    else:
        out.update(
            verdict="turned",
            why=f"camera4 turned: pan {drift['pan_deg']} deg, tilt {drift['tilt_deg']} deg, roll "
            f"{drift['roll_deg']} deg; the trench is {drift['trench_px']} px "
            f"({drift['across_trench_mm']} mm across, {drift['along_trench_mm']} mm along) from"
            " the stored view; a turn correction is valid",
        )
    return out


def _g(z):
    z = cv2.GaussianBlur(gray(z).astype(np.float32), (7, 7), 0)
    return cv2.magnitude(cv2.Sobel(z, cv2.CV_32F, 1, 0), cv2.Sobel(z, cv2.CV_32F, 0, 1))


def crucible_shift(ref_im, im, settings):
    """Shift (dx, dy, score) of the crucible in a warped frame against a warped reference frame
    (template match on gradients). The warp removed the camera turn, so this is the crucible's own
    shift. A low score: the trench looks different (chip, debris, light)."""
    x0, y0, x1, y1 = (int(v) for v in settings.view["trench_box"])
    margin = int(settings.view["shift_margin_px"])
    t = _g(ref_im[y0:y1, x0:x1])
    g = _g(im[y0 - margin : y1 + margin, x0 - margin : x1 + margin])
    res = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
    _, sc, _, loc = cv2.minMaxLoc(res)
    return loc[0] - margin, loc[1] - margin, float(sc)


def trench_consistent(det, base_det, settings):
    """Trench detection of a new reference against the base view geometry (a turn correction
    leaves it unchanged). Return (ok, numbers)."""
    c = settings.view["consistency"]
    sa, sb = det["scale_px_per_mm"], base_det["scale_px_per_mm"]
    k = np.array(det["corners_px"])
    n = {
        "along_scale_rel": round(sa["along_x"] / sb["along_x"] - 1, 3),
        "across_scale_rel": round(sa["across_y"] / sb["across_y"] - 1, 3),
        "elevation_diff_deg": round(
            det["elevation_deg_from_foreshortening"]
            - base_det["elevation_deg_from_foreshortening"],
            2,
        ),
        # rim lengths (corners 0-1 on one rim, 3-2 on the other) must agree
        "rim_length_diff_px": round(
            float(abs(np.linalg.norm(k[1] - k[0]) - np.linalg.norm(k[2] - k[3]))), 1
        ),
        "edge_mad_px": round(max(det["lines_px"][x]["mad_px"] for x in ("outL", "outR")), 2),
    }
    rel = float(c["scale_rel"])
    ok = (
        abs(n["along_scale_rel"]) < rel
        and abs(n["across_scale_rel"]) < rel
        and abs(n["elevation_diff_deg"]) < float(c["elevation_deg"])
        and n["rim_length_diff_px"] < float(c["rim_length_px"])
        and n["edge_mad_px"] <= float(c["edge_mad_px"])
    )
    return ok, n


class ViewStore:
    """The current view (H) in state_dir/view.json and the archive of earlier views.

    With no stored view, the seed H of config/cameras/trench.json is the current view.
    """

    def __init__(self, state_dir, seed_h):
        self.dir = Path(state_dir)
        self.path = self.dir / "view.json"
        self.archive_dir = self.dir / "archive"
        self.seed_h = seed_h

    def load(self):
        if self.path.exists():
            return json.loads(self.path.read_text())
        return {"H": self.seed_h, "made": None, "how": "seed view of config/cameras/trench.json"}

    def save(self, view):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(view, indent=1))
        os.replace(tmp, self.path)

    def archive(self, view, why):
        stamp = now_est().strftime("%Y%m%d_%H%M%S")
        name, k = stamp, 1
        while (self.archive_dir / name).exists():
            name, k = f"{stamp}_{k}", k + 1
        d = self.archive_dir / name
        d.mkdir(parents=True)
        (d / "view.json").write_text(json.dumps(view, indent=1))
        (d / "why.json").write_text(json.dumps({"why": why}))
        return name

    def apply(self, result, why):
        """Store the new H of a check result; the old view goes to the archive. Return
        (view, archive name)."""
        view = self.load()
        name = self.archive(view, why)
        view = {
            "H": result["H"],
            "made": now_est().isoformat(timespec="seconds"),
            "how": why,
            "archived_previous": name,
            "fit": {k: result[k] for k in ("cc", "drift", "parallax")},
        }
        self.save(view)
        return view, name

    def names(self):
        return (
            sorted(p.name for p in self.archive_dir.iterdir()) if self.archive_dir.is_dir() else []
        )

    def rollback(self, name=None):
        """Restore an archived view (default: the newest); the current one is archived first."""
        names = self.names()
        name = name or (names[-1] if names else None)
        if name not in names:
            raise KeyError(f"no archived view {name}")
        restored = json.loads((self.archive_dir / name / "view.json").read_text())
        if self.path.exists():
            self.archive(self.load(), f"before rollback to {name}")
        self.save(restored)
        return name
