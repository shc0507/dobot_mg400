"""Local incident ledger for Chip Transfer, independent of the active bench record."""

import csv
import io
import json
import math
import os
import re
import sqlite3
import threading
import unicodedata
from collections import defaultdict
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PIL import Image

_HANDLERS = ("operator", "program", "ai")
_OUTCOMES = ("unresolved", "resolved", "failed", "unknown", "review", "pending")
_STATES = (
    "new",
    "investigating",
    "ai_managed",
    "patch_candidate",
    "patched",
    "regression",
    "closed",
)
_SENSORS = (
    "stage_x_rot",
    "stage_y_rot",
    "insert_rot",
    "arm_x_mm",
    "arm_y_mm",
    "arm_z_mm",
    "arm_r_deg",
    "pressure_hpa",
    "furnace_c",
)
_KEEP_IMAGES = 128
_SCHEMA = """
PRAGMA auto_vacuum = FULL;
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS recovery (singleton INTEGER PRIMARY KEY CHECK(singleton=1), enabled INT);
INSERT OR IGNORE INTO recovery VALUES (1,1);
CREATE TABLE IF NOT EXISTS transfers (
    id TEXT PRIMARY KEY, time TEXT NOT NULL, status TEXT, elapsed_s REAL
);
CREATE TABLE IF NOT EXISTS categories (
    code TEXT PRIMARY KEY, status TEXT DEFAULT 'new', notes TEXT DEFAULT '', patched_at TEXT
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY, run_id TEXT, time TEXT NOT NULL, code TEXT REFERENCES categories,
    message TEXT, direction TEXT, phase TEXT, signer TEXT, selection INT, simulated INT,
    version TEXT, rule_version TEXT, snapshot TEXT, handler TEXT, outcome TEXT
);
CREATE INDEX IF NOT EXISTS incident_time ON incidents(time);
CREATE INDEX IF NOT EXISTS incident_code ON incidents(code,id);
CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY, incident_id INTEGER REFERENCES incidents, time TEXT,
    handler TEXT, action TEXT, solution TEXT, outcome TEXT, tokens INTEGER, cost REAL, detail TEXT
);
CREATE INDEX IF NOT EXISTS step_incident ON steps(incident_id);
CREATE TABLE IF NOT EXISTS images (incident_id INTEGER PRIMARY KEY REFERENCES incidents, jpeg BLOB);
"""


def _now():
    return datetime.now(UTC).isoformat()


def _text(value, limit=500):
    # Keep operator notes, tool diagnostics and model summaries separate from payloads.
    if not isinstance(value, str):
        return ""
    value = re.sub(
        r"""(?ix)\b(?:bearer\s+|gw-|sk-|
        (?:api[_ -]?key|(?:access_|resume_)?token|password|secret|session_id)
        ['"]?\s*[:=]\s*['"]?)[^\s,;]+|\b[0-9a-f]{32,}\b""",
        "[redacted]",
        value,
    )
    return " ".join(value.split())[:limit]


def _valid(handler, outcome):
    if handler not in _HANDLERS or outcome not in _OUTCOMES:
        raise ValueError("Invalid recovery handler or result.")


def _preview(data):
    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as frame:
            if frame.width * frame.height > 16_000_000:
                return None
            frame.thumbnail((768, 576))
            buffer = io.BytesIO()
            frame.convert("RGB").save(buffer, "JPEG", quality=72)
            if buffer.tell() <= 128 * 1024:
                return buffer.getvalue()
    except (Image.DecompressionBombError, OSError, ValueError, TypeError):
        pass  # A bad camera image must not discard the incident.
    return None


