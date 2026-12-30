"""labctl search against the real Sample Search managers with simulated devices."""

import base64
import json

import numpy as np
import pytest
from PIL import Image
from test_agent_cli import run_cli
from test_sample_search_refinement_50x import add_50x_image
from test_sample_search_refinement_50x import fifty as fifty
from test_sample_search_refinement_integration import refinement as refinement
from test_sample_search_result_positioning import offset_profile
from test_sample_search_scan import no_match, scored
from test_sample_search_scan import scan as scan

from orchestrator import agent_focus, agent_search
from orchestrator.agent import Agent
from orchestrator.sample_search.search_image_profiles import SearchImageProfileStore

SEARCH = "api/console/ws/sample-search/"


class Console:
    """Answer labctl requests from real managers; log every request that changes something."""

    def __init__(self, values):
        self.manager, self.owner, self.adapter, _ = values
        self.profiles = self.manager.references
        self.held, self.log, self.seconds = [], [], 0.0
        self.fail_action = self.interrupt_at = None
        self.setup = True

    def request(self, path, data=None, *, raw=False):
        path = path.partition("?")[0]
        if data is not None and path != "api/console/heartbeat":
            self.log.append(path.removeprefix(SEARCH).removeprefix("api/console/"))
        if path.startswith(SEARCH):
            return self.search(path.removeprefix(SEARCH), data, raw)
        kind, _, device = path.removeprefix("api/console/").partition("/")
        if kind == "heartbeat":
            return 200, {"control": [{"device": name, "mine": True} for name in self.held]}
        if kind == "state":
            state = getattr(self.adapter, device)()
            if device == "microscope":
                state["last_command"] = self.adapter.last
            return 200, {"state": state}
        if kind == "command":
            action, params = data["action"], data["params"]
            self.adapter.command("page", action, params, lambda: None)
            if action == self.fail_action:
                self.adapter.last["result"] = "failed"
                self.adapter.last["message"] = "No focus peak."
            return 202, {"command_id": self.adapter.last["id"]}
        if kind == "stop":
            return 200, {"outcome": "confirmed"}
        name, _, verb = device.partition("/")
        assert kind == "control"
        (self.held.append if verb == "take" else self.held.remove)(name)
        return 200, {"control": {}, "result": "released"}

    def search(self, path, data, raw):
        manager = self.manager
        if path == "scan/state":
            if self.interrupt_at and self.interrupt_at in self.log and manager.busy:
                raise KeyboardInterrupt
            job = manager.active or manager.positioning.active
            if job:
                job["thread"].join(20)
            state = manager.state("page")
            if not self.setup:
                state.pop("search_setup")
            return 200, state
        if path == "search-profiles":
            return 200, {"sets": self.profiles.list()}
        if path == "scan/stop":
            self.owner.stop()
            return 200, {}
        try:
            if path == "scan/start":
                manager.start("page", data)
            elif path == "scan/center-parent":
                manager.center_parent("page", data)
            elif path == "search-profiles/create":
                return 200, {"set": self.profiles.create(**data)}
            elif path == "search-profiles/delete":
                self.profiles.delete(data["id"], data["expected_revision"])
            elif path == "search-profiles/update":
                values = dict(data)
                identifier, revision = values.pop("id"), values.pop("expected_revision")
                values["image"] = base64.b64decode(values.pop("image_base64"))
                return 200, {"set": self.profiles.update(identifier, revision, **values)}
            else:
                assert raw and path.endswith("report.json"), path
                return 200, json.dumps(manager.records.load(path.split("/")[2])).encode()
        except ValueError as error:
            return 400, {"error": str(error)}
        return 202, manager.state("page")

    def agent(self):
        def sleep(seconds):
            self.seconds += seconds

        return Agent(session="t", http=self, direct=False, clock=lambda: self.seconds, sleep=sleep)

    def labctl(self, *argv):
        return run_cli(["search", *argv], self.agent())


@pytest.fixture
def console(fifty, tmp_path, monkeypatch):
    monkeypatch.setenv(agent_focus.STATE_DIR, str(tmp_path / "labctl"))
    values = add_50x_image(fifty)
    offset_profile(values)
    values[2].sleep = values[2].clock.sleep
    values[0].matcher = lambda *args, **kwargs: scored(score=90)
    return Console(values)


