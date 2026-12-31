"""Bounded, image-only target matching in original raw pixel coordinates."""

import math

import cv2
import numpy as np

from .match_confidence import (
    CONFIDENCE_VERSION,
    DEFAULT_CONFIDENCE_THRESHOLD,
    score_candidate,
)
from .match_confidence import (
    confidence_threshold as validate_confidence_threshold,
)

ALGORITHM = "sift-ratio-ransac-similarity-v3"
MAX_INPUT_PIXELS = 48_000_000
MAX_WORK_PIXELS = 1_200_000
MAX_WORK_EDGE = 1400
MAX_FEATURES = 3000
MAX_CANDIDATES = 4
MAX_CORRESPONDENCES = 48
MAX_FITS = 8
MIN_INLIERS = 8
RATIO_THRESHOLD = 0.74


def _image(value, name):
    if (
        not isinstance(value, np.ndarray)
        or value.dtype != np.uint8
        or value.ndim != 3
        or value.shape[2] != 3
        or min(value.shape[:2]) < 8
        or value.shape[0] * value.shape[1] > MAX_INPUT_PIXELS
    ):
        raise ValueError(
            f"{name} must be an 8-bit BGR image, at least 8 pixels per side, "
            "with at most 48000000 pixels."
        )
    return value.shape[1], value.shape[0]


def _numbers(value, count, name):
    if (
        not isinstance(value, (list, tuple, np.ndarray))
        or (isinstance(value, np.ndarray) and value.ndim != 1)
        or len(value) != count
        or any(isinstance(item, (bool, np.bool_)) for item in value)
    ):
        raise ValueError(f"{name} must contain {count} finite pixel coordinates.")
    try:
        result = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{name} must contain {count} finite pixel coordinates.") from None
    if result.shape != (count,) or not np.isfinite(result).all():
        raise ValueError(f"{name} must contain {count} finite pixel coordinates.")
    return result


def _rectangle(value, dimensions, name):
    rect = _numbers(value, 4, name)
    x, y, width, height = rect
    if (
        min(x, y) < 0
        or min(width, height) <= 0
        or x + width > dimensions[0]
        or y + height > dimensions[1]
    ):
        raise ValueError(f"{name} must be a positive-size rectangle inside the reference image.")
    return rect


def _inside(points, rect):
    return np.all((points >= rect[:2]) & (points < rect[:2] + rect[2:]), axis=-1)


def _features(image, roi, exclusions):
    x, y = np.floor(roi[:2]).astype(int)
    right, bottom = np.ceil(roi[:2] + roi[2:]).astype(int)
    crop = image[y:bottom, x:right]
    height, width = crop.shape[:2]
    factor = min(
        1.0, MAX_WORK_EDGE / max(width, height), math.sqrt(MAX_WORK_PIXELS / (width * height))
    )
    size = max(1, int(width * factor)), max(1, int(height * factor))
    factors = np.asarray(size, dtype=float) / (width, height)
    if min(size) < 8:
        return np.empty((0, 2)), None, factors, size
    # Resize before grayscale conversion so large camera frames need no full-size copy.
    small = cv2.resize(crop, size, interpolation=cv2.INTER_AREA) if factor < 1 else crop
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    yy, xx = np.indices(gray.shape, dtype=np.float32)
    coordinates = np.stack(
        ((xx + 0.5) / factors[0] - 0.5 + x, (yy + 0.5) / factors[1] - 0.5 + y), axis=-1
    )
    allowed = _inside(coordinates, roi)
    for exclusion in exclusions:
        allowed &= ~_inside(coordinates, exclusion)
    mask = allowed.astype(np.uint8) * 255
    keypoints, descriptors = cv2.SIFT_create(nfeatures=MAX_FEATURES).detectAndCompute(gray, mask)
    if not keypoints or descriptors is None:
        return np.empty((0, 2)), None, factors, size
    # SIFT can return more than nfeatures when responses tie at its cutoff.
    selected = sorted(range(len(keypoints)), key=lambda i: -keypoints[i].response)[:MAX_FEATURES]
    points = (np.asarray([keypoints[i].pt for i in selected]) + 0.5) / factors - 0.5 + (x, y)
    keep = _inside(points, roi)
    for exclusion in exclusions:
        keep &= ~_inside(points, exclusion)
    return points[keep], descriptors[selected][keep], factors, size


