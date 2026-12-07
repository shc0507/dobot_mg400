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


def _transition(smooth, region, radius, contrast, local_contrast, details):
    """Find a bounded contrast neighborhood, not a whole-frame brightness slope."""
    # Band medians are quantized in this 8-bit thumbnail. Allow at most one
    # gray level at the relative floor; the absolute floor stays unchanged.
    details["nominal_required_local_contrast"] = max(5, contrast * 0.08)
    details["required_local_contrast"] = max(5, contrast * 0.08 - 1)
    details["local_quantization_allowance"] = (
        details["nominal_required_local_contrast"] - details["required_local_contrast"]
    )
    details["required_wide_contrast"] = max(25, contrast * 0.60)
    details["scales"] = []
    if local_contrast < details["required_local_contrast"]:
        details["reason"] = "local_contrast_too_low"
        return None
    for fraction in (0.08, 0.12, 0.16):
        wide_radius = max(radius + 1, round(min(smooth.shape) * fraction))
        wide_contrast = _band_contrast(smooth, region, wide_radius)
        accepted = wide_contrast is not None and wide_contrast >= details["required_wide_contrast"]
        evidence = {
            "radius_thumbnail_px": wide_radius,
            "contrast": wide_contrast,
            "fraction_of_global_contrast": None
            if wide_contrast is None
            else wide_contrast / contrast,
            "accepted": accepted,
        }
        details["scales"].append(evidence)
        if accepted:
            return evidence
    details["reason"] = "diffuse_transition"
    return None


def dark_border(gray, x_scale=1.0, y_scale=1.0, *, diagnostics=None):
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
    diagnostics = diagnostics if diagnostics is not None else {}
    diagnostics.update(
        method="border_connected_dark_region",
        components=count - 1,
        detected=False,
        candidates=[],
        rejected_component_sizes=0,
    )
    candidates = []
    for label in range(1, count):
        fraction = float(stats[label, cv2.CC_STAT_AREA] / gray.size)
        if not 0.10 <= fraction <= 0.88:
            diagnostics["rejected_component_sizes"] += 1
            continue
        details = {"component": label, "dark_fraction": fraction, "status": "rejected"}
        diagnostics["candidates"].append(details)
        region = labels == label
        contact = {
            "left": float(region[:, :2].any(axis=1).mean()),
            "right": float(region[:, -2:].any(axis=1).mean()),
            "top": float(region[:2].any(axis=0).mean()),
            "bottom": float(region[-2:].any(axis=0).mean()),
        }
        sides = [side for side, support in contact.items() if support >= 0.55]
        details["border_support"] = contact
        if not sides:
            details["reason"] = "insufficient_border_contact"
            continue
        lower, upper = float(np.median(smooth[region])), float(np.median(smooth[~region]))
        contrast = upper - lower
        details.update(contrast=contrast, relative_contrast=contrast / max(upper, 1))
        if contrast < 25 or contrast / max(upper, 1) < 0.12:
            details["reason"] = "contrast_too_low"
            continue
        radius = max(3, round(min(width, height) * 0.015))
        interior = (~region).astype(np.uint8)
        local_contrast = _band_contrast(smooth, region, radius)
        details.update(local_contrast=local_contrast, local_radius_thumbnail_px=radius)
        if local_contrast is None:
            details["reason"] = "interface_unavailable"
            continue
        transition = None
        if local_contrast < max(10, contrast * 0.3):
            # Defocus can spread a real border beyond the first neighborhood.
            # Keep the narrow contrast floor and require most dark/light
            # separation inside one of three bounded wider neighborhoods.
            evidence = _transition(smooth, region, radius, contrast, local_contrast, details)
            if evidence is None:
                continue
            wide_radius = evidence["radius_thumbnail_px"]
            transition = {
                "method": "bounded_multiscale_contrast",
                "radius_thumbnail_px": wide_radius,
                "radius_raw_px": [wide_radius * x_scale, wide_radius * y_scale],
                "contrast": evidence["contrast"],
                "fraction_of_global_contrast": evidence["fraction_of_global_contrast"],
            }
        seam = region & (cv2.dilate(interior, np.ones((3, 3), np.uint8)) > 0)
        points = np.column_stack(np.where(seam)[::-1]).astype(float)
        if len(points) < min(width, height) * 0.4:
            details["reason"] = "interface_too_short"
            continue
        span = np.ptp(points, axis=0) / [width, height]
        if float(span.max()) < 0.55:
            details["reason"] = "interface_span_too_short"
            continue
        dark_center = np.array([np.mean(np.where(region)[1]), np.mean(np.where(region)[0])])
        light_center = np.array([np.mean(np.where(~region)[1]), np.mean(np.where(~region)[0])])
        direction = (dark_center - light_center) * [x_scale, y_scale]
        length = float(np.linalg.norm(direction))
        if length < min(width * x_scale, height * y_scale) * 0.1:
            details["reason"] = "outward_direction_ambiguous"
            continue  # A surrounding ring has no reliable single outward direction.
        normal = direction / length
        # Keep only observed interface points, sampled along its principal direction.
        centered = points - points.mean(axis=0)
        _, _, vectors = np.linalg.svd(centered, full_matrices=False)
        order = np.argsort(centered @ vectors[0])
        sampled = points[order[np.linspace(0, len(points) - 1, min(25, len(points))).astype(int)]]
        details.update(status="accepted", normal_px=normal.tolist())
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
    selected = max(candidates, key=lambda item: item["dark_fraction"], default=None)
    diagnostics["detected"] = selected is not None
    return selected
