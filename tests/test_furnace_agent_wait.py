"""The wait tool on a scripted furnace: when it returns and with what verdict."""

from __future__ import annotations

from tools.wait import wait


def furnace(phase, pv=100.0, **more):
    return {
        "connected": True,
        "pv_c": pv,
        "sv": 200.0,
        "run_state": "RUN",
        "fault": None,
        "locked": False,
        "controller_link": {"state": "connected"},
        "sequence": {
            "phase": phase,
            "running": phase in ("ramping", "holding"),
            "current_index": 0,
            "steps": [{}],
        },
        **more,
    }


class Bench:
    """Readings in order (the last one repeats); a clock that only moves when the tool sleeps."""

    def __init__(self, *readings):
        self.readings, self.now, self.reads = list(readings), 0.0, 0

    def reader(self, url):
        self.reads += 1
        r = self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]
        return (r, "") if isinstance(r, dict) else (None, r)

    def run(self, until, timeout=3000.0, **kw):
        return wait(
            until,
            timeout,
            reader=self.reader,
            clock=lambda: self.now,
            sleep=lambda s: setattr(self, "now", self.now + s),
            **kw,
        )


def test_it_returns_when_the_phase_is_read():
    b = Bench(furnace("ramping"), furnace("ramping"), furnace("holding"))
    out = b.run("holding")
    assert (
        out["verdict"] == "confirmed"
        and out["phases_seen"] == ["ramping", "holding"]
        and b.reads == 3
    )


def test_a_phase_already_passed_counts_as_reached():
    out = Bench(furnace("cooling")).run("holding")
    assert out["verdict"] == "confirmed" and "already over" in out["note"]
    assert Bench(furnace("complete")).run("complete")["verdict"] == "confirmed"


def test_time_up_is_unconfirmed_and_the_sequence_runs_on():
    out = Bench(furnace("ramping")).run("complete", timeout=30.0)
    assert (
        out["verdict"] == "unconfirmed" and "call again" in out["check"] and out["waited_s"] >= 30
    )


def test_a_fault_a_lock_or_a_stopped_sequence_ends_the_wait_as_failed():
    assert (
        Bench(furnace("ramping"), furnace("fault", fault={"code": "x"})).run("complete")["verdict"]
        == "failed"
    )
    assert Bench(furnace("holding", locked=True)).run("complete")["verdict"] == "failed"
    assert Bench(furnace("ramping"), furnace("stopped")).run("complete")["verdict"] == "failed"
    assert Bench(furnace("idle")).run("holding")["verdict"] == "failed"
    assert (
        Bench(furnace("complete")).run("ramping")["verdict"] == "confirmed"
    )  # ramping is over, not missing


def test_a_lost_controller_link_is_an_error_not_a_temperature():
    lost = furnace("holding", connected=False, controller_link={"state": "lost"})
    out = Bench(furnace("holding"), lost).run("complete")
    assert out["verdict"] == "error" and "last values read" in out["reason"]


def test_reads_that_fail_in_a_row_end_the_wait_but_one_miss_does_not():
    b = Bench(furnace("ramping"), "no answer", furnace("holding"))
    assert b.run("holding")["verdict"] == "confirmed"
    out = Bench("no answer").run("holding", misses=3)
    assert out["verdict"] == "error" and "3 times in a row" in out["reason"]