def _transform(points, matrix):
    return np.asarray(points) @ matrix[:, :2].T + matrix[:, 2]


def _unique_pairs(reference, test, pairs, ref_factors, test_factors):
    """Do not count multiple SIFT orientations at one location as independent evidence."""
    seen = set()
    clean = []
    for match in sorted(pairs, key=lambda item: item.distance):
        ref = tuple(np.rint(reference[match.trainIdx] * ref_factors / 2).astype(int))
        target = tuple(np.rint(test[match.queryIdx] * test_factors / 2).astype(int))
        if (ref, target) not in seen:
            seen.add((ref, target))
            clean.append(match)
    return clean


def _candidate(source, target, matrix, inliers, roi, anchor, dimensions, threshold):
    source_inliers, target_inliers = source[inliers], target[inliers]
    # Each fit must have independent points spread over the target in both axes.
    _, unique = np.unique(np.round(source_inliers, 3), axis=0, return_index=True)
    source_inliers, target_inliers = source_inliers[unique], target_inliers[unique]
    _, unique = np.unique(np.round(target_inliers, 3), axis=0, return_index=True)
    source_inliers, target_inliers = source_inliers[unique], target_inliers[unique]
    count = len(source_inliers)
    if count < MIN_INLIERS:
        return None
    hull = cv2.convexHull(source_inliers.astype(np.float32))
    coverage = cv2.contourArea(hull) / (roi[2] * roi[3])
    spread = np.ptp(source_inliers, axis=0) / roi[2:]
    singular = np.linalg.svd(source_inliers - source_inliers.mean(axis=0), compute_uv=False)
    if coverage < 0.08 or min(spread) < 0.25 or singular[-1] < singular[0] * 0.08:
        return None
    scale = float(np.hypot(matrix[0, 0], matrix[1, 0]))
    if not 0.25 <= scale <= 4.0:
        return None
    mapped_anchor = _transform(anchor, matrix)
    if not np.all((mapped_anchor >= 0) & (mapped_anchor < dimensions)):
        return None
    x, y, width, height = roi
    corners = np.array([[x, y], [x + width, y], [x + width, y + height], [x, y + height]])
    polygon = _transform(corners, matrix)
    # Count matches inside this candidate, so another copy does not lower this ratio.
    inverse = cv2.invertAffineTransform(matrix)
    local = _inside(_transform(target, inverse), roi)
    matches = max(count, int(local.sum()))
    residual = float(
        np.sqrt(np.mean(np.sum((_transform(source_inliers, matrix) - target_inliers) ** 2, axis=1)))
    )
    if not math.isfinite(residual) or residual > threshold:
        return None
    indexes = np.linspace(0, count - 1, min(count, MAX_CORRESPONDENCES), dtype=int)
    candidate = {
        "anchor": mapped_anchor.tolist(),
        "polygon": polygon.tolist(),
        # Positive angles turn clockwise in image coordinates (Y points down).
        "rotation_deg": math.degrees(math.atan2(matrix[1, 0], matrix[0, 0])),
        "scale": scale,
        "inliers": count,
        "matches": matches,
        "inlier_ratio": count / matches,
        "residual_px": residual,
        "reference_coverage": float(coverage),
        "reference_spread": spread.tolist(),
        "reference_shape_ratio": float(singular[-1] / singular[0]),
        "reprojection_threshold_px": threshold,
        "correspondences": [
            {"reference": source_inliers[i].tolist(), "test": target_inliers[i].tolist()}
            for i in indexes
        ],
    }
    candidate.update(score_candidate(candidate))
    return candidate


