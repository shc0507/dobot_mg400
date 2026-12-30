"""labctl search: find 1 feature from the 5x window up to 50x with the Console's Sample Search.

The Console runs each sweep, match and stage move with its own checks. `find` puts them in
order: 5x full window; then for each higher lens: lens change, focus, saved lens offset,
match in the current view, and a full window search only when that view shows no match.
"""

import base64
import io
import sys
from pathlib import Path

from labkit.errors import ServiceError

from .agent import Unreachable, code_for, failure
from .agent_focus import LENSES, Focus, Heights
from .transfer_motion import coordinates, motors

ROUTE = "ws/sample-search/"
LENS_IDS = {"5x": 0, "20x": 2, "50x": 3}
RANGE_FIELDS = {
    "5x": "five_x_half_range_pulses",
    "20x": "twenty_x_half_range_pulses",
    "50x": "fifty_x_half_range_pulses",
}
PARENTS = {"20x": "5x", "50x": "20x"}
DEVICES = ("stage", "microscope")
# Percent of the shorter image side between captures: the default, and the Console's range.
MOVEMENT = 45
MIN_MOVEMENT, MAX_MOVEMENT = 15, 50
POLL_S = 1.0
READY_S = 15.0
POSITIONING_S = 300.0
SEARCH_S = 1800
STATE_HINT = "labctl search state"
UNKNOWN = {"unknown", "interrupted"}


class Ended(Exception):
    """A step did not succeed. The report says which step and why."""

    def __init__(self, report):
        super().__init__(report["error"]["message"])
        self.report = report


def _refuse(message, *, code="refused", **extra):
    raise Ended(failure(code, message, **extra))


def boxes(items, size, what):
    """Parse LENS=N,N,... into {lens: [numbers, ...]}."""
    result = {}
    for item in items or ():
        lens, separator, text = item.partition("=")
        try:
            values = [int(value) for value in text.split(",")]
        except ValueError:
            values = []
        if not separator or lens not in LENSES or len(values) != size:
            names = "X,Y" if size == 2 else "X,Y,WIDTH,HEIGHT"
            raise ValueError(f"Write {what} as LENS={names} with whole pixels, not {item!r}.")
        result.setdefault(lens, []).append(values)
    return result


def _once(values, what):
    for lens, rows in values.items():
        if len(rows) > 1:
            raise ValueError(f"Give 1 {what} for {lens}.")
    return {lens: rows[0] for lens, rows in values.items()}


def pictures(images, panels):
    """Return {lens: PNG bytes}: crops of 1 picture, or 1 picture for each lens."""
    from PIL import Image, ImageOps

    sources = {}
    for item in images:
        lens, separator, path = item.partition("=")
        key, path = (lens, path) if separator and lens in LENSES else (None, item)
        if key in sources:
            raise ValueError("Give 1 picture for all panels, or 1 picture for each lens.")
        data = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
        # The Console also corrects the EXIF orientation of an upload.
        sources[key] = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    lenses = [lens for lens in LENSES if lens in panels or lens in sources]
    if not lenses:
        raise ValueError("Say where each lens image is: --panel LENS=X,Y,WIDTH,HEIGHT.")
    result = {}
    for lens in lenses:
        image = sources.get(lens) or sources.get(None)
        if image is None:
            raise ValueError(f"Give a picture for the {lens} panel.")
        if lens in panels:
            x, y, width, height = panels[lens]
            if x < 0 or y < 0 or width < 1 or height < 1:
                raise ValueError(f"The {lens} panel needs a positive size inside the picture.")
            if x + width > image.width or y + height > image.height:
                raise ValueError(
                    f"The {lens} panel leaves the {image.width} x {image.height} picture."
                )
            image = image.crop((x, y, x + width, y + height))
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        result[lens] = stream.getvalue()
    return result


