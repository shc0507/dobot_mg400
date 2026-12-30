"""One supervised chip transfer per Console. The bench owns the physical sequence."""

import copy
import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from labkit.errors import ServiceError

from .. import chip_advice
from .chip_bridge import ChipBridge
from .chip_recovery import Recovery
from .console import BEAT_TIMEOUT_S

BENCH = "agent-chip-transfer"
DEVICES = ("stage", "vision", "robot")
ACTIVE = {"running", "stopping"}
_LOCK = threading.Lock()


def stamp(seconds=None):
    return datetime.fromtimestamp(
        time.time() if seconds is None else seconds, timezone.utc
    ).isoformat()


def background(target, *args):
    threading.Thread(target=target, args=args, name="chip-transfer", daemon=True).start()


def idle():
    return dict(
        id=None,
        status="idle",
        action=None,
        direction=None,
        phase="",
        code="",
        message="",
        selection=None,
        started_at=None,
        elapsed_s=0,
        result={},
        chip_at="unknown",
        held=None,
        events=[],
        advice=None,
        resume_allowed=False,
    )


def get_transfer(service):
    with _LOCK:
        manager = getattr(service, "chip_transfer", None)
        if manager is None:
            if getattr(service, "demo", False):
                from .chip_preview import ChipPreview

                manager = ChipTransfer(service, ChipPreview(insert_rotations=28.0))
            else:
                manager = ChipTransfer(
                    service, ChipBridge(os.getenv("MG400_CHIP_SOCKET")), os.getenv("MG400_CHIP_DIR")
                )
            service.chip_transfer = manager
        return manager