def _fit_candidates(source, target, roi, anchor, dimensions, threshold):
    remaining = np.ones(len(source), dtype=bool)
    candidates = []
    attempts = 0
    for _ in range(MAX_FITS):
        if remaining.sum() < MIN_INLIERS or len(candidates) >= MAX_CANDIDATES:
            break
        attempts += 1
        matrix, mask = cv2.estimateAffinePartial2D(
            source[remaining],
            target[remaining],
            method=cv2.RANSAC,
            ransacReprojThreshold=threshold,
            maxIters=2500,
            confidence=0.995,
            refineIters=10,
        )
        if matrix is None or mask is None or not np.isfinite(matrix).all():
            break
        # Re-evaluate the refined matrix; RANSAC's mask predates its refinement.
        errors = np.linalg.norm(_transform(source, matrix) - target, axis=1)
        inliers = remaining & (errors <= threshold)
        if inliers.sum() < MIN_INLIERS:
            break
        candidate = _candidate(source, target, matrix, inliers, roi, anchor, dimensions, threshold)
        remaining &= errors > threshold * 1.5
        if candidate is None:
            continue
        # A second fit of the same transform is not an alternative location.
        if any(
            np.sqrt(
                np.mean(
                    np.sum((np.asarray(existing["polygon"]) - candidate["polygon"]) ** 2, axis=1)
                )
            )
            < threshold * 3
            for existing in candidates
        ):
            continue
        candidates.append(candidate)
    candidates.sort(
        key=lambda item: (-item["confidence_score"], -item["inliers"], item["residual_px"])
    )
    return candidates, attempts, bool(remaining.sum() >= MIN_INLIERS and attempts >= MAX_FITS)


def _flip_points(points, width):
    """Reflect pixel-center X coordinates about the vertical image axis."""
    points = np.array(points, dtype=float)
    points[..., 0] = width - 1 - points[..., 0]
    return points


def _flip_rectangle(rect, width):
    """Reflect [left, top, width, height]. Keep exclusive right and bottom edges."""
    return np.array([width - rect[0] - rect[2], rect[1], rect[2], rect[3]])


def _match_view(reference, features, dimensions, *, anchor, roi, exclusions, threshold):
    """Fit one reference orientation to the already extracted test features."""
    ref_points, ref_descriptors, ref_factors, ref_size = _features(reference, roi, exclusions)
    test_points, test_descriptors, test_factors, test_size = features
    diagnostics = {
        "reference_features": len(ref_points),
        "test_features": len(test_points),
        "reference_work_size": list(ref_size),
        "test_work_size": list(test_size),
        "ratio_threshold": RATIO_THRESHOLD,
        "ratio_matches": 0,
        "fit_attempts": 0,
        "candidate_limit": MAX_CANDIDATES,
        "search_limited": False,
    }
    result = {
        "status": "no_match",
        "message": "No image candidate passed the geometric checks.",
        "candidates": [],
        "diagnostics": diagnostics,
    }
    if min(len(ref_points), len(test_points)) < MIN_INLIERS:
        result["message"] = "Too few distinct image features. Select a larger textured region."
        return result
    # Query test→reference: two test copies can each match the same reference feature.
    nearest = cv2.BFMatcher(cv2.NORM_L2).knnMatch(test_descriptors, ref_descriptors, k=2)
    pairs = [
        pair[0]
        for pair in nearest
        if len(pair) == 2 and pair[0].distance < RATIO_THRESHOLD * pair[1].distance
    ]
    pairs = _unique_pairs(ref_points, test_points, pairs, ref_factors, test_factors)
    diagnostics["ratio_matches"] = len(pairs)
    if len(pairs) < MIN_INLIERS:
        result["message"] = "Too few distinctive feature matches for a geometric check."
        return result
    source = np.asarray([ref_points[match.trainIdx] for match in pairs])
    target = np.asarray([test_points[match.queryIdx] for match in pairs])
    limit = 3.0 / min(test_factors)
    diagnostics["ransac_threshold_px"] = limit
    candidates, attempts, limited = _fit_candidates(source, target, roi, anchor, dimensions, limit)
    diagnostics.update(
        fit_attempts=attempts, search_limited=limited or len(candidates) >= MAX_CANDIDATES
    )
    result["candidates"] = candidates
    for candidate in candidates:
        candidate["accepted"] = candidate["confidence_score"] >= threshold
    accepted = sum(candidate["accepted"] for candidate in candidates)
    if accepted > 1 or (accepted and diagnostics["search_limited"]):
        result.update(
            status="ambiguous",
            message="Multiple or unresolved image candidates remain. Inspect the overlays.",
        )
    elif accepted:
        result.update(
            status="matched",
            message="One image candidate reached the confidence threshold. Inspect the overlay.",
        )
    elif candidates:
        result.update(
            status="low_confidence",
            message="Image candidates were found, but none reached the confidence threshold.",
        )
    return result


