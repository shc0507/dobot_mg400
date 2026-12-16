"""Bounded persisted diagnostics for a human-started sample search."""

import copy

from .match_jobs import now

MAX_LOG_ENTRIES = 1000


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
