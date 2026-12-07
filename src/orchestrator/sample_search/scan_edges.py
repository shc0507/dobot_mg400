"""Image evidence for a broad darker region connected to the frame border.

This detector does not identify materials or physical clearance. A chip edge,
holder, or window rim can produce the same evidence. Geometry is limited to
the observed frame; callers must not extend it into an unobserved boundary.
"""


def _band_contrast(smooth, region, radius):
    """Compare equal-width bands next to the observed threshold interface."""
    import cv2
    import numpy as np

    kernel = np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)
    dark = region & (cv2.dilate((~region).astype(np.uint8), kernel) > 0)
    light = ~region & (cv2.dilate(region.astype(np.uint8), kernel) > 0)
    if not dark.any() or not light.any():
        return None
    return float(np.median(smooth[light]) - np.median(smooth[dark]))


def dark_border(gray, x_scale=1.0, y_scale=1.0):
    """Return inferred exterior evidence independently of focus/texture quality.

    The caller supplies a bounded grayscale thumbnail. Contrast is relative to
    the brighter portion of this image, so the darker region need not be black.
    """
    import cv2
    import numpy as np

    height, width = gray.shape
    smooth = cv2.GaussianBlur(gray, (7, 7), 0)
    _, dark = cv2.threshold(smooth, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    candidates = []
    for label in range(1, count):
        fraction = float(stats[label, cv2.CC_STAT_AREA] / gray.size)
        if not 0.10 <= fraction <= 0.88:
            continue
        region = labels == label
        contact = {
            "left": float(region[:, :2].any(axis=1).mean()),
            "right": float(region[:, -2:].any(axis=1).mean()),
            "top": float(region[:2].any(axis=0).mean()),
            "bottom": float(region[-2:].any(axis=0).mean()),
        }
        sides = [side for side, support in contact.items() if support >= 0.55]
        if not sides:
            continue
        lower, upper = float(np.median(smooth[region])), float(np.median(smooth[~region]))
        contrast = upper - lower
        if contrast < 25 or contrast / max(upper, 1) < 0.12:
            continue
        radius = max(3, round(min(width, height) * 0.015))
        interior = (~region).astype(np.uint8)
        local_contrast = _band_contrast(smooth, region, radius)
        if local_contrast is None:
            continue
        transition = None
        if local_contrast < max(10, contrast * 0.3):
            # Defocus can spread a real edge beyond the narrow band. Accept
            # that case only when most of the image's dark/light separation
            # occurs within this bounded wider neighborhood. A broad lighting
            # gradient has insufficient concentrated contrast at this scale.
            wide_radius = max(radius + 1, round(min(width, height) * 0.08))
            wide_contrast = _band_contrast(smooth, region, wide_radius)
            if (
                local_contrast < max(5, contrast * 0.08)
                or wide_contrast is None
                or wide_contrast < max(25, contrast * 0.60)
            ):
                continue
            transition = {
                "method": "bounded_multiscale_contrast",
                "radius_thumbnail_px": wide_radius,
                "radius_raw_px": [wide_radius * x_scale, wide_radius * y_scale],
                "contrast": wide_contrast,
                "fraction_of_global_contrast": wide_contrast / contrast,
            }
        seam = region & (cv2.dilate(interior, np.ones((3, 3), np.uint8)) > 0)
        points = np.column_stack(np.where(seam)[::-1]).astype(float)
        if len(points) < min(width, height) * 0.4:
            continue
        span = np.ptp(points, axis=0) / [width, height]
        if float(span.max()) < 0.55:
            continue
        dark_center = np.array([np.mean(np.where(region)[1]), np.mean(np.where(region)[0])])
        light_center = np.array([np.mean(np.where(~region)[1]), np.mean(np.where(~region)[0])])
        direction = (dark_center - light_center) * [x_scale, y_scale]
        length = float(np.linalg.norm(direction))
        if length < min(width * x_scale, height * y_scale) * 0.1:
            continue  # A surrounding ring has no reliable single outward direction.
        normal = direction / length
        # Keep only observed interface points, sampled along its principal direction.
        centered = points - points.mean(axis=0)
        _, _, vectors = np.linalg.svd(centered, full_matrices=False)
        order = np.argsort(centered @ vectors[0])
        sampled = points[order[np.linspace(0, len(points) - 1, min(25, len(points))).astype(int)]]
        candidates.append(
            {
                "detected": True,
                "normal_px": normal.tolist(),
                "dark_fraction": fraction,
                "contrast": contrast,
                "local_contrast": local_contrast,
                **({"transition": transition} if transition is not None else {}),
                "border_sides": sides,
                "border_support": contact,
                "boundary_px": (sampled * [x_scale, y_scale]).tolist(),
                "source": "border_connected_dark_region",
                "evidence": "inferred_exterior",
                "prunable": False,
            }
        )
    return max(candidates, key=lambda item: item["dark_fraction"], default=None)