def _evidence(result):
    """Rank an orientation by its best candidate. Support separates saturated scores."""
    best = result["candidates"][0] if result["candidates"] else None
    return (best["accepted"], best["inliers"], best["confidence_score"]) if best else (False, 0, 0)


def match_images(
    reference,
    test,
    *,
    anchor,
    roi,
    exclusions=None,
    confidence_threshold=DEFAULT_CONFIDENCE_THRESHOLD,
):
    """Find image candidates without equipment access or physical identity claims.

    ``anchor``, ``roi`` and ``exclusions`` use full reference-image pixels. Rectangles
    are [left, top, width, height], with exclusive right and bottom edges. Returned
    coordinates and residuals use original image pixels, including after resizing.
    Invalid inputs raise ValueError. A result reports geometric evidence, not a
    probability or proof that the pictured object is the same physical sample.
    Confidence is a geometric quality score from 0 to 100. The threshold changes
    acceptance only. It does not alter the image features, fits, or score.

    Another microscope can show the same sample as a mirror image. A rotation cannot
    undo that, so the reference is compared as saved and mirrored. All candidates come
    from the orientation with the stronger evidence. ``mirrored`` names it, and
    correspondences keep the pixels of the saved reference.
    """
    confidence_threshold = validate_confidence_threshold(confidence_threshold)
    reference_dimensions = _image(reference, "Reference")
    test_dimensions = _image(test, "Test")
    roi = _rectangle(roi, reference_dimensions, "ROI")
    anchor = _numbers(anchor, 2, "Anchor")
    if exclusions is None:
        exclusions = []
    if not isinstance(exclusions, (list, tuple)) or len(exclusions) > 32:
        raise ValueError("Use at most 32 exclusion rectangles.")
    exclusions = [_rectangle(rect, reference_dimensions, "Exclusion") for rect in exclusions]
    if not _inside(anchor, roi) or any(_inside(anchor, rect) for rect in exclusions):
        raise ValueError("Anchor must be inside the ROI and outside every exclusion.")
    test_roi = np.asarray([0, 0, *test_dimensions], dtype=float)
    features = _features(test, test_roi, [])
    options = {"threshold": confidence_threshold}
    result = _match_view(
        reference,
        features,
        test_dimensions,
        anchor=anchor,
        roi=roi,
        exclusions=exclusions,
        **options,
    )
    width = reference_dimensions[0]
    mirrored = _match_view(
        cv2.flip(reference, 1),
        features,
        test_dimensions,
        anchor=_flip_points(anchor, width),
        roi=_flip_rectangle(roi, width),
        exclusions=[_flip_rectangle(rect, width) for rect in exclusions],
        **options,
    )
    use_mirror = _evidence(mirrored) > _evidence(result)
    if use_mirror:
        result = mirrored
        for candidate in result["candidates"]:
            for pair in candidate["correspondences"]:
                pair["reference"] = _flip_points(pair["reference"], width).tolist()
    for candidate in result["candidates"]:
        candidate["mirrored"] = use_mirror
    return {
        **result,
        "mirrored": use_mirror,
        "algorithm": ALGORITHM,
        "confidence_threshold": confidence_threshold,
        "confidence_version": CONFIDENCE_VERSION,
    }