class ChipHistory:
    def __init__(self, directory):
        self._lock = threading.RLock()
        self.path = self._memory = None
        if directory is None:
            self._memory = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            root = Path(directory)
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.path = root / "chip-history.sqlite3"
        with self._db() as db:
            if self.path and os.name == "posix":
                self.path.chmod(0o600)
            db.executescript(_SCHEMA)

    @contextmanager
    def _db(self, *, read=False):
        # Disk reports use independent read transactions. A long export must not
        # hold a transfer worker's lock while it is recording a recovery step.
        with self._lock if self._memory is not None else nullcontext():
            db = self._memory or sqlite3.connect(self.path)
            try:
                with db:
                    db.row_factory = sqlite3.Row
                    db.execute("PRAGMA foreign_keys = ON")
                    db.execute("BEGIN" if read else "BEGIN IMMEDIATE")
                    yield db
            finally:
                if db is not self._memory:
                    db.close()

    def enabled(self):
        with self._db(read=True) as db:
            return bool(db.execute("SELECT enabled FROM recovery").fetchone()[0])

    def interrupted(self):
        """Close incomplete operations when the sole Console process starts."""
        with self._db() as db:
            db.execute(
                "UPDATE transfers SET status='unknown' WHERE status IN ('running','stopping')"
            )
            db.execute(
                """INSERT INTO steps(incident_id,time,handler,action,solution,outcome,tokens,detail)
                   SELECT id,?,handler,'restart','Inspect the equipment.','unknown',0,
                   'Console restarted before confirmation.'
                   FROM incidents WHERE outcome='pending'""",
                (_now(),),
            )
            db.execute("UPDATE incidents SET outcome='unknown' WHERE outcome='pending'")

    def set_enabled(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Choose whether to enable agent recovery.")
        with self._db() as db:
            db.execute("UPDATE recovery SET enabled=?", (enabled,))

    def track(self, run):
        """One transfer per run, including any resumed steps."""
        if run.get("direction") not in ("in", "out") or not run.get("id"):
            return
        with self._db() as db:
            db.execute(
                """INSERT INTO transfers VALUES (?,?,?,?) ON CONFLICT(id)
                   DO UPDATE SET status=excluded.status, elapsed_s=excluded.elapsed_s""",
                (run["id"], run.get("started_at") or _now(), run["status"], run.get("elapsed_s")),
            )

    def incident(
        self,
        run,
        *,
        code,
        message,
        snapshot=None,
        image=None,
        handler="operator",
        outcome="unresolved",
    ):
        _valid(handler, outcome)
        code = _text(code, 100) or "UNKNOWN"
        jpeg = _preview(image)
        sensors = {
            k: n
            for k, n in (snapshot or {}).items()
            if k in _SENSORS and type(n) in (int, float) and math.isfinite(n)
        }
        if run.get("chip_at") in ("tray", "trench", "cup", "unknown"):
            sensors["recorded_location"] = run["chip_at"]
        if type(run.get("held")) is bool:
            sensors["held"] = run["held"]
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO categories(code) VALUES (?)", (code,))
            cur = db.execute(
                """INSERT INTO incidents (run_id,time,code,message,direction,phase,signer,selection,
                   simulated,version,rule_version,snapshot,handler,outcome)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    run.get("id"),
                    _now(),
                    code,
                    _text(message),
                    run.get("direction"),
                    _text(run.get("phase"), 80),
                    _text(run.get("signer"), 100) or None,
                    run.get("selection"),
                    bool(run.get("simulated")),
                    _text(run.get("version"), 80),
                    _text(run.get("rule_version"), 80),
                    json.dumps(sensors),
                    handler,
                    outcome,
                ),
            )
            key = cur.lastrowid
            self._classify(db, code, handler, outcome, new=True)
            if jpeg:
                db.execute("INSERT INTO images VALUES (?,?)", (key, jpeg))
                db.execute(
                    """DELETE FROM images WHERE incident_id IN
                       (SELECT incident_id FROM images ORDER BY incident_id DESC
                        LIMIT -1 OFFSET ?)""",
                    (_KEEP_IMAGES,),
                )
            return key

    @staticmethod
    def _classify(db, code, handler, outcome, *, new=False):
        db.execute(
            """UPDATE categories SET status = CASE
                WHEN status='closed' AND ? THEN 'regression'
                WHEN status='patched' AND ? IN ('failed','unknown','review') THEN 'regression'
                WHEN status='new' AND ?='ai' AND ?='resolved' THEN 'ai_managed'
                ELSE status END WHERE code=?""",
            (new, outcome, handler, outcome, code),
        )

    def step(
        self, incident_id, *, handler, action, solution, outcome, tokens=0, cost=None, detail=""
    ):
        _valid(handler, outcome)
        if type(tokens) is not int or not 0 <= tokens < 2**31:
            tokens = None
        if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
            cost = None
        with self._db() as db:
            row = db.execute("SELECT code FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if not row:
                raise ValueError("Unknown incident.")
            db.execute(
                """INSERT INTO steps (incident_id,time,handler,action,solution,outcome,tokens,
                   cost,detail) VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    incident_id,
                    _now(),
                    handler,
                    _text(action, 100),
                    _text(solution),
                    outcome,
                    tokens,
                    cost,
                    _text(detail),
                ),
            )
            db.execute(
                "UPDATE incidents SET handler=?,outcome=? WHERE id=?",
                (handler, outcome, incident_id),
            )
            self._classify(db, row["code"], handler, outcome)

    def update(self, code, status, notes):
        if status not in _STATES or not isinstance(code, str):
            raise ValueError("Unknown patch status or error code.")
        if not isinstance(notes, str) or len(notes) > 1000:
            raise ValueError("Use up to 1000 characters for notes.")
        with self._db() as db:
            cur = db.execute(
                """UPDATE categories SET status=?,notes=?,
                   patched_at=CASE WHEN ?='patched' AND status!='patched'
                   THEN ? ELSE patched_at END WHERE code=?""",
                (status, _text(notes, 1000), status, _now(), code),
            )
            if not cur.rowcount:
                raise ValueError("Unknown error code.")

    def image(self, id):
        with self._db(read=True) as db:
            row = db.execute("SELECT jpeg FROM images WHERE incident_id=?", (id,)).fetchone()
            return row[0] if row else None

    def clear_images(self):
        with self._db() as db:
            return db.execute("DELETE FROM images").rowcount

    def report(self, **filters):
        return self._report(filters, False)

    def _report(self, filters, all_rows):
        days = _number(filters.pop("days", 0), 0, 36500)
        limit = _number(filters.pop("limit", 50), 1, 200)
        offset = _number(filters.pop("offset", 0), 0, 2**31 - 1)
        code, status = filters.pop("code", ""), filters.pop("status", "")
        handler, outcome = filters.pop("handler", ""), filters.pop("outcome", "")
        if all_rows:
            limit, offset = -1, 0
        if (
            filters
            or not isinstance(code, str)
            or len(code) > 100
            or status not in ("", *_STATES)
            or handler not in ("", *_HANDLERS)
            or outcome not in ("", *_OUTCOMES)
        ):
            raise ValueError("Unknown incident filter.")
        start = (datetime.now(UTC).date() - timedelta(days=days - 1)).isoformat() if days else ""
        where = """FROM incidents i JOIN categories c USING(code)
              WHERE time>=? AND (?='' OR i.code=?) AND (?='' OR c.status=?)
              AND (?='' OR handler=?) AND (?='' OR outcome=?)"""
        args = (start, code, code, status, status, handler, handler, outcome, outcome)
        with self._db(read=True) as db:
            summary, daily = _totals(db, start)
            groups = _groups(db, start)
            total = db.execute("SELECT COUNT(*) " + where, args).fetchone()[0]
            incidents = []
            for row in db.execute(
                """SELECT i.*,c.status,c.notes,EXISTS(SELECT 1 FROM images WHERE incident_id=i.id)
                   AS has_image """
                + where
                + " ORDER BY i.id DESC LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ):
                steps = [
                    dict(s)
                    for s in db.execute(
                        """SELECT time,handler,action,solution,outcome,tokens,cost,detail
                       FROM steps WHERE incident_id=? ORDER BY id""",
                        (row["id"],),
                    )
                ]
                incidents.append(
                    {
                        **dict(row),
                        "has_image": bool(row["has_image"]),
                        "steps": steps,
                        "simulated": bool(row["simulated"]),
                        "snapshot": json.loads(row["snapshot"]),
                    }
                )
            return dict(
                summary=summary,
                groups=groups,
                days=daily,
                incidents=incidents,
                total=total,
                limit=limit,
                offset=offset,
            )

    def export(self, fmt, **filters):
        if fmt not in ("csv", "json"):
            raise ValueError("Select CSV or JSON.")
        report = self._report(filters, True)
        if fmt == "json":
            return json.dumps(report, allow_nan=False, ensure_ascii=False).encode()
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
        fields = (
            "id",
            "time",
            "run_id",
            "direction",
            "phase",
            "code",
            "message",
            "signer",
            "selection",
            "simulated",
            "version",
            "rule_version",
            "status",
            "notes",
            "handler",
            "outcome",
            "snapshot",
            "has_image",
        )
        steps = ("time", "handler", "action", "solution", "outcome", "tokens", "cost", "detail")
        writer.writerow([*fields, *("step_" + s for s in steps)])
        for incident in report["incidents"]:
            incident["snapshot"] = json.dumps(incident["snapshot"])
            for step in incident["steps"] or [{}]:
                writer.writerow(
                    [*(_cell(incident[k]) for k in fields), *(_cell(step.get(k)) for k in steps)]
                )
        return stream.getvalue().encode("utf-8-sig")


def _cell(value):
    if isinstance(value, str):
        # Quoting is not sufficient to prevent formulas in spreadsheets.
        if unicodedata.normalize("NFKC", value).lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
    return value


def _number(value, low, high):
    if isinstance(value, str) and len(value) <= 10 and value.isdecimal():
        value = int(value)
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Invalid history range.")
    return value


def _groups(db, start):
    return [
        dict(row)
        for row in db.execute(
            """SELECT c.*,count(*) AS count,sum(i.outcome='resolved') AS resolved,
               max(i.time) AS last_at,i.handler,
               sum(i.time<c.patched_at) AS before_patch,sum(i.time>=c.patched_at) AS after_patch,
               (SELECT s.solution FROM steps s JOIN incidents j ON j.id=s.incident_id
                WHERE j.code=c.code AND j.time>=? AND s.solution!=''
                ORDER BY s.id DESC LIMIT 1) AS solution
               FROM incidents i JOIN categories c USING(code)
               WHERE i.time>=? GROUP BY c.code ORDER BY count DESC,last_at DESC""",
            (start, start),
        )
    ]


def _counts():
    return dict(
        transfers=0,
        completed=0,
        elapsed_s=0,
        incidents=0,
        resolved=0,
        program=0,
        ai=0,
        operator=0,
        tokens=0,
        cost=0,
    )


def _totals(db, start):
    daily = defaultdict(_counts)
    for row in db.execute(
        """SELECT substr(time,1,10) AS date, count(*) AS transfers, sum(status='done') AS completed,
           sum(CASE WHEN status='done' THEN elapsed_s ELSE 0 END) AS elapsed_s
           FROM transfers WHERE time>=? GROUP BY date""",
        (start,),
    ):
        daily[row["date"]].update(row)
    # A pending step and its result are one intervention. Count each handler at
    # most once per incident, even if another handler subsequently takes over.
    for row in db.execute(
        """WITH per_incident AS (
             SELECT i.id,substr(i.time,1,10) AS date,i.outcome,
               max(coalesce(s.handler,i.handler)='ai') AS ai,
               max(coalesce(s.handler,i.handler)='program') AS program,
               max(coalesce(s.handler,i.handler)='operator') AS operator,
               max(s.handler='ai' AND s.tokens IS NULL) AS no_tokens,
               max(s.handler='ai' AND coalesce(s.tokens,1)>0 AND s.cost IS NULL) AS no_cost,
               sum(s.tokens) AS tokens, sum(s.cost) AS cost
             FROM incidents i LEFT JOIN steps s ON s.incident_id=i.id
             WHERE i.time>=? GROUP BY i.id)
           SELECT date, count(*) AS incidents,sum(outcome='resolved') AS resolved,
              sum(ai) AS ai,sum(program) AS program,sum(operator) AS operator,
              CASE WHEN coalesce(max(no_tokens),0)=0 THEN coalesce(sum(tokens),0) END AS tokens,
              CASE WHEN coalesce(max(no_cost),0)=0 THEN coalesce(sum(cost),0) END AS cost
           FROM per_incident GROUP BY date""",
        (start,),
    ):
        daily[row["date"]].update(row)
    summary = _counts()
    for key in summary:
        values = [day[key] for day in daily.values()]
        summary[key] = None if None in values else sum(values)
    for data in [summary, *daily.values()]:
        total = data.pop("elapsed_s")
        data["average_s"] = (
            round(total / data["completed"], 1) if data["completed"] and total is not None else None
        )
    summary.update(
        db.execute(
            """SELECT count(*) AS image_count,coalesce(sum(length(jpeg)),0) AS image_bytes
               FROM images"""
        ).fetchone()
    )
    summary["database_bytes"] = (
        db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
    )
    return summary, [daily[date] for date in sorted(daily)]