class Search:
    def __init__(self, agent):
        self.agent = agent
        self.steps = []
        self.heights = Heights()
        self.focused = None  # The last lens that this command focused.

    # Console requests ---------------------------------------------------------

    def _get(self, path):
        status, body = self.agent._get(ROUTE + path)
        if status != 200:
            raise ServiceError(status, body.get("error", "The search state read failed."))
        return body

    def _post(self, path, data):
        """Send 1 request once. A lost reply is an unknown outcome."""
        try:
            status, body = self.agent._post(ROUTE + path, data)
        except Unreachable as error:
            _refuse(f"{error} The request may have arrived.", code="unknown", hint=STATE_HINT)
        if status not in (200, 202):
            message = body.get("error", "The Console refused the search request.")
            code = "unknown" if status >= 500 else code_for(status, message)
            _refuse(message, code=code, status=status)
        return body

    def _run(self, function):
        """Return the report of 1 command that needs no device."""
        try:
            return function()
        except Ended as ended:
            return ended.report
        except Unreachable as error:
            return failure("unreachable", str(error))
        except ServiceError as error:
            return failure(
                code_for(error.status, error.message), error.message, status=error.status
            )

    def _controlled(self, action, function):
        """Run steps with both devices held. Release what this command took."""
        taken, result = [], None
        try:
            mine = {item.get("device") for item in self.agent.beat()}
            for device in DEVICES:
                if device not in mine:
                    result = self.agent.take(device)
                    if not result.get("ok"):
                        raise Ended(result)
                    taken.append(device)
            result = function()
        except Ended as ended:
            result = ended.report
        except KeyboardInterrupt:
            result = failure(
                "interrupted", "Interrupted; the stage and microscope stops were sent."
            )
            result["stop"] = self.stop()["results"]
        except Unreachable as error:
            # Only a read can end here, so no request is open.
            result = failure("unreachable", str(error), hint=STATE_HINT)
        except ServiceError as error:
            code = code_for(error.status, error.message)
            result = failure(code, error.message, outcome="refused", status=error.status)
        report = {**result, "action": action, "steps": self.steps}
        if result.get("outcome") in UNKNOWN:
            # A device can still move: keep it, so nobody starts on top of it.
            return {**report, "held": sorted(taken)}
        released = {device: self.agent.release(device) for device in reversed(taken)}
        lost = [device for device, value in released.items() if not value.get("ok")]
        return {**report, "release_unconfirmed": lost} if lost else report

    # Reads --------------------------------------------------------------------

    @staticmethod
    def summary(run):
        """The facts of 1 search that decide the next step.

        The highest score decides if the feature was found. The Console can center a more
        central view of the same target, and that view can score slightly lower.
        """
        result = run.get("result") or {}
        view = (run.get("top_candidates") or [{}])[0]
        score = view.get("confidence_score")
        value = {
            "lens": run.get("objective"),
            "method": run.get("search_method"),
            "run_id": run.get("id"),
            "status": run.get("status"),
            "found": run.get("status") == "completed" and view.get("accepted") is True,
            "score": None if score is None else round(score, 1),
            "threshold": (run.get("settings") or {}).get("confidence_threshold"),
            "views": run.get("views_used"),
            "seconds": round(run.get("elapsed_s") or 0, 1),
            "message": run.get("message"),
        }
        if (view.get("match") or {}).get("mirrored"):
            value["mirrored"] = True
        if result.get("center_error_px"):
            value["center_error_px"] = [round(item) for item in result["center_error_px"]]
        return value

    def references(self):
        return self._get("search-profiles").get("sets", [])

    def reference(self, name):
        rows = self.references()
        found = [row for row in rows if row["id"] == name] or [
            row for row in rows if row["name"] == name
        ]
        if len(found) == 1:
            return found[0]
        names = ", ".join(sorted(repr(row["name"]) for row in rows)) or "none"
        reason = "More than 1 image profile has" if found else "No image profile has"
        _refuse(f"{reason} the name or ID {name!r}. Saved: {names}.", code="invalid")

    def state(self):
        def read():
            state = self._get("scan/state")
            return {
                "ok": True,
                "busy": state["busy"],
                "runs": {
                    lens: self.summary(run)
                    for lens, run in state["runs_by_objective"].items()
                    if run
                },
                "positioning": state.get("positioning"),
                "setup": state.get("search_setup"),
                "references": [
                    {"id": row["id"], "name": row["name"], "lenses": sorted(row["lenses"])}
                    for row in self.references()
                ],
            }

        return self._run(read)

    def report(self, lens, out=None):
        def read():
            run = self._get("scan/state")["runs_by_objective"].get(lens)
            if not run:
                _refuse(f"There is no saved {lens} search.", code="invalid")
            path = f"api/console/{ROUTE}scan/artifact/{run['id']}/report.json"
            saved = self.agent._save(path, out, "search", f"search-{lens}.json")
            return {**saved, **self.summary(run)} if saved.get("ok") else saved

        return self._run(read)

    def stop(self):
        """Stop the search and both devices. A stop needs no control."""

        def search():
            status, _ = self.agent._post(ROUTE + "scan/stop", {})
            return "confirmed" if status == 200 else "unconfirmed"

        sent = self.agent._parallel(
            {
                "search": search,
                **{
                    device: lambda device=device: self.agent.stop(device)["results"][device]
                    for device in DEVICES
                },
            }
        )
        # An exception in a parallel task arrives as a dict.
        results = {
            name: value if isinstance(value, str) else "unreachable" for name, value in sent.items()
        }
        if all(results[device] == "confirmed" for device in DEVICES):
            return {"ok": True, "kind": "stop", "results": results}
        report = failure("unknown", "A stop is unconfirmed.", hint="labctl all state")
        return {**report, "kind": "stop", "results": results}

    # Saved images -------------------------------------------------------------

    def add_reference(self, name, images, panels, targets, exclusions):
        panels = _once(boxes(panels, 4, "a panel"), "panel")
        targets = _once(boxes(targets, 2, "a target"), "target")
        exclusions = boxes(exclusions, 4, "an exclusion")
        crops = pictures(images, panels)
        if unused := sorted((set(targets) | set(exclusions)) - set(crops)):
            raise ValueError(f"There is no {unused[0]} image for its target or exclusion.")

        def send():
            if any(row["name"] == name for row in self.references()):
                _refuse(f"An image profile has the name {name!r}. Choose another name.")
            value = self._post("search-profiles/create", {"name": name, "chip_id": ""})["set"]
            try:
                for lens, picture in crops.items():
                    data = {
                        "id": value["id"],
                        "expected_revision": value["revision"],
                        "objective": lens,
                        "image_base64": base64.b64encode(picture).decode(),
                    }
                    if lens in targets:
                        data["anchor"] = targets[lens]
                    if lens in exclusions:
                        data["exclusions"] = exclusions[lens]
                    value = self._post("search-profiles/update", data)["set"]
            except Ended as ended:
                if ended.report["outcome"] not in UNKNOWN:
                    self._post(
                        "search-profiles/delete",
                        {"id": value["id"], "expected_revision": value["revision"]},
                    )
                raise
            return {
                "ok": True,
                "id": value["id"],
                "name": value["name"],
                "lenses": {
                    lens: {key: row[key] for key in ("width", "height", "anchor", "exclusions")}
                    for lens, row in value["lenses"].items()
                },
            }

        return self._run(send)

    # Steps --------------------------------------------------------------------

    def _microscope(self, action, params):
        result = self.agent.call("microscope", action, params)
        if result.get("outcome") == "interrupted":
            raise KeyboardInterrupt  # The call stopped 1 device. Stop both and end the search.
        if not result.get("ok"):
            raise Ended({key: value for key, value in result.items() if key != "state"})
        return result

    def _ready(self):
        """Wait for the cooldown of the last move and for the end of the last capture."""
        deadline = self.agent.clock() + READY_S
        while True:
            stage, microscope = (
                self.agent._read(device, fresh=True).get("state") or {} for device in DEVICES
            )
            if (
                not stage.get("busy")
                and not microscope.get("busy")
                and all(
                    axis.get("mode") in (None, "idle") and (axis.get("cooldown") or 0) <= 0
                    for axis in motors(stage).values()
                )
            ):
                return stage
            if self.agent.clock() >= deadline:
                _refuse("The stage or microscope did not become idle.", code="busy")
            self.agent.sleep(POLL_S)

    def _finished(self, limit):
        """Wait until the Console's search or move ends. Keep this session alive."""
        deadline = self.agent.clock() + limit
        while True:
            self.agent.sleep(POLL_S)
            try:
                self.agent.beat()
                state = self._get("scan/state")
            except (Unreachable, ServiceError):
                state = None
            if state and not state["busy"]:
                return state
            if self.agent.clock() >= deadline:
                _refuse(f"No search result within {limit:g} s.", code="timeout", hint=STATE_HINT)

    def _checked(self, name, lenses):
        """Check the image and every saved profile before taking a device."""

        def read():
            reference = self.reference(name)
            window = self._setup(reference, lenses)["window_profile"]
            return {"ok": True, "reference": reference, "window": window}

        return self._run(read)

    def _setup(self, reference, lenses):
        state = self._get("scan/state")
        if state["busy"]:
            _refuse("A search or its stage move is in progress.", code="busy")
        saved = state.get("search_setup")
        if saved is None:
            _refuse("This Console does not report its search setup. Update the Console first.")
        missing = [lens for lens in lenses if lens not in reference["lenses"]]
        if missing:
            _refuse(f"{reference['name']!r} has no {missing[0]} image.", code="invalid")
        for lens in lenses:
            if not state["selected_xy_profiles"].get(lens):
                _refuse(f"Select a {lens} XY calibration in the Console first.")
        if not saved["window_profile"] and "5x" in lenses:
            _refuse("Select a complete 5x search window in the Console first.")
        offsets = saved["offset_profile"]
        if len(lenses) > 1 and not (offsets and offsets["ready"]):
            _refuse("Select a ready Lens Offsets profile in the Console first.")
        return saved

    def _above_sample(self, window):
        """The first autofocus needs the sample below the lens, not the empty table."""
        position = coordinates(self._ready())
        inside = all(
            position[axis] is not None and low <= position[axis] <= high
            for axis, (low, high) in window["bounds"].items()
        )
        if not inside:
            _refuse(
                "The stage is outside the 5x search window. Bring the sample under the "
                "microscope first.",
                hint="labctl transfer microscope",
            )

    def lens(self, lens):
        """Select a lens and focus it."""
        self._ready()
        started = self.agent.clock()
        state = self.agent._read("microscope", fresh=True).get("state") or {}
        # Without a focus in this command, trust that the current lens is in focus. A wrong
        # height shows no peak there, so the native autofocus follows.
        names = {number: name for name, number in LENS_IDS.items()}
        start = self.focused or names.get(state.get("objective_id"))
        self._microscope("select_objective", {"id": LENS_IDS[lens]})
        limit = (state.get("autofocus_settings") or {}).get(RANGE_FIELDS[lens])
        found = Focus(self.agent, self._microscope, self.heights).run(lens, start, limit)
        if self.focused and found["pulses"] is not None:
            try:
                self.heights.save(self.focused, lens, found["pulses"])
            except OSError as error:
                # The lens is in focus. Only the next search must measure this height again.
                found["height_not_saved"] = str(error)
        self.focused = lens
        self.steps.append(
            {
                "step": "focus",
                "lens": lens,
                "seconds": round(self.agent.clock() - started, 1),
                **found,
            }
        )

    def scan(self, reference, lens, method, movement):
        """Run 1 search. A new search replaces the saved search at the same lens."""
        self._ready()
        state = self._get("scan/state")
        profile = state["selected_xy_profiles"].get(lens) or {}
        sides = [profile.get("width"), profile.get("height")]
        if not all(sides):
            _refuse(f"Select a {lens} XY calibration in the Console first.")
        data = {
            "reference_id": reference["id"],
            "reference_revision": reference["revision"],
            "objective": lens,
            "search_method": method,
            "step_px": (movement * min(sides) + 50) // 100,
            "max_seconds": SEARCH_S,
        }
        if lens in PARENTS:
            data["parent_run_id"] = (state["runs_by_objective"].get(PARENTS[lens]) or {}).get("id")
        else:
            window = state["search_setup"]["window_profile"]
            data.update(window_profile_id=window["id"], window_profile_revision=window["revision"])
        accepted = self._post("scan/start", data)["run"]["id"]
        run = self._finished(SEARCH_S + 60)["runs_by_objective"].get(lens) or {}
        if run.get("id") != accepted:
            _refuse("Another search replaced this search.", code="unknown", hint=STATE_HINT)
        step = {"step": "search", **self.summary(run)}
        self.steps.append(step)
        if run["status"] != "completed":
            _refuse(
                run.get("message") or "The search did not finish.", code="failed", outcome="failed"
            )
        return step

    def offset(self, lens):
        """Return to the marked target of the lower lens with the saved lens offset."""
        self._ready()
        state = self._get("scan/state")
        parent = state["runs_by_objective"].get(PARENTS[lens])
        if not parent:
            _refuse(f"Complete a {PARENTS[lens]} search first.")
        offsets = (state.get("search_setup") or {}).get("offset_profile")
        if not (offsets and offsets["ready"]):
            _refuse("Select a ready Lens Offsets profile in the Console first.")
        self._post(
            "scan/center-parent",
            {
                "id": parent["id"],
                "objective": lens,
                "offset_profile_id": offsets["id"],
                "offset_profile_revision": offsets["revision"],
            },
        )
        move = self._finished(POSITIONING_S).get("positioning") or {}
        if move.get("source_run_id") != parent["id"] or move.get("objective") != lens:
            _refuse("The lens offset move has no saved result.", code="unknown", hint=STATE_HINT)
        self.steps.append(
            {
                "step": "offset",
                "lens": lens,
                "status": move["status"],
                "target_rotations": move.get("target_rotations"),
            }
        )
        if move["status"] != "completed":
            _refuse(move.get("message") or "The move failed.", code="failed", outcome="failed")

    # Commands -----------------------------------------------------------------

    def _not_found(self, lens, step):
        seen = (
            "No view had a match."
            if step["score"] is None
            else f"The best match has a score of {step['score']}, below {step['threshold']:g}."
        )
        _refuse(
            f"The feature was not found at {lens}. {seen}",
            code="not_found",
            outcome="failed",
            found=False,
            lens=lens,
        )

    def find(self, name, last, movement=MOVEMENT):
        """5x full window, then each higher lens. A match below the threshold is no match."""
        lenses = LENSES[: LENSES.index(last) + 1]
        started = self.agent.clock()
        checked = self._checked(name, lenses)
        if not checked["ok"]:
            return {**checked, "action": "find", "steps": []}
        reference = checked["reference"]

        def procedure():
            self._above_sample(checked["window"])
            for lens in lenses:
                # A high lens can stand at its working height: set 5x before the first move.
                self.lens(lens)
                if lens in PARENTS:
                    self.offset(lens)
                    step = self.scan(reference, lens, "match_current_view", movement)
                if lens not in PARENTS or not step["found"]:
                    step = self.scan(reference, lens, "full_window", movement)
                if not step["found"]:
                    self._not_found(lens, step)
            return {
                "ok": True,
                "outcome": "ok",
                "found": True,
                "lens": last,
                "score": step["score"],
                "position_rotations": coordinates(self._ready()),
            }

        report = self._controlled("find", procedure)
        return {**report, "reference": name, "seconds": round(self.agent.clock() - started, 1)}

    def focus(self, last):
        """Select and focus 5x, then each higher lens. No stage move and no search."""

        def read():
            window = (self._get("scan/state").get("search_setup") or {}).get("window_profile")
            if not window:
                _refuse("Select a complete 5x search window in the Console first.")
            return {"ok": True, "window": window}

        started = self.agent.clock()
        checked = self._run(read)
        if not checked["ok"]:
            return {**checked, "action": "focus", "steps": []}

        def procedure():
            self._above_sample(checked["window"])
            for lens in LENSES[: LENSES.index(last) + 1]:
                self.lens(lens)
            return {"ok": True, "outcome": "ok", "lens": last}

        report = self._controlled("focus", procedure)
        return {**report, "seconds": round(self.agent.clock() - started, 1)}

    def single(self, action, lens, name=None, movement=MOVEMENT):
        """1 step of the procedure at the current lens, without a lens change or autofocus."""
        checked = {"ok": True} if action == "offset" else self._checked(name, [lens])
        if not checked["ok"]:
            return {**checked, "action": action, "steps": []}

        def procedure():
            if action == "offset":
                self.offset(lens)
                return {"ok": True, "outcome": "ok", "lens": lens}
            method = "full_window" if action == "sweep" else "match_current_view"
            step = self.scan(checked["reference"], lens, method, movement)
            if not step["found"]:
                self._not_found(lens, step)
            return {"ok": True, "outcome": "ok", "found": True, "lens": lens}

        return self._controlled(action, procedure)
