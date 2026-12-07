"""Bounded persisted diagnostics for a human-started sample search."""

import copy
import math

from orchestrator.transfer_motion import motors

from .match_jobs import now
from .stage_checks import reached

MAX_LOG_ENTRIES = 1000


class PositionContextError(ValueError):
    def __init__(self, details):
        self.details = details
        super().__init__(
            "The stage moved outside this search. Restore its saved position before resuming."
        )


def append_log(run, severity, code, message, *, details=None, phase=None):
    entry = {
        "timestamp": now(),
        "severity": severity,
        "code": code,
        "message": message,
        "phase": phase or run.get("phase"),
        "details": copy.deepcopy(details or {}),
    }
    entries = [*run.get("log", []), entry]
    removed = max(0, len(entries) - MAX_LOG_ENTRIES)
    run["log_dropped"] = run.get("log_dropped", 0) + removed
    run["log"] = entries[-MAX_LOG_ENTRIES:]
    return entry


def arrival_diagnostics(stage, target):
    """Describe X/Y arrival using the native whole-count tolerance rule."""
    if stage.get("fault") or stage.get("locked"):
        raise ValueError("The stage became faulted or locked. Inspect its status.")
    axes = motors(stage)
    rows = {}
    for axis, motor in (("x", "top"), ("y", "bottom")):
        value = axes[motor]
        actual, tolerance = value["position_rotations"], value.get("tolerance")
        if type(tolerance) not in (float, int) or not math.isfinite(tolerance) or tolerance <= 0:
            raise ValueError("The stage has no valid native positioning tolerance.")
        rows[axis] = {
            "target": target[axis],
            "actual": actual,
            "delta": actual - target[axis],
            "tolerance": tolerance,
            "error_counts": abs(round(actual * 4096) - math.floor(target[axis] * 4096 + 0.5)),
            "tolerance_counts": max(round(tolerance * 4096), 1),
            "within_tolerance": reached(value, target[axis]),
        }
    return {
        **{
            key: {axis: row[field] for axis, row in rows.items()}
            for key, field in (
                ("target_rotations", "target"),
                ("actual_rotations", "actual"),
                ("difference_rotations", "delta"),
                ("tolerance_rotations", "tolerance"),
            )
        },
        "axes": rows,
    }