def searches(result):
    return [
        (step["lens"], step["method"], step["found"])
        for step in result["steps"]
        if step["step"] == "search"
    ]


FIND = ("find", "--reference", "scan reference", "--to")


def test_find_runs_the_demonstrated_procedure_in_order(console):
    code, result = console.labctl(*FIND, "50x")
    assert code == 0, result
    assert result["found"] and result["lens"] == "50x" and result["score"] == 90
    assert [
        (step["step"], step["lens"]) + ((step["method"],) if "method" in step else ())
        for step in result["steps"]
    ] == [
        ("focus", "5x"),
        ("search", "5x", "full_window"),
        ("focus", "20x"),
        ("offset", "20x"),
        ("search", "20x", "match_current_view"),
        ("focus", "50x"),
        ("offset", "50x"),
        ("search", "50x", "match_current_view"),
    ]
    assert console.adapter.commands == [
        item
        for lens in (0, 2, 3)
        for item in (("select_objective", {"id": lens}), ("autofocus", {"mode": "local"}))
    ]
    # 5x is set and focused before the first stage move, and nothing stays held.
    assert console.log.index("command/microscope") < console.log.index("scan/start")
    assert console.log[:2] == ["control/stage/take", "control/microscope/take"]
    assert console.held == [] and not console.adapter.stops
    runs = console.manager.state("page")["runs_by_objective"]
    assert runs["5x"]["grid"]["remaining"] == 0
    assert {run["settings"]["step_px"] for run in runs.values()} == {216}  # 45% of 480 pixels


@pytest.mark.parametrize("first", [no_match(), scored(score=40)])
def test_no_match_in_the_current_view_starts_the_full_window_search(console, first):
    """A match below the threshold is not the feature, so it also starts the full search."""

    def match(*args, **kwargs):
        lens = console.manager.current["objective"]
        views.append(lens)
        return first if lens == "20x" and views.count("20x") == 1 else scored(score=90)

    views = []
    console.manager.matcher = match
    code, result = console.labctl(*FIND, "20x")
    assert code == 0, result
    assert searches(result) == [
        ("5x", "full_window", True),
        ("20x", "match_current_view", False),
        ("20x", "full_window", True),
    ]


@pytest.mark.parametrize(
    "missing,count,text", [("5x", 1, "No view had a match."), ("20x", 3, "a score of 40")]
)
def test_find_stops_when_a_full_window_search_finds_nothing(console, missing, count, text):
    answer = no_match() if missing == "5x" else scored(score=40)
    console.manager.matcher = lambda *args, **kwargs: (
        answer if console.manager.current["objective"] == missing else scored(score=90)
    )
    code, result = console.labctl(*FIND, "50x")
    assert code == 1 and result["error"]["code"] == "not_found"
    assert result["found"] is False and result["lens"] == missing
    assert text in result["error"]["message"]
    assert len(searches(result)) == count
    assert ("select_objective", {"id": 3}) not in console.adapter.commands
    assert console.held == []


def test_a_central_view_just_below_the_threshold_does_not_hide_the_match():
    """The Console can center a view up to 3 points below the best score of the same target."""
    best = {"confidence_score": 61.2, "accepted": True, "match": {"mirrored": True}}
    central = {"confidence_score": 58.6, "accepted": False, "match": {}}
    run = {
        "status": "completed",
        "top_candidates": [best, central],
        "winning_view": central,
        "result": {"status": "target_centered", "winning_view": central},
    }
    summary = agent_search.Search.summary(run)
    assert summary["found"] and summary["score"] == 61.2 and summary["mirrored"]
    assert not agent_search.Search.summary({**run, "status": "paused"})["found"]
    empty = agent_search.Search.summary({**run, "top_candidates": [], "winning_view": None})
    assert not empty["found"] and empty["score"] is None


def test_find_stops_after_a_failed_autofocus(console):
    console.fail_action = "autofocus"
    code, result = console.labctl(*FIND, "50x")
    assert code == 1 and result["error"]["message"] == "No focus peak."
    assert "scan/start" not in console.log and console.held == []


def test_find_checks_the_saved_setup_before_it_takes_a_device(console):
    store = console.owner.stores["offset"]
    store.delete(store.selected()["id"])
    code, result = console.labctl(*FIND, "50x")
    assert code == 1 and "Lens Offsets" in result["error"]["message"]
    code, result = console.labctl("find", "--reference", "other", "--to", "5x")
    assert code == 2 and "'scan reference'" in result["error"]["message"]
    console.setup = False
    code, result = console.labctl(*FIND, "5x")
    assert code == 1 and "Update the Console" in result["error"]["message"]
    assert console.log == []


