"""The experiment record of a firing: columns, pointers as evidence, nothing overwritten."""

from __future__ import annotations

import argparse
import json

from tools.record import record


def args(plan, **over):
    base = dict(
        material="hBN",
        sequence=str(plan),
        verdict="confirmed",
        peak_c=201.4,
        reached_hold=True,
        ended_as="complete",
        started=1797977467.0,
        ended=1797981100.0,
        evidence=["Console run r-1"],
        sample="chip-0042",
        console_chip="C-17",
        task=None,
        note=None,
    )
    return argparse.Namespace(**{**base, **over})


def test_a_record_has_the_experiment_tables_columns(tmp_path):
    plan = tmp_path / "plan.json"
    plan.write_text(
        '{"steps": [{"temperature_c": 200, "ramp_rate_c_per_min": 10, "hold_minutes": 30}]}'
    )
    out = record(args(plan), runs=tmp_path / "runs")
    assert out["verdict"] == "confirmed"
    row = json.loads((tmp_path / out["evidence"][0]).read_text())
    assert set(row) == {
        "station",
        "material",
        "params",
        "result",
        "verdict",
        "evidence",
        "started",
        "ended",
        "data",
    }
    assert row["station"] == "furnace" and row["params"]["steps"][0]["temperature_c"] == 200
    assert row["params"]["end_gas"] is None and row["result"] == {
        "peak_c": 201.4,
        "reached_hold": True,
        "ended": "complete",
    }
    assert row["data"] == {"sample": "chip-0042", "console_chip": "C-17"}
    assert record(args(plan), runs=tmp_path / "runs")["verdict"] == "refused"  # not overwritten


def test_a_firing_not_seen_to_hold_and_complete_is_not_confirmed(tmp_path):
    plan = tmp_path / "plan.json"
    plan.write_text(
        '{"steps": [{"temperature_c": 200, "ramp_rate_c_per_min": 10, "hold_minutes": 30}]}'
    )
    assert record(args(plan, reached_hold=False), runs=tmp_path / "runs")["verdict"] == "refused"
    assert record(args(plan, ended_as="stopped"), runs=tmp_path / "runs")["verdict"] == "refused"
    assert (
        record(args(plan, verdict="failed", ended_as="stopped"), runs=tmp_path / "runs")["verdict"]
        == "confirmed"
    )
