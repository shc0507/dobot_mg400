"""Conservative, bounded opening evidence from raw microscope frames.

Long border bands are possible rims, not semantic labels. A chip edge can have
the same appearance. The planner must retain inferred boundaries as coverage
gaps, including when separate views support the same edge geometry.
"""

from pathlib import Path

from .scan_edges import dark_border

THUMBNAIL = 512
MAX_PIXELS = 40_000_000


def _image(path, observation):
    import cv2

    width, height = observation.get("width"), observation.get("height")
    if (
        type(width) is not int
        or type(height) is not int
        or min(width, height) < 32
        or width * height > MAX_PIXELS
    ):
        raise ValueError("The search image dimensions are invalid.")
    frame = cv2.imread(str(Path(path)), cv2.IMREAD_GRAYSCALE)
    if frame is None or list(frame.shape) != [height, width]:
        raise ValueError("The search image does not match its captured dimensions.")
    ratio = min(1, THUMBNAIL / max(width, height))
    gray = cv2.resize(frame, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
    return gray, width / gray.shape[1], height / gray.shape[0]


def _bands(gray, x_scale, y_scale):
    import numpy as np

    height, width = gray.shape
    boundaries = []
    for axis in (0, 1):
        # Work on column profiles for each orientation. Long agreement across
        # scan lines rejects small markings and individual bright features.
        image = gray if axis == 0 else gray.T
        count = image.shape[1]
        difference = np.abs(np.diff(image.astype(float), axis=1))
        central = difference[int(image.shape[0] * 0.1) : int(image.shape[0] * 0.9)]
        support = np.mean(central > 12, axis=0)
        candidates = np.flatnonzero(support > 0.65)
        ranked = sorted(candidates, key=lambda x: float(support[x]), reverse=True)
        used = []
        for pixel in ranked:
            if not 0.08 * count < pixel < 0.92 * count:
                continue
            if any(abs(pixel - old) < 0.08 * count for old in used):
                continue
            left, right = image[:, :pixel], image[:, pixel + 1 :]
            means = [float(np.median(part)) for part in (left, right)]
            if abs(means[0] - means[1]) < 30:
                continue
            outside = -1 if means[0] < means[1] else 1
            outer, inner = (left, right) if outside < 0 else (right, left)
            if float(np.std(outer)) > 0.7 * max(float(np.std(inner)), 8):
                continue
            raw = (pixel + 0.5) * (x_scale if axis == 0 else y_scale)
            endpoints = (
                [[raw, 0.0], [raw, height * y_scale]]
                if axis == 0
                else [[0.0, raw], [width * x_scale, raw]]
            )
            boundaries.append(
                {
                    "endpoints": endpoints,
                    "normal_px": [outside, 0] if axis == 0 else [0, outside],
                    "support_fraction": float(support[pixel]),
                    "contrast": abs(means[0] - means[1]),
                    "source": "long_border_band",
                    "evidence": "inferred_rim",
                    # A shallow circular arc can look straight in one field.
                    "prunable": False,
                }
            )
            used.append(pixel)
            if len(used) >= 2:
                break
    return boundaries


def _border_contours(gray, x_scale, y_scale):
    """Trace partial border bands without fitting a circle or an ellipse."""
    import cv2
    import numpy as np

    smooth = cv2.GaussianBlur(gray, (5, 5), 0)
    results = []
    for axis in (0, 1):
        oriented = smooth if axis == 0 else smooth.T
        rows, columns = oriented.shape
        for side in (-1, 1):
            image = oriented if side < 0 else oriented[:, ::-1]
            outer = float(np.median(image[:, : max(2, int(columns * 0.04))]))
            inner = float(np.percentile(image, 75))
            if inner - outer < 35:
                continue
            threshold = outer + max(25, (inner - outer) * 0.35)
            points = []
            for row in np.linspace(0.03 * rows, 0.97 * rows - 1, 48).astype(int):
                line = image[row]
                if float(np.median(line[: max(2, int(columns * 0.04))])) >= threshold:
                    continue
                bright = np.convolve((line > threshold).astype(int), np.ones(5), mode="valid")
                candidates = np.flatnonzero(bright >= 5)
                if not len(candidates):
                    continue
                edge = int(candidates[0])
                if not 0.06 * columns < edge < 0.94 * columns:
                    continue
                sample = line[edge + 4 : min(columns, edge + 30)]
                if not len(sample) or float(np.median(sample)) - outer < 30:
                    continue
                pixel = edge if side < 0 else columns - 1 - edge
                points.append([float(pixel), float(row)])
            if len(points) < 24 or points[-1][1] - points[0][1] < rows * 0.55:
                continue
            points = np.array(points)
            gaps = np.diff(points[:, 1])
            if float(gaps.max()) > rows * 0.12:
                continue
            # Large jumps describe separate structures, not one observed arc.
            if float(np.abs(np.diff(points[:, 0])).max()) > columns * 0.1:
                continue
            line = np.interp(points[:, 1], points[[0, -1], 1], points[[0, -1], 0])
            deviation = float(np.max(np.abs(points[:, 0] - line)))
            if float(np.ptp(points[:, 0])) < 3:
                continue  # The straight-band detector already handles this case.
            selected = points[np.linspace(0, len(points) - 1, min(17, len(points))).astype(int)]
            raw = (
                selected * [x_scale, y_scale]
                if axis == 0
                else selected[:, ::-1] * [x_scale, y_scale]
            )
            results.append(
                {
                    "endpoints": raw[[0, -1]].tolist(),
                    "polyline_px": raw.tolist(),
                    "normal_px": [side, 0] if axis == 0 else [0, side],
                    "support_fraction": len(points) / 48,
                    "contrast": inner - outer,
                    "source": "curved_border_band" if deviation > 2 else "slanted_border_band",
                    "evidence": "inferred_rim",
                    "prunable": False,
                }
            )
    return results


def _focus_region(gray, boundaries, x_scale, y_scale):
    import cv2
    import numpy as np

    height, width = gray.shape
    available = np.ones_like(gray, dtype=bool)
    yy, xx = np.indices(gray.shape)
    for boundary in boundaries:
        normal = boundary["normal_px"]
        if boundary.get("polyline_px"):
            curve = np.array(boundary["polyline_px"]) / [x_scale, y_scale]
            axis = 0 if normal[0] else 1
            along, across = (yy, xx) if axis == 0 else (xx, yy)
            trace = np.interp(along, curve[:, 1 - axis], curve[:, axis])
            distance = (across - trace) * normal[axis]
            supported = (along >= curve[0, 1 - axis]) & (along <= curve[-1, 1 - axis])
            available &= supported
        else:
            point = np.array(boundary["endpoints"][0]) / [x_scale, y_scale]
            distance = (xx - point[0]) * normal[0] + (yy - point[1]) * normal[1]
        # Exclude the inferred opaque side and a margin on both sides of its edge.
        available &= distance < -max(width, height) * 0.04
    best = None
    for fraction in (0.6, 0.4, 0.25):
        rw, rh = max(8, int(width * fraction)), max(8, int(height * fraction))
        for y in np.linspace(0.05 * height, 0.95 * height - rh, 5).astype(int):
            for x in np.linspace(0.05 * width, 0.95 * width - rw, 5).astype(int):
                region = gray[y : y + rh, x : x + rw]
                if not available[y : y + rh, x : x + rw].all():
                    continue
                clipped = float(np.mean((region < 5) | (region > 250)))
                texture = float(cv2.Laplacian(region, cv2.CV_64F).var())
                if clipped > 0.75 or float(region.std()) < 3 or texture < 3:
                    continue
                score = texture * (1 - clipped) * fraction
                if best is None or score > best[0]:
                    best = (
                        score,
                        {
                            "x": x / width,
                            "y": y / height,
                            "width": rw / width,
                            "height": rh / height,
                        },
                    )
        if best is not None:
            return best[1]
    return None


def analyze_visibility(image_path, observation, *, seed=False):
    """Return image evidence, possible rim lines, and a rectangular focus region.

    `usable` means the image has a usable texture region. It does not establish
    autofocus success, target absence, or that a material is inside the opening.
    Only the starting view has the operator's inside-opening context. Following
    views remain uncertain unless the surrounding coverage supplies more evidence.
    """
    import cv2
    import numpy as np

    gray, x_scale, y_scale = _image(image_path, observation)
    edge_diagnostics = {}
    edge = dark_border(gray, x_scale, y_scale, diagnostics=edge_diagnostics)
    curves = _border_contours(gray, x_scale, y_scale)
    # A curved edge must not also generate a straight chord exclusion.
    boundaries = curves + [
        line
        for line in _bands(gray, x_scale, y_scale)
        if not any(line["normal_px"] == curve["normal_px"] for curve in curves)
    ]
    focus_roi = _focus_region(gray, boundaries, x_scale, y_scale)
    quality = {
        "clipped_fraction": float(np.mean((gray < 5) | (gray > 250))),
        "intensity_std": float(gray.std()),
        "sharpness": float(cv2.Laplacian(gray, cv2.CV_64F).var()),
        "thumbnail_dimensions": [gray.shape[1], gray.shape[0]],
    }
    classification = (
        "rim_candidate" if boundaries else "opening" if seed and focus_roi else "uncertain"
    )
    message = (
        "A possible rim remains uncertain. Overlapping views must support its geometry."
        if boundaries
        else "The operator identified this starting view inside the opening."
        if classification == "opening"
        else "This view does not identify the window boundary."
    )
    if focus_roi is None:
        message = (
            "No clear focus region. Check illumination, glare, focus, and the visible opening."
        )
    return {
        "classification": classification,
        "evidence": "inferred",
        "shape_hint": "circular_or_oval",
        "usable": focus_roi is not None,
        "focus_roi": focus_roi,
        "quality": quality,
        "boundaries": boundaries,
        "edge": edge,
        "edge_diagnostics": edge_diagnostics,
        "message": message,
    }
