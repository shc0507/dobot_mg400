"""Account usage and activity from the Console host's local calendar."""

import csv
import io
import math
import sqlite3
import unicodedata
from collections import defaultdict
from datetime import date, datetime, time, timedelta

_REQUEST_COLUMNS = (
    "at",
    "user_name",
    "profile_name",
    "model",
    "operation",
    "origin",
    "session_id",
    "status",
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "cost_usd",
    "duration_ms",
    "simulated",
)
_EVENT_COLUMNS = ("at", "actor", "origin", "event", "detail", "session_id")
_DAYS_BACK = {"today": 0, "7d": 6, "30d": 29}


def _start(now: float, period: str) -> float:
    today = date.fromtimestamp(now)
    if period == "all":
        return -math.inf
    if period == "month":
        day = today.replace(day=1)
    elif period in _DAYS_BACK:
        day = today - timedelta(days=_DAYS_BACK[period])
    else:
        raise ValueError("Unknown report period.")
    # A change in daylight saving time can make a calendar day longer or shorter than 24 h.
    return datetime.combine(day, time.min).timestamp()


def _totals(rows: list) -> dict:
    def tokens(field: str) -> int | None:
        values = [row[field] for row in rows]
        return None if None in values else sum(values)

    inputs = tokens("input_tokens")
    outputs = tokens("output_tokens")
    total = None if inputs is None or outputs is None else inputs + outputs
    costs = [row["cost_usd"] for row in rows]
    cost = math.fsum(costs) if costs and None not in costs else None
    return {
        "requests": len(rows),
        "input_tokens": inputs,
        "output_tokens": outputs,
        "total_tokens": total,
        "cost_usd": cost,
        "partial": bool(rows) and (total is None or cost is None),
    }


def summary(db: sqlite3.Connection, now: float, session_id: str | None) -> dict:
    """An unlimited session can start before the current month."""
    today = _start(now, "today")
    month = _start(now, "month")
    rows = db.execute(
        """SELECT at, session_id, input_tokens, output_tokens, cost_usd FROM requests
           WHERE at <= ? AND (at >= ? OR session_id = ?)""",
        (now, month, session_id),
    ).fetchall()
    current = [row for row in rows if session_id is not None and row["session_id"] == session_id]
    return {
        "today": _totals([row for row in rows if row["at"] >= today]),
        "month": _totals([row for row in rows if row["at"] >= month]),
        "current": _totals(current),
    }


def _days(rows: list[dict], start: float, now: float) -> list[dict]:
    """Keep empty days on the chart so adjacent bars are always 1 day apart."""
    if not rows:
        return []
    groups = defaultdict(list)
    for row in rows:
        groups[date.fromtimestamp(row["at"])].append(row)
    first = min(groups) if start == -math.inf else date.fromtimestamp(start)
    last = max(groups) if start == -math.inf else date.fromtimestamp(now)
    days = (first + timedelta(days=i) for i in range((last - first).days + 1))
    return [{"label": day.isoformat(), **_totals(groups[day])} for day in days]


def _groups(rows: list[dict], field: str, name: str | None = None) -> list[dict]:
    groups = defaultdict(list)
    for row in rows:
        groups[row[field]].append(row)

    result = []
    for key, members in groups.items():
        # Keep renamed accounts together, using the newest name visible in this period.
        label = {"label": members[0][name], "group_id": key} if name else {"label": key}
        result.append({**label, **_totals(members)})
    if field != "session_id":
        result.sort(key=lambda group: group["requests"], reverse=True)
    return result


def usage(db: sqlite3.Connection, now: float, period: str) -> dict:
    """Use the identity snapshots recorded when each request began."""
    start = _start(now, period)
    rows = [
        dict(row)
        for row in db.execute(
            """SELECT at, user_id, user_name, profile_id, profile_name, model, operation, origin,
                      session_id, status, input_tokens, output_tokens,
                      input_tokens + output_tokens AS total_tokens,
                      cache_read_tokens, cache_write_tokens, cost_usd, duration_ms, simulated
               FROM requests WHERE at BETWEEN ? AND ? ORDER BY at DESC, rowid DESC""",
            (start, now),
        )
    ]
    result = {
        "totals": _totals(rows),
        "days": _days(rows, start, now),
        "by_user": _groups(rows, "user_id", "user_name"),
        "by_profile": _groups(rows, "profile_id", "profile_name"),
        "by_operation": _groups(rows, "operation"),
        "by_model": _groups(rows, "model"),
        "by_origin": _groups(rows, "origin"),
        "by_session": _groups(rows, "session_id"),
        "requests": rows,
    }
    for row in rows:
        del row["user_id"], row["profile_id"]
        row["simulated"] = bool(row["simulated"])
    return result


def activity(db: sqlite3.Connection, now: float, period: str) -> dict:
    rows = db.execute(
        """SELECT at, actor, origin, event, detail, session_id FROM events
           WHERE at BETWEEN ? AND ? ORDER BY at DESC, id DESC""",
        (_start(now, period), now),
    )
    return {"events": [dict(row) for row in rows]}


def _cell(value):
    if isinstance(value, str):
        # Quoting alone does not stop spreadsheet formulas in user-controlled names.
        normalized = unicodedata.normalize("NFKC", value)
        if normalized.startswith(("\t", "\r", "\n")) or normalized.lstrip().startswith(
            ("=", "+", "-", "@")
        ):
            return "'" + value
    return value


def as_csv(data: dict) -> str:
    """Only export known report fields. Preserve the local UTC offset on each timestamp."""
    if "events" in data:
        rows, fields = data["events"], _EVENT_COLUMNS
    else:
        rows, fields = data["requests"], _REQUEST_COLUMNS
    out = io.StringIO(newline="")
    out.write("\ufeff")
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    writer.writerow(fields)
    for row in rows:
        at = datetime.fromtimestamp(row["at"]).astimezone().isoformat(timespec="milliseconds")
        writer.writerow([at, *(_cell(row.get(key)) for key in fields[1:])])
    return out.getvalue()
