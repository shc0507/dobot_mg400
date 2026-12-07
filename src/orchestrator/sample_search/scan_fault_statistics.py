"""Persistent Sample Search fault counters, separate from immutable run evidence."""

import copy
import json
import threading
from uuid import uuid4

from .match_jobs import now, save


class FaultStatistics:
    def __init__(self, root):
        self.path = root / "fault-statistics.json"
        self.lock = threading.RLock()
        self.value = self.empty()
        if self.path.exists():
            if self.path.is_symlink() or self.path.stat().st_size > 65536:
                raise ValueError("The saved fault statistics file is invalid.")
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if value.get("schema_version") != 1 or not isinstance(value.get("generation"), str):
                raise ValueError("The saved fault statistics format is unsupported.")
            for group in (
                {k: value.get(k) for k in ("total", "recovered", "failed")},
                value.get("by_axis", {}),
                value.get("by_code", {}),
            ):
                if not isinstance(group, dict) or any(
                    type(n) is not int or n < 0 for n in group.values()
                ):
                    raise ValueError("The saved fault statistics counts are invalid.")
            self.value = value

    @staticmethod
    def empty():
        return {
            "schema_version": 1,
            "generation": uuid4().hex,
            "total": 0,
            "recovered": 0,
            "failed": 0,
            "by_axis": {"top": 0, "bottom": 0, "insert": 0},
            "by_code": {},
            "last": None,
            "reset_at": now(),
        }

    def snapshot(self):
        with self.lock:
            return copy.deepcopy(self.value)

    def reset(self):
        with self.lock:
            value = self.empty()
            save(self.path, value)
            self.value = value

    def record(self, incident):
        with self.lock:
            value = copy.deepcopy(self.value)
            incident["statistics_generation"] = value["generation"]
            value["total"] += 1
            for field, key in (("by_axis", incident["motor"]), ("by_code", incident["code"])):
                value[field][key] = value[field].get(key, 0) + 1
            value["last"] = copy.deepcopy(incident)
            save(self.path, value)
            self.value = value

    def finish(self, incident, outcome):
        with self.lock:
            if incident.get("statistics_generation") != self.value["generation"]:
                return  # Reset excludes incidents already in progress; audit is retained.
            value = copy.deepcopy(self.value)
            value[outcome] += 1
            value["last"] = copy.deepcopy(incident)
            save(self.path, value)
            self.value = value
