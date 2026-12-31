import csv
import io
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from orchestrator import chip_history
from orchestrator.chip_history import ChipHistory

RUN = {
    "id": "transfer-1",
    "direction": "out",
    "phase": "recover",
    "status": "stopped",
    "selection": 3,
    "signer": "Mark",
    "simulated": True,
    "version": "bench-1",
    "rule_version": "1",
    "elapsed_s": 12.4,
}


def incident(db, code="CAMERA_VIEW", **kwargs):
    return db.incident(RUN, code=code, message="View obstructed.", **kwargs)


def step(db, key, **kwargs):
    db.step(
        key,
        handler="ai",
        action="recheck",
        solution="Read a fresh camera frame.",
        **kwargs,
    )


def test_file_persists_settings_and_recovery_evidence_across_restart(tmp_path):
    log = ChipHistory(tmp_path)
    assert log.enabled()
    log.set_enabled(False)
    log.track(RUN)
    key = incident(log, handler="program", snapshot={"stage_y_rot": 0.5989, "arm_z_mm": None})
    log.step(
        key, handler="program", action="inspect", solution="Get the camera view.", outcome="failed"
    )
    step(log, key, outcome="pending", tokens=100, cost=0.015)
    step(log, key, outcome="resolved", detail="Fresh image confirms position.")
    log.track({**RUN, "status": "done", "elapsed_s": 24.6})
    log.track({**RUN, "id": "prepare", "direction": None})
    log.track({**RUN, "id": "transfer-2", "direction": "in"})
    reopened = ChipHistory(tmp_path)
    assert not reopened.enabled()
    if os.name == "posix":
        assert reopened.path.stat().st_mode & 0o777 == 0o600
    result = reopened.report()
    summary = result["summary"]
    assert summary["transfers"] == 2 and summary["completed"] == 1
    assert summary["average_s"] == 24.6
    assert summary["incidents"] == summary["resolved"] == 1
    assert (summary["program"], summary["ai"], summary["operator"]) == (1, 1, 0)
    assert summary["cost"] == 0.015 and summary["tokens"] == 100
    assert result["groups"][0]["status"] == "ai_managed"
    assert result["days"][0]["completed"] == 1
    [record] = result["incidents"]
    assert record["snapshot"] == {"stage_y_rot": 0.5989}
    assert record["run_id"] == RUN["id"]
    assert record["simulated"] is True
    assert all(
        record[k] == RUN[k]
        for k in ("direction", "version", "rule_version", "selection", "phase", "signer")
    )
    assert [s["outcome"] for s in record["steps"]] == ["failed", "pending", "resolved"]
    assert record["steps"][-1]["detail"] == "Fresh image confirms position."


def test_patch_tracking_and_regression_on_failure(monkeypatch):
    clock = iter(f"2026-01-0{n}T12:30:00+00:00" for n in range(1, 9))
    monkeypatch.setattr(chip_history, "_now", lambda: next(clock))
    log = ChipHistory(None)
    incident(log)
    log.update("CAMERA_VIEW", "patched", "Recheck the image.")
    log.update("CAMERA_VIEW", "patched", "Keep one retry.")
    incident(log, handler="program", outcome="resolved")
    group = log.report()["groups"][0]
    assert group["patched_at"].startswith("2026-01-02")
    assert group["status"] == "patched" and group["notes"] == "Keep one retry."
    assert (group["before_patch"], group["after_patch"]) == (1, 1)
    incident(log, outcome="failed")
    assert log.report()["groups"][0]["status"] == "regression"
    log.update("CAMERA_VIEW", "closed", "Fixed camera.")
    incident(log)
    report = log.report(status="regression")
    assert report["total"] == 4
    assert report["groups"][0]["notes"] == "Fixed camera."
    assert len(report["days"]) == 4