def test_find_does_not_focus_beside_the_sample(console):
    console.adapter.position["x"] = 9.0
    code, result = console.labctl(*FIND, "50x")
    assert code == 1 and result["hint"] == "labctl transfer microscope"
    assert console.adapter.commands == [] and console.adapter.moves == []


def test_find_respects_another_holder(console):
    request = console.request

    def held(path, data=None, **options):
        if path == "api/console/control/microscope/take":
            return 409, {"error": "Another user holds the microscope."}
        return request(path, data, **options)

    console.request = held
    code, result = console.labctl(*FIND, "50x")
    assert code == 1 and result["error"]["code"] == "held_by_other"
    assert console.held == [] and console.adapter.commands == []


def test_interrupt_stops_the_search_and_both_devices(console):
    def match(reference, image, lens, root, check, **kwargs):
        while True:
            check()

    console.manager.matcher = match
    console.interrupt_at = "scan/start"
    code, result = console.labctl(*FIND, "50x")
    assert code == 130 and result["stop"]["search"] == "confirmed"
    assert {"scan/stop", "stop/stage", "stop/microscope"} <= set(console.log)
    console.manager.close()
    assert console.manager.state("page")["runs_by_objective"]["5x"]["status"] != "completed"


def test_interrupt_during_autofocus_also_stops_both_devices(console):
    request = console.request

    def interrupted(path, data=None, **options):
        if path == "api/console/state/microscope" and "command/microscope" in console.log:
            raise KeyboardInterrupt
        return request(path, data, **options)

    console.request = interrupted
    code, result = console.labctl(*FIND, "50x")
    assert code == 130 and result["stop"]["stage"] == result["stop"]["microscope"] == "confirmed"
    assert "scan/stop" in console.log and "scan/start" not in console.log
    assert result["held"] == ["microscope", "stage"]


def test_a_failed_read_between_steps_releases_both_devices(console):
    request = console.request

    def failing(path, data=None, **options):
        if path.startswith("api/console/state/stage") and "command/microscope" in console.log:
            return 500, {"error": "The stage state could not be read."}
        return request(path, data, **options)

    console.request = failing
    code, result = console.labctl(*FIND, "50x")
    assert code != 0 and result["outcome"] == "refused" and "held" not in result
    assert console.held == [] and "scan/start" not in console.log


def test_lost_start_reply_is_unknown_and_never_repeated(console):
    request = console.request

    def lost(path, data=None, **options):
        answer = request(path, data, **options)
        if path.endswith("scan/start"):
            from orchestrator.agent import Unreachable

            raise Unreachable("The console did not answer.")
        return answer

    console.request = lost
    code, result = console.labctl(*FIND, "50x")
    assert code == 3 and result["outcome"] == "unknown"
    assert console.log.count("scan/start") == 1
    assert result["held"] == ["microscope", "stage"] and console.held == ["stage", "microscope"]


def test_single_steps_use_the_current_lens_and_the_saved_parent(console):
    name = ("--reference", "scan reference")
    code, result = console.labctl("sweep", *name, "--lens", "5x", "--movement", "50")
    assert code == 0 and searches(result) == [("5x", "full_window", True)]
    console.adapter.lens = 2
    code, result = console.labctl("offset", "--lens", "20x")
    assert code == 0 and result["steps"][0]["status"] == "completed"
    code, result = console.labctl("match", *name, "--lens", "20x")
    assert code == 0 and searches(result) == [("20x", "match_current_view", True)]
    assert console.adapter.commands == []
    code, result = console.labctl("offset", "--lens", "50x")
    assert code == 0
    code, result = console.labctl("sweep", *name, "--lens", "5x", "--movement", "51")
    assert code == 2


