"""Exercise Chip Transfer with the generated local camera views only."""

from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from orchestrator.web import chip_transfer
from orchestrator.web.chip_preview import ChipPreview


@pytest.fixture
def bench():
    return ChipPreview(delay=0)


def _run(bench, action, **payload):
    return bench.run(action, payload, lambda event: None, lambda: False)


def _chips(bench):
    return _run(bench, "tray")["frame"]["chips"]


def test_preview_chips_land_on_dark_pixels_in_the_wrist_image(bench):
    assert bench.available()
    frame = _run(bench, "prepare")["frame"]
    assert frame["kind"] == "tray"
    assert [c["id"] for c in frame["chips"]] == [1, 2, 3]
    with Image.open(BytesIO(frame["image"])) as image:
        assert image.format == "JPEG"
        for chip in frame["chips"]:
            x, y = round(chip["x"] * image.width), round(chip["y"] * image.height)
            assert max(image.getpixel((x, y))) < 80
            assert chip["width_mm"] < chip["height_mm"]
            assert len(chip["xy"]) == 2


def test_chip_in_and_out_reports_release_separately_from_images(bench):
    selection = _chips(bench)[0]
    events = []
    loaded = bench.run("in", {"chip": selection}, events.append, lambda: False)
    assert [event["phase"] for event in events] == [
        "tray_pick",
        "carry_stage_out",
        "trench_reference",
        "place",
        "stage_in_home",
    ]
    assert events[1]["held"] and events[1]["chip_at"] == "cup"
    assert loaded["status"] == "done" and loaded["chip_at"] == "trench"
    assert loaded["frame"]["kind"] == "placement"
    assert len(loaded["result"]["placed"]["gap_to_rims_mm"]) == 2
    assert selection not in _chips(bench)
    assert _run(bench, "in", chip=_chips(bench)[0])["code"] == "PRECHECK_TRENCH_FULL"
    unloaded = _run(bench, "out")
    assert unloaded["status"] == "done" and unloaded["chip_at"] == "tray"
    assert unloaded["result"]["tray_place"] == selection["xy"]
    assert not unloaded["held"] and unloaded["frame"] is None
    assert selection in _chips(bench)


def test_empty_crucible_and_ambiguous_selection_do_not_pick(bench):
    events = []
    empty = bench.run("out", {}, events.append, lambda: False)
    assert empty["code"] == "NO_TRENCH_CHIP"
    assert [e["phase"] for e in events] == ["to_park_stage_out", "trench_reference"]
    assert not empty["held"] and not empty["resume_allowed"]
    assert _run(bench, "inspect")["frame"] == empty["frame"]
    ambiguous = _run(bench, "in", chip=_chips(bench)[2])
    assert ambiguous["code"] == "CHIP_CHANGED"
    assert [chip["id"] for chip in ambiguous["frame"]["chips"]] == [1, 2]
    assert not ambiguous["held"] and not ambiguous["resume_allowed"]


def test_one_resume_bound_to_the_stopped_transfer(bench):
    stopped = _run(bench, "in", chip=_chips(bench)[1])
    assert stopped["status"] == "stopped" and stopped["code"] == "SERVO"
    assert stopped["held"] and stopped["resume_allowed"]
    token = stopped["token"]
    assert _run(bench, "out")["code"] == "PRECHECK_HELD"
    assert _run(bench, "resume", token=token, direction="out")["code"] == "RESUME_NOT_SAFE"
    assert _run(bench, "resume", token="bad", direction="in")["code"] == "RESUME_NOT_SAFE"
    loaded = _run(bench, "resume", token=token, direction="in")
    assert loaded["status"] == "done" and not loaded["held"]
    assert loaded["chip_at"] == "trench" and not loaded["resume_allowed"]
    assert _run(bench, "resume", token=token, direction="in")["code"] == "RESUME_NOT_SAFE"


def test_stop_during_carry_preserves_the_reported_hold(bench):
    events = []
    result = bench.run("in", {"chip": _chips(bench)[0]}, events.append, lambda: len(events) == 2)
    assert events[-1]["phase"] == "carry_stage_out"
    assert result["code"] == "CANCELLED"
    assert result["held"] and result["chip_at"] == "cup"
    assert not result["resume_allowed"]


@pytest.mark.parametrize("action", ["in", "out"])
def test_initial_extraction_in_preview_does_not_affect_selection(bench, action):
    bench.insert_rotations = 28.189
    if action == "out":
        bench.trench = 1
    payload = {"chip": _chips(bench)[0]} if action == "in" else {}
    _run(bench, "inspect")
    assert bench.insert_rotations == 28.189
    events = []
    result = bench.run(action, payload, events.append, lambda: False)
    assert result["status"] == "done"
    assert [e["phase"] for e in events[:2]] == ["extract_insert", "precheck"]
    assert bench.insert_rotations == 0
    assert bench.trench == (1 if action == "in" else None)


def test_stop_during_extraction_in_preview_prevents_pickup(bench):
    bench.insert_rotations = 0.05
    bench.trench = 1
    events = []
    result = bench.run("out", {}, events.append, lambda: bool(events))
    assert result["code"] == "CANCELLED"
    assert [event["phase"] for event in events] == ["extract_insert"]
    assert bench.cup is None and bench.trench == 1 and bench.insert_rotations == 0.05


@pytest.fixture
def demo(bench, monkeypatch):
    manager = chip_transfer.ChipTransfer(SimpleNamespace(demo=True), bench)

    def immediate(target, *args):
        if target != manager.watch:
            target(*args)

    monkeypatch.setattr(chip_transfer, "background", immediate)
    manager.take("demo")
    return manager


def _command(demo, action, **payload):
    demo.action("demo", action, {"revision": demo.revision, **payload}, "preview")
    return demo.state("demo")


@pytest.mark.parametrize("direction", ["in", "out"])
def test_preview_stop_requires_refresh_for_manual_recovery(demo, monkeypatch, direction):
    if direction == "out":
        _run(demo.bench, "in", chip=_chips(demo.bench)[0])
        selection = {}
    else:
        tray = _command(demo, "tray")["frame"]
        selection = {"selection": 1, "frame": tray["id"]}
    update = demo.update

    def stop_when_held(event):
        update(event)
        if event.get("held"):
            demo.cancel("Stopped by operator.")

    monkeypatch.setattr(demo, "update", stop_when_held)
    stopped = _command(demo, "start", direction=direction, **selection)
    assert stopped["blocked"] and "Refresh record" in stopped["reason"]
    assert _command(demo, "inspect")["run"]["held"]
    assert demo.bench.cup == 1
    refreshed = _command(demo, "record")
    assert refreshed["demo"] and not refreshed["blocked"]
    assert not refreshed["run"]["held"] and refreshed["run"]["chip_at"] == "tray"
    assert refreshed["run"]["status"] == "stopped"
    assert refreshed["run"]["code"] == "CANCELLED"
    assert "Simulated manual recovery" in refreshed["run"]["events"][-1]["message"]
    assert demo.bench.cup is None
    _command(demo, "reset")
    assert len(_command(demo, "tray")["frame"]["chips"]) == 3
    assert not _command(demo, "release")["mine"]


def test_preview_refresh_preserves_an_offered_resume(demo):
    tray = _command(demo, "tray")["frame"]
    _command(demo, "start", direction="in", selection=2, frame=tray["id"])
    refreshed = _command(demo, "record")
    assert refreshed["run"]["resume_allowed"] and refreshed["run"]["held"]
    assert _command(demo, "resume")["run"]["chip_at"] == "trench"
