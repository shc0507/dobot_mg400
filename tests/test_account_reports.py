import csv
import io
import sqlite3
from datetime import datetime

import pytest

from orchestrator.account import reports
from orchestrator.account.store import SCHEMA

NOW = datetime(2026, 3, 12, 12).timestamp()


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    try:
        yield conn
    finally:
        conn.close()


def _request(db, at=NOW, **changes):
    values = {
        "at": at,
        "session_id": "long",
        "user_id": "u1",
        "user_name": "Mark",
        "profile_id": "p1",
        "profile_name": "Lab",
        "model": "anthropic/claude-opus-5-5",
        "operation": "test",
        "origin": "8082",
        "status": "ok",
        "input_tokens": 10,
        "output_tokens": 2,
        "cache_read_tokens": 4,
        "cache_write_tokens": 2,
        "cost_usd": 0.02,
        "duration_ms": 1500,
        "simulated": 0,
        **changes,
    }
    db.execute(
        """INSERT INTO requests (
               id, at, session_id, user_id, user_name, profile_id, profile_name, model, operation,
               origin, status, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
               cost_usd, duration_ms, simulated
           ) VALUES (
               hex(randomblob(16)), :at, :session_id, :user_id, :user_name, :profile_id,
               :profile_name, :model, :operation, :origin, :status, :input_tokens, :output_tokens,
               :cache_read_tokens, :cache_write_tokens, :cost_usd, :duration_ms, :simulated
           )""",
        values,
    )


def _event(db, at, detail):
    db.execute(
        """INSERT INTO events (at, actor, origin, event, detail, session_id)
           VALUES (?, 'Mark', '8082', 'enabled', ?, 'long')""",
        (at, detail),
    )


def _csv(data):
    text = reports.as_csv(data)
    assert text.startswith("\ufeff")
    return list(csv.DictReader(io.StringIO(text[1:])))


@pytest.mark.parametrize(
    ("period", "first"),
    [("today", (3, 12)), ("7d", (3, 6)), ("30d", (2, 11)), ("month", (3, 1))],
)
def test_periods_use_host_calendar_midnight_and_ignore_future_rows(db, period, first):
    start = datetime(2026, *first).timestamp()
    for stamp in (start - 0.1, start, NOW, NOW + 0.1):
        _request(db, stamp)
        _event(db, stamp, "enabled")
    assert [row["at"] for row in reports.usage(db, NOW, period)["requests"]] == [NOW, start]
    assert [row["at"] for row in reports.activity(db, NOW, period)["events"]] == [NOW, start]
    assert reports.usage(db, NOW, "all")["totals"]["requests"] == 3
    assert len(reports.activity(db, NOW, "all")["events"]) == 3


@pytest.mark.parametrize("report", [reports.usage, reports.activity])
def test_unknown_period_is_rejected(db, report):
    with pytest.raises(ValueError):
        report(db, NOW, "last-year")


def test_summary_keeps_session_usage_across_months_and_excludes_other_sessions(db):
    _request(db, datetime(2026, 2, 1).timestamp())
    _request(db, datetime(2026, 3, 1).timestamp(), session_id="other", origin="8080")
    _request(db)
    totals = reports.summary(db, NOW, "long")
    assert totals["today"] == reports.usage(db, NOW, "today")["totals"]
    assert totals["month"] == reports.usage(db, NOW, "month")["totals"]
    assert totals["current"] == {
        "requests": 2,
        "input_tokens": 20,
        "output_tokens": 4,
        "total_tokens": 24,
        "cost_usd": 0.04,
        "partial": False,
    }
    assert reports.summary(db, NOW, None)["current"] == {
        "requests": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "cost_usd": None,
        "partial": False,
    }


def test_grouping_preserves_history_and_does_not_merge_distinct_ids(db):
    _request(db, datetime(2026, 3, 1).timestamp(), user_name="Old name", profile_name="Old key")
    _request(db, NOW - 1, user_id="u2", profile_id="p2", origin="8080", session_id="another")
    _request(db, operation="chat")
    data = reports.usage(db, NOW, "month")
    assert [day["label"] for day in data["days"]] == [f"2026-03-{i:02d}" for i in range(1, 13)]
    assert [day["total_tokens"] for day in data["days"]] == [12, *([0] * 10), 24]
    assert [user["requests"] for user in data["by_user"]] == [2, 1]
    assert data["by_user"][0]["label"] == "Mark"
    assert [p["requests"] for p in data["by_profile"]] == [2, 1]
    assert data["by_profile"][0]["label"] == "Lab"
    assert data["by_session"][0]["label"] == "long"
    assert data["by_model"][0]["total_tokens"] == 36
    assert data["by_origin"][0]["label"] == "8082"
    assert data["by_operation"][0]["label"] == "test"
    assert [row["user_name"] for row in data["requests"]] == ["Mark", "Mark", "Old name"]
    assert data["requests"][-1]["profile_name"] == "Old key"
    assert data["requests"][0]["simulated"] is False


def test_missing_usage_never_becomes_measured_zero(db):
    _request(db, NOW - 1, cost_usd=0)
    assert reports.usage(db, NOW, "all")["totals"]["cost_usd"] == 0
    _request(db, status="running", output_tokens=None, duration_ms=None, cost_usd=None)
    data = reports.usage(db, NOW, "today")
    assert data["requests"][0]["total_tokens"] is None
    assert data["totals"] == {
        "requests": 2,
        "input_tokens": 20,
        "output_tokens": None,
        "total_tokens": None,
        "cost_usd": None,
        "partial": True,
    }
    assert data["totals"] == reports.summary(db, NOW, "long")["current"]
    assert data["by_session"][0]["partial"] is True


def test_csv_marks_simulation_preserves_unicode_and_excludes_unlisted_fields(db):
    _request(db, user_name="李", profile_name="  =A1", simulated=1, cost_usd=None)
    data = reports.usage(db, NOW, "today")
    data["requests"][0]["secret"] = "never export"
    assert data["totals"]["total_tokens"] == 12
    assert data["totals"]["cost_usd"] is None
    (row,) = _csv(data)
    assert row["simulated"] == "True"
    assert row["user_name"] == "李"
    assert row["profile_name"] == "'  =A1"
    assert row["cost_usd"] == ""
    assert row["cache_read_tokens"] == "4"
    assert "secret" not in row
    assert datetime.fromisoformat(row["at"]).timestamp() == NOW


def test_activity_order_and_csv_formula_protection(db):
    values = ["=A1", "+1", "-2", "@A1", "＝A1", "\ttab", "\nline", "  @A1"]
    for text in values:
        _event(db, NOW, text)
    _event(db, NOW, 'quoted, "detail"\ncontinued')
    data = reports.activity(db, NOW, "all")
    head, *rows = _csv(data)
    assert head["detail"] == 'quoted, "detail"\ncontinued'
    assert [row["detail"] for row in rows] == ["'" + value for value in reversed(values)]
    assert data["events"][-1]["detail"] == "=A1"
    assert _csv(reports.usage(db, NOW, "all")) == []