def test_state_and_report_describe_the_saved_searches(console, tmp_path):
    console.labctl(*FIND, "5x")
    console.log.clear()
    code, result = console.labctl("state")
    assert code == 0 and not result["busy"]
    assert result["runs"]["5x"]["score"] == 90 and set(result["runs"]) == {"5x"}
    assert result["setup"]["offset_profile"]["ready"] is True
    assert result["references"][0]["lenses"] == ["20x", "50x", "5x"]
    target = tmp_path / "report.json"
    code, result = console.labctl("report", "--lens", "5x", "--out", str(target))
    assert code == 0 and json.loads(target.read_text())["id"] == result["run_id"]
    assert console.labctl("report", "--lens", "50x")[0] == 2
    assert console.log == []


@pytest.fixture
def picture(tmp_path):
    pixels = np.zeros((300, 1200, 3), dtype=np.uint8)
    for index in range(3):
        pixels[:, 400 * index : 400 * (index + 1), index] = 200
    path = tmp_path / "panels.png"
    Image.fromarray(pixels).save(path)
    return path


def test_reference_add_crops_1_picture_into_lens_images(console, picture, tmp_path):
    console.profiles = SearchImageProfileStore(tmp_path / "search-images")
    code, result = console.labctl(
        *("reference", "add", "flake 7", "--image", str(picture)),
        *("--panel", "5x=0,0,400,300", "--panel", "20x=400,0,400,300"),
        *("--panel", "50x=800,0,380,300"),
        *("--target", "20x=100,120", "--exclude", "5x=0,0,90,40"),
    )
    assert code == 0, result
    assert result["lenses"]["5x"] == {
        "width": 400,
        "height": 300,
        "anchor": [200, 150],
        "exclusions": [[0, 0, 90, 40]],
    }
    assert result["lenses"]["20x"]["anchor"] == [100, 120]
    assert result["lenses"]["50x"]["width"] == 380
    saved = console.profiles.list()[0]
    crop = Image.open(console.profiles.image_path(saved["lenses"]["20x"]["image_id"]))
    assert crop.convert("RGB").getextrema() == ((0, 0), (200, 200), (0, 0))
    code, result = console.labctl("reference", "add", "flake 7", "--image", f"5x={picture}")
    assert code == 1 and "has the name" in result["error"]["message"]
    code, result = console.labctl("reference", "add", "single", "--image", f"5x={picture}")
    assert code == 0 and result["lenses"]["5x"]["width"] == 1200


def test_reference_add_uses_the_saved_rotation_of_a_photo(console, tmp_path):
    console.profiles = SearchImageProfileStore(tmp_path / "search-images")
    photo = Image.fromarray(np.zeros((300, 400, 3), dtype=np.uint8))
    exif = photo.getexif()
    exif[0x0112] = 6  # Stored sideways: a viewer shows 300 x 400 pixels.
    photo.save(tmp_path / "photo.jpg", exif=exif)
    code, result = console.labctl(
        *("reference", "add", "photo", "--image", str(tmp_path / "photo.jpg")),
        *("--panel", "5x=0,0,300,400"),
    )
    assert code == 0 and result["lenses"]["5x"]["height"] == 400, result


@pytest.mark.parametrize(
    "extra",
    [
        ["--panel", "5x=0,0,1300,300"],
        ["--panel", "5x=-1,0,30,30"],
        ["--panel", "5x=1,2,3"],
        ["--panel", "10x=0,0,9,9"],
        ["--panel", "5x=0,0,400,300", "--target", "20x=1,1"],
        [],
    ],
)
def test_reference_add_refuses_wrong_boxes_before_it_saves(console, picture, extra):
    code, result = console.labctl("reference", "add", "bad", "--image", str(picture), *extra)
    assert code == 2, result
    assert console.log == []


def test_a_refused_lens_image_leaves_no_partial_profile(console, picture, tmp_path):
    console.profiles = SearchImageProfileStore(tmp_path / "search-images")
    code, result = console.labctl(
        *("reference", "add", "flake", "--image", str(picture)),
        *("--panel", "5x=0,0,400,300", "--panel", "20x=0,0,400,300", "--target", "20x=900,900"),
    )
    assert code == 2 and result["error"]["status"] == 400
    assert console.profiles.list() == []


def test_lens_numbers_match_the_console():
    from orchestrator.sample_search.acquisition import LENS_IDS
    from orchestrator.sample_search.scan_refinement import OBJECTIVES, PARENT_OBJECTIVES

    assert (agent_search.LENS_IDS, agent_search.LENSES, agent_search.PARENTS) == (
        LENS_IDS,
        OBJECTIVES,
        PARENT_OBJECTIVES,
    )
