"""Encoder arrival checks for registration, compatible with older Console helpers."""

import math

from orchestrator.transfer_motion import finite


def reached(axis, target):
    """Use the stage's 4096-count target rounding and whole-count tolerance rule."""
    position, tolerance = axis.get("position_rotations"), axis.get("tolerance")
    if not all(finite(value) for value in (position, tolerance, target)) or tolerance <= 0:
        return False
    target_count = math.floor(target * 4096 + 0.5)
    error_counts = abs(round(position * 4096) - target_count)
    return error_counts <= max(round(tolerance * 4096), 1)