def test_history_filters_page_and_export_all_matching_incidents(monkeypatch):
    log = ChipHistory(None)
    with monkeypatch.context() as patch:
        patch.setattr(chip_history, "_now", lambda: "2000-01-01T00:00:01+00:00")
        incident(log, "OLD")
    incident(log)
    incident(log, "NO_CHIP")
    for _ in range(2):
        key = incident(log)
        step(log, key, outcome="review", tokens=None)
    filters = dict(days="1", handler="ai", code="CAMERA_VIEW", outcome="review", limit="1")
    result = log.report(**filters)
    assert result["summary"]["incidents"] == 4
    assert result["summary"]["tokens"] is None and result["summary"]["cost"] is None
    assert result["groups"][0]["count"] == 3
    assert result["total"] == 2 and len(result["incidents"]) == 1
    assert result["incidents"][0]["id"] == key
    assert log.report(**filters, offset="1")["incidents"][0]["id"] == key - 1
    assert log.report(code="' OR 1=1 --")["total"] == 0
    data = json.loads(log.export("json", **filters))
    assert [r["id"] for r in data["incidents"]] == [key, key - 1]
    rows = list(csv.DictReader(io.StringIO(log.export("csv", **filters).decode("utf-8-sig"))))
    assert len(rows) == 2
    assert rows[0]["step_action"] == "recheck"
    assert rows[0]["step_solution"] == "Read a fresh camera frame."


def test_private_fields_and_spreadsheet_formulas_are_never_exported():
    log = ChipHistory(None)
    key = log.incident(
        {**RUN, "token": "resume-secret", "session_id": "session-secret", "signer": "=SUM(2,3)"},
        code="ERROR",
        message="Failure. Authorization: Bearer provider-secret",
        snapshot={"unknown": "invalid", "insert_rot": float("nan"), "token": 123},
    )
    log.update("ERROR", "investigating", "@note gw-topsecret")
    step(log, key, detail='{"token":"my-secret"}', outcome="failed", tokens=10)
    data = log.export("csv").decode("utf-8-sig")
    assert "'=SUM" in data and "'@note" in data
    assert "secret" not in data and b"secret" not in log.export("json")
    report = log.report()
    assert report["incidents"][0]["snapshot"] == {}
    assert report["summary"]["cost"] is None
    assert report["summary"]["tokens"] == 10


def test_preview_cap_and_cleanup_preserve_text_and_steps(monkeypatch, tmp_path):
    log = ChipHistory(tmp_path)
    monkeypatch.setattr(chip_history, "_KEEP_IMAGES", 1)
    buf = io.BytesIO()
    Image.new("RGB", (1024, 768)).save(buf, "JPEG")
    old = incident(log, image=buf.getvalue())
    current = incident(log, image=buf.getvalue())
    invalid = incident(log, image=b"not a frame")
    step(log, old, outcome="resolved")
    assert log.image(old) is None and log.image(invalid) is None
    assert Image.open(io.BytesIO(log.image(current))).size == (768, 576)
    before = log.report()["summary"]
    assert before["image_count"] == 1 and before["image_bytes"] <= 128 * 1024
    assert log.clear_images() == 1 and log.clear_images() == 0
    assert log.image(current) is None
    report = ChipHistory(tmp_path).report()
    assert report["total"] == 3 and report["summary"]["image_bytes"] == 0
    assert not any(r["has_image"] for r in report["incidents"])
    assert report["incidents"][-1]["steps"][0]["outcome"] == "resolved"


def test_concurrent_observations_and_writes_do_not_overwrite_steps():
    log = ChipHistory(None)
    key = incident(log)

    def worker(_):
        step(log, key, outcome="pending", tokens=2)
        return log.report()["total"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert set(pool.map(worker, range(12))) == {1}
    assert log.report()["summary"]["tokens"] == 24
    assert len(log.report()["incidents"][0]["steps"]) == 12


def test_export_reader_does_not_block_recording_a_new_incident(tmp_path):
    log = ChipHistory(tmp_path)
    incident(log)
    with ThreadPoolExecutor(max_workers=1) as pool, log._db(read=True) as reader:
        assert reader.execute("SELECT count(*) FROM incidents").fetchone()[0] == 1
        assert pool.submit(incident, log).result(timeout=2) == 2
        assert reader.execute("SELECT count(*) FROM incidents").fetchone()[0] == 1
    assert log.report()["total"] == 2


def test_reject_unsupported_settings_and_unknown_records():
    log = ChipHistory(None)
    for entry in (
        lambda: log.update("NONE", "new", ""),
        lambda: log.update("NONE", "invalid", ""),
        lambda: log.update("NONE", "new", "x" * 1001),
        lambda: log.set_enabled(1),
        lambda: log.export("jpeg"),
        lambda: log.report(handler="not_ai"),
        lambda: log.report(days=-1),
        lambda: log.report(limit=True),
        lambda: log.report(all_rows=True),
        lambda: incident(log, outcome="unknown_status"),
        lambda: step(log, 999, outcome="resolved"),
    ):
        with pytest.raises(ValueError):
            entry()