class ChipTransfer:
    def __init__(self, service, bench, directory=None):
        self.service, self.bench = service, bench
        self.demo = bool(getattr(service, "demo", False))
        self.lock = threading.RLock()
        self.holder = self.frame = self.image = self.token = None
        self.previous_frame = self.previous_image = None
        self.started = self.beat = 0
        self.busy_control = False
        self.generation = 0
        self.session = {}
        self.authorize_recovery = False
        self.stops = {}
        self.stopping = set()
        self.arm = self.stage = ""
        self.revision = time.time_ns() // 1000
        self.abort = threading.Event()
        self.run = idle()
        self.recovery = Recovery(directory, self.demo)
        self.path = Path(directory) / "latest.json" if directory else None
        if self.path and self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                self.run.update(saved)
                self.run["resume_allowed"] = False
                if self.active():
                    self.unknown()
                    self.recovery.record_result(self.run, {}, interrupted=True)
                    self.save()
            except (OSError, ValueError, TypeError):
                self.unknown()
        elif self.available() and not self.demo:
            background(self.read_record, self.revision)

    def read_record(self, revision):
        try:
            saved = self.bench.run("status", {}, lambda _: None, lambda: False)
            position = saved["chip_at"]
        except Exception:
            position = "unknown"
        with self.lock:
            if self.revision != revision or self.active():
                return
            if position not in {"cup", "trench", "tray"}:
                self.event("Saved chip location unavailable.")
                return
            self.run.update(chip_at=position, recorded_at=stamp(saved.get("saved_at")))
            if position != "cup" and self.run["held"] is True:
                self.run.update(held=None, resume_allowed=False)
                self.token = None
            self.event("Read the saved location. No camera or motion request.")
            self.revision += 1
            try:
                self.save()
            except OSError:
                self.event("Could not save the updated record.")

    def unknown(self):
        self.run.update(
            status="unknown",
            code="OUTCOME_UNKNOWN",
            held=None,
            chip_at="unknown",
            message="Outcome unknown. Inspect the arm, cup and chip before starting again.",
            resume_allowed=False,
        )

    def save(self):
        if self.path:
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.run, allow_nan=False), encoding="utf-8")
            temp.replace(self.path)

    def active(self):
        return self.run["status"] in ACTIVE

    def event(self, message):
        self.run["events"] = (self.run["events"] + [{"time": stamp(), "message": message[:400]}])[
            -60:
        ]
        log = getattr(self.service, "events", None)
        if log is not None and self.run["direction"]:
            log.add(
                "info",
                "Chip Transfer",
                run=self.run["id"],
                direction=self.run["direction"],
                phase=self.run["phase"],
                status=self.run["status"],
                signer=self.run.get("signer"),
                detail=message[:400],
            )

    def available(self):
        return self.demo or (self.path is not None and self.bench.available())

    def blocked(self):
        return (
            self.run.get("held") is True
            or self.run["chip_at"] == "cup"
            or self.run["status"] == "unknown"
        )

    def _can_recover_demo(self):
        return (
            self.demo
            and self.run["status"] == "stopped"
            and self.blocked()
            and not self.run["resume_allowed"]
        )

    def state(self, page):
        session = chip_advice.begin(self.service)
        expires = session["expires_at"]
        available = self.available()
        with self.lock:
            run = copy.deepcopy(self.run)
            if self.active():
                run["elapsed_s"] = round(time.monotonic() - self.started, 1)
            frame = None
            if self.frame:
                frame = {k: self.frame[k] for k in ("id", "kind", "url", "time")}
                frame["chips"] = [
                    {k: chip[k] for k in ("id", "x", "y", "width_mm", "height_mm")}
                    for chip in self.frame["chips"]
                ]
            reason = ""
            if not available:
                reason = "Chip Transfer is unavailable on this Console."
            elif self.blocked() and not self.active():
                reason = "Check the cup and chip location before any new transfer."
                if self._can_recover_demo():
                    reason = "Select Refresh record to simulate returning the chip to the tray."
            return dict(
                available=available,
                reason=reason,
                demo=self.demo,
                holder=self.holder,
                mine=self.holder == page and not self.busy_control,
                revision=self.revision,
                blocked=self.blocked(),
                run=run,
                frame=frame,
                previous_frame=self.previous_frame,
                account=dict(
                    active=session["active"],
                    signer=session["signer"],
                    expires_at=stamp(expires) if expires else None,
                ),
                recovery=self.recovery.state(),
                arm=self.arm,
                stage=self.stage,
                stop_results=dict(self.stops),
            )

    def _leases(self):
        return {
            s["device"]
            for s in self.service.console.control(BENCH)
            if s["mine"] and s["state"] == "held"
        }

    def take(self, page):
        with self.lock:
            if self.holder or self.busy_control or self.active():
                raise ServiceError(409, "Chip Transfer already has a controller or an active run.")
            if not self.available():
                raise ServiceError(503, "Chip Transfer is unavailable.")
            self.busy_control = True
        try:
            if not self.demo:
                if any(
                    s["device"] in DEVICES and not s["mine"]
                    for s in self.service.console.control(BENCH)
                ):
                    raise ServiceError(
                        409, "Release separate robot, stage and vision controls first."
                    )
                prior = self._leases()
                try:
                    for name in DEVICES:
                        self.service.console.take(name, BENCH)
                except Exception:
                    for name in self._leases() - prior:
                        self.service.console.release(name, BENCH)
                    raise
            with self.lock:
                self.holder = page
                self.beat = time.monotonic()
                self.generation += 1
                generation = self.generation
                self.revision += 1
        finally:
            with self.lock:
                self.busy_control = False
        background(self.watch, page, generation)

    def release(self, page):
        with self.lock:
            self.check_owner(page)
            if self.active():
                raise ServiceError(409, "Stop the active transfer before releasing control.")
            if self.run["held"] is True or self.run["chip_at"] == "cup":
                raise ServiceError(
                    409, "The cup may hold a chip. Review the transfer before release."
                )
            self.busy_control = True
            self.holder = None
            if self.frame and self.frame["kind"] == "tray" and not self.run["direction"]:
                self.frame = self.image = None
            self.revision += 1
        try:
            if not self.demo:
                self.service.console.release_all(BENCH)
        finally:
            with self.lock:
                self.busy_control = False

    def watch(self, page, generation):
        while True:
            time.sleep(0.25)
            with self.lock:
                if self.holder != page or self.generation != generation:
                    return
                expired = time.monotonic() - self.beat > BEAT_TIMEOUT_S
                lost = set() if self.demo else set(DEVICES) - self._leases()
                if self.active() and self.run["phase"] == "collision_setup":
                    lost.discard("robot")
                if not expired and not lost:
                    continue
                working = self.active()
                if working:
                    self.cancel("Control or browser heartbeat lost.")
                    continue
                # Leave a possibly held chip to the existing operator recovery path.
                if self.blocked():
                    self.holder = None
                    self.revision += 1
                    return
            try:
                self.release(page)
            except ServiceError:
                continue
            return

    def check_owner(self, page):
        if self.holder != page or self.busy_control:
            raise ServiceError(409, "Take Chip Transfer control first.")

    def admit(self, device, *, setup=False):
        """Fence late worker requests after a stop or operator loss."""
        with self.lock:
            if (
                device not in DEVICES
                or self.abort.is_set()
                or not self.holder
                or self.run["status"] != "running"
                or self.run["phase"] == "agent_review"
                or time.monotonic() - self.beat > BEAT_TIMEOUT_S
                or (setup and (device != "robot" or self.run["phase"] != "collision_setup"))
            ):
                raise ServiceError(409, "Chip Transfer no longer owns this operation.")
            # The private worker can spend time reading sensors after the agent
            # replies. Revalidate before the first command starts its routine.
            if self.authorize_recovery and device in ("stage", "robot"):
                if not self.recovery.signed(self.service, self.session):
                    raise ServiceError(409, "The original Account session ended.")
                self.authorize_recovery = False

    def update(self, event):
        with self.lock:
            if self.abort.is_set() or not self.active():
                return
            if event.get("incident"):
                self.recovery.program(self.run, event["incident"])
            for key in ("phase", "held", "chip_at"):
                if key in event:
                    self.run[key] = event[key]
            self.arm = event.get("arm", self.arm)
            self.stage = event.get("stage", self.stage)
            if event.get("message") or event.get("phase"):
                self.run["message"] = event.get("message") or event["phase"].replace("_", " ")
                self.event(self.run["message"])

    def action(self, page, name, data, origin, *, heartbeat_generation=None):
        if name == "take":
            return self.take(page)
        if name == "release":
            return self.release(page)
        if name == "stop":
            return self.cancel("Stopped by operator.")
        session = (
            chip_advice.begin(self.service)
            if name in ("start", "inspect", "tray", "prepare", "resume")
            else None
        )
        with self.lock:
            self.check_owner(page)
            if name == "heartbeat":
                now = time.monotonic()
                if now - self.beat > BEAT_TIMEOUT_S or (
                    heartbeat_generation is not None and heartbeat_generation != self.generation
                ):
                    raise ServiceError(409, "Chip Transfer control expired or changed.")
                self.beat = now
                if not self.demo:
                    self.service.console.touch(BENCH)
                return self.generation
            if self.active() or self.stopping:
                raise ServiceError(409, "Wait for the current transfer or stop result.")
            if not self.demo and self._leases() != set(DEVICES):
                raise ServiceError(409, "Device control changed. Take control again.")
            if name == "recovery":
                if type(data.get("enabled")) is not bool:
                    raise ServiceError(400, "Choose whether to enable AI recovery.")
                self.recovery.log("set_enabled", data["enabled"])
                if self.recovery.error:
                    raise ServiceError(503, self.recovery.error)
                self.recovery.enabled = data["enabled"]
                self.revision += 1
                return
            if name == "record":
                if not self.demo:
                    background(self.read_record, self.revision)
                elif self._can_recover_demo():
                    recovered = self.bench.manual_recovery()
                    self.arm, self.stage = recovered["arm"], recovered["stage"]
                    self.token = None
                    self.run.update(
                        chip_at=recovered["chip_at"],
                        held=recovered["held"],
                        recorded_at=stamp(),
                        advice=None,
                        message="Simulated manual recovery. The chip is back on the tray.",
                    )
                    self.event(self.run["message"])
                    self.revision += 1
                return
            if name == "reset":
                if self.run["held"] or self.run["chip_at"] == "cup":
                    raise ServiceError(409, "The cup may hold a chip. Keep the recovery record.")
                self.event("Operator selected New transfer.")
                self.run = {
                    **idle(),
                    "chip_at": self.run["chip_at"],
                    "recorded_at": self.run.get("recorded_at"),
                }
                self.frame = self.image = self.token = None
                self.previous_frame = self.previous_image = None
                self.recovery.reset()
                self.revision += 1
                self.save()
                return
            if name in {"start", "resume", "prepare"} and data.get("revision") != self.revision:
                raise ServiceError(409, "The transfer changed. Review the current view.")
            if name not in {"resume", "inspect"} and self.blocked():
                raise ServiceError(409, "Inspect the last transfer and chip location first.")
            payload = {}
            direction = None
            if name == "start":
                direction = data.get("direction")
                if direction not in ("in", "out"):
                    raise ServiceError(400, "Choose a transfer direction.")
                if direction == "out" and any(
                    data.get(k) is not None for k in ("selection", "frame")
                ):
                    raise ServiceError(400, "Transfer out does not take a tray selection.")
                if direction == "in":
                    frame = self.frame
                    number = data.get("selection")
                    if not (
                        frame
                        and frame["kind"] == "tray"
                        and frame["id"] == data.get("frame")
                        and type(number) is int
                    ):
                        raise ServiceError(409, "Select a chip in the current tray image.")
                    chips = [chip for chip in frame["chips"] if chip["id"] == number]
                    if len(chips) != 1:
                        raise ServiceError(409, "Select one available chip.")
                    payload["chip"] = chips[0]
                name = direction
            if name == "resume":
                if not self.run["resume_allowed"] or self.token is None:
                    raise ServiceError(409, "This run cannot resume.")
                direction = self.run["direction"]
                payload = {"direction": direction, "token": self.token}
                self.event("Operator requested the permitted resume.")
                self.started = time.monotonic() - self.run["elapsed_s"]
            elif name == "inspect" and (self.blocked() or self.run["resume_allowed"]):
                # A stationary recheck must never erase evidence, occupancy or a resume token.
                self.event("Operator requested another crucible image.")
            else:
                old = self.run
                self.recovery.reset()
                self.session = session
                self.previous_frame = self.previous_image = None
                self.run = idle()
                self.run.update(
                    id=uuid.uuid4().hex,
                    started_at=stamp(),
                    selection=data.get("selection"),
                    direction=direction,
                    chip_at=old["chip_at"],
                    held=old["held"],
                    recorded_at=old.get("recorded_at"),
                )
                self.run["signer"] = self.session.get("signer")
                self.run["ai_enabled"] = self.recovery.enabled and bool(self.session.get("active"))
                self.event("Requested " + name + ".")
                if name != "in":
                    self.frame = self.image = None
            # Manual continuation from a different browser must not spend the
            # original operator's subscription. Keep manual recovery available.
            if "browser" in self.session and (
                self.session["browser"] != session.get("browser")
                or self.session["session_id"] != session.get("session_id")
            ):
                self.session = {}
                self.run["ai_enabled"] = False
            previous = (
                copy.deepcopy(self.run)
                if name == "inspect" and (self.blocked() or self.run["resume_allowed"])
                else None
            )
            self.run.update(
                status="running",
                action=name,
                phase="starting",
                message="Starting…",
                resume_allowed=False,
                advice=None,
                code="",
            )
            self.revision += 1
            if name != "resume":
                self.started = time.monotonic()
            self.stops = {}
            self.abort = threading.Event()
            self.authorize_recovery = False
            try:
                self.save()
            except OSError as exc:
                self.unknown()
                raise ServiceError(503, "Cannot save transfer state. No motion requested.") from exc
            if name in ("in", "out"):
                self.recovery.log("track", self.run)
            if name == "resume":
                self.recovery.step(
                    self.run,
                    self.recovery.current,
                    "operator",
                    "resume",
                    "Operator requested one native resume.",
                    "pending",
                )
            background(self.execute, name, payload, origin, previous)

    def set_frame(self, frame):
        image = frame["image"]
        if not isinstance(image, bytes) or not image.startswith(b"\xff\xd8"):
            raise ValueError("Invalid transfer frame.")
        self.image = image
        key = uuid.uuid4().hex
        self.frame = dict(
            id=key,
            kind=frame["kind"],
            time=stamp(),
            chips=frame.get("chips", []),
            url="/api/console/ws/sample-transfer/chip/frame/" + key,
        )

    def execute(self, action, payload, origin, previous, *, automatic=False):
        try:
            result = self.bench.run(action, payload, self.update, self.abort.is_set)
        except Exception:
            result = {"status": "unknown"}
        with self.lock:
            recovery = self.recovery
            self.authorize_recovery = False
            self.run["elapsed_s"] = round(time.monotonic() - self.started, 1)
            try:
                if result.get("frame"):
                    if action == "in" and result.get("code") == "CHIP_CHANGED" and self.frame:
                        self.previous_frame = {k: self.frame[k] for k in ("id", "time", "url")}
                        self.previous_image = self.image
                    self.set_frame(result["frame"])
                if previous:
                    self.run = previous
                    self.run["message"] = result.get("message") or "Inspection unavailable."
                    if self.abort.is_set():
                        self.run.update(resume_allowed=False, message="Inspection cancelled.")
                elif result.get("status") not in ("done", "stopped"):
                    self.unknown()
                    if result.get("code"):
                        self.run["code"] = result["code"]
                        self.event(result.get("message", "Bench reported an unknown outcome."))
                elif self.abort.is_set():
                    self.run.update(status="stopped", code="CANCELLED", resume_allowed=False)
                    for key in ("held", "chip_at"):
                        if key in result:
                            self.run[key] = result[key]
                else:
                    self.run.update(
                        {
                            k: result[k]
                            for k in ("status", "code", "message", "held", "chip_at", "result")
                            if k in result
                        }
                    )
                    self.arm = result.get("arm", self.arm)
                    self.stage = result.get("stage", self.stage)
                    self.token = result.get("token")
                    self.run["resume_allowed"] = bool(
                        action in ("in", "out")
                        and self.run["status"] == "stopped"
                        and result.get("resume_allowed") is True
                        and self.token is not None
                    )
                if (
                    action == "in"
                    and not result.get("frame")
                    and self.frame
                    and self.frame["kind"] == "tray"
                ):
                    self.frame = self.image = None
                if action in ("in", "out", "resume"):
                    self.run["recorded_at"] = stamp()
                    if self.run["status"] == "done":
                        self.check_evidence()
                self.event(self.run["message"])
                self.save()
            except (OSError, ValueError, TypeError, KeyError):
                self.unknown()
            self.revision += 1
            run = self.run
            interrupted = self.abort.is_set() or run["code"] in ("CANCELLED", "CONTROL_LOST")
            if previous or action == "resume":
                handler = "ai" if automatic else "operator"
                outcome = (
                    "unknown"
                    if result.get("status") not in ("done", "stopped") or run["status"] == "unknown"
                    else "failed"
                )
                if (
                    result.get("status") == "done"
                    and not interrupted
                    and run["status"] != "unknown"
                ):
                    outcome = "review" if previous or run.get("review_required") else "resolved"
                solution = (
                    "Stationary inspection only. No pickup."
                    if previous
                    else "Resume alignment once."
                )
                if automatic:
                    solution = run.get("recovery", {}).get("solution") or solution
                    usage = {k: run["recovery"].get(k) for k in ("tokens", "cost")}
                recovery.step(
                    run,
                    recovery.current,
                    handler,
                    "recheck" if previous else "resume",
                    solution,
                    outcome,
                    run["message"],
                )
                if automatic:
                    run["recovery"].update(usage)
                    run["advice"] = None
                if previous:
                    self.save()
                    return
            recovery.record_result(run, result, interrupted=interrupted)
            if interrupted or (run["status"] == "done" and not run.get("review_required")):
                return
            if not run.get("ai_enabled") or recovery.error or not self.session.get("session_id"):
                reason = recovery.error or (
                    "AI recovery is off."
                    if not recovery.enabled
                    else "No active Account session at start."
                )
                run["advice"] = dict(
                    source="operator",
                    choice="review",
                    message=reason + " Review the transfer manually.",
                )
                recovery.step(
                    run,
                    recovery.current,
                    "operator",
                    "review",
                    run["advice"]["message"],
                    "unknown" if run["status"] == "unknown" else "review",
                )
                self.save()
                return
            question = recovery.question(run, result, action in ("in", "out"))
            saved = copy.deepcopy(run)
            revision, session = self.revision, self.session
            run.update(
                status="running",
                phase="agent_review",
                message="AI is reviewing the transfer.",
                resume_allowed=False,
            )
            self.event(run["message"])
        # No device command is in flight. Keep Stop and the browser heartbeat responsive.
        try:
            reply = recovery.ask(self.service, session, origin, question)
        except Exception:
            reply = dict(
                choice="review",
                source="operator",
                message="Agent unavailable. Inspect the transfer.",
            )
        with self.lock:
            if self.revision != revision or self.run is not run:
                return
            self.run = saved
            saved["elapsed_s"] = round(time.monotonic() - self.started, 1)
            self.revision += 1
            choice = reply["choice"]
            handler = (
                "operator" if reply["source"] == "operator" and "tokens" not in reply else "ai"
            )
            try:
                authorized = bool(
                    self.holder
                    and not self.abort.is_set()
                    and not self.busy_control
                    and time.monotonic() - self.beat <= BEAT_TIMEOUT_S
                    and (self.demo or self._leases() == set(DEVICES))
                    and recovery.signed(self.service, session)
                    and (
                        reply["source"] == "agent"
                        or (self.demo and reply["source"] == "simulation")
                    )
                )
            except Exception:
                authorized = False
            perform = authorized and choice in ("resume", "recheck")
            if self.abort.is_set():
                saved["resume_allowed"] = False
                saved["message"] = "Stopped during AI review. No recovery started."
            detail = "" if authorized else "No action taken. Check the session and control."
            saved["advice"] = (
                reply
                if authorized
                else dict(
                    source="operator",
                    choice="review",
                    message=reply["message"] if reply["source"] == "operator" else detail,
                )
            )
            recovery.step(
                saved,
                recovery.current,
                handler,
                choice,
                reply["message"],
                "pending" if perform else ("unknown" if saved["status"] == "unknown" else "review"),
                detail,
                tokens=reply.get("tokens", 0),
                cost=reply.get("cost"),
            )
            self.event(saved["advice"]["message"])
            recovery.log("track", saved)
            if not perform or recovery.error:
                self.save()
                return
            if choice == "resume":
                name, previous = "resume", None
                payload = dict(token=self.token, direction=saved["direction"], automatic=True)
                self.token = None
            else:
                name, previous, payload = "inspect", copy.deepcopy(saved), {"automatic": True}
            saved.update(
                status="running",
                action=name,
                phase="agent_" + choice,
                message="AI requested one " + choice + ".",
                resume_allowed=False,
                code="",
                advice=None,
            )
            self.event(saved["message"])
            self.authorize_recovery = choice == "resume"
            try:
                self.save()
            except OSError:
                self.unknown()
                recovery.step(
                    saved,
                    recovery.current,
                    "program",
                    choice,
                    "Cannot save transfer state. No recovery sent.",
                    "unknown",
                )
                return
        self.execute(name, payload, origin, previous, automatic=True)

    def check_evidence(self):
        result = self.run["result"]
        if self.run["direction"] == "in":
            placed = result.get("placed") or {}
            gaps = placed.get("gap_to_rims_mm") or {}
            if (
                not self.frame
                or self.frame["kind"] != "placement"
                or not (
                    all(gaps.get(side) is not None for side in ("-Y", "+Y"))
                    and placed.get("yaw_to_arm_x_deg") is not None
                )
            ):
                self.run.update(
                    review_required=True,
                    message="Placement evidence is incomplete. Check the chip in the crucible.",
                )
        elif not result.get("tray_place"):
            self.run.update(
                review_required=True,
                message="Tray release coordinates unavailable. Check the tray.",
            )

    def cancel(self, message="Transfer stopped.", *, external=False, other_than=None):
        with self.lock:
            if not self.active():
                if self.holder:
                    self.revision += 1
                return False
            if self.abort.is_set():
                return False
            self.abort.set()
            self.run.update(status="stopping", message=message, resume_allowed=False)
            self.event(message)
            if not external:
                self.stops = {name: "pending" for name in ("robot", "stage") if name != other_than}
                self.stopping = set(self.stops)
                for name in self.stops:
                    background(self.stop_device, name)
            return True

    def stop_device(self, name):
        try:
            outcome = "confirmed" if self.demo else self.service.console.stop(name)["outcome"]
        except Exception:
            outcome = "unknown"
        with self.lock:
            self.stops[name] = outcome
            self.stopping.discard(name)
