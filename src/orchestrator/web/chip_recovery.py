"""Chip Transfer only. Keep the log separate from control and the one-use resume token."""

import sqlite3
from importlib.metadata import PackageNotFoundError, version

from .. import chip_advice
from ..chip_history import ChipHistory

RULES = "chip-recovery-1"
try:
    VERSION = version("mg400")
except PackageNotFoundError:
    VERSION = "development"

_LOG_ERROR = "Chip Transfer history unavailable. Check local storage. AI recovery is paused."
_ERRORS = (OSError, sqlite3.Error, ValueError, OverflowError)


class Recovery:
    def __init__(self, directory, demo):
        self.demo = demo
        self.history = None
        self.error = ""
        self.enabled = False
        self.reset()
        try:
            self.history = ChipHistory(directory)
            self.history.interrupted()
            self.enabled = self.history.enabled()
        except _ERRORS:
            self.error = _LOG_ERROR

    def reset(self):
        self.corrections = {}
        self.failure = None
        self.current = None
        self.pending = {}

    def log(self, method, *args, **kwargs):
        # A storage failure must not erase bench state or prevent Stop.
        if self.history is not None:
            try:
                return getattr(self.history, method)(*args, **kwargs)
            except _ERRORS:
                self.error = _LOG_ERROR
        return None

    def state(self):
        return dict(enabled=self.enabled, rules_version=RULES, error=self.error)

    def incident(self, run, **kwargs):
        info = dict(run, simulated=self.demo, version=VERSION, rule_version=RULES)
        return self.log("incident", info, **kwargs)

    def step(self, run, key, handler, action, solution, outcome, detail="", **usage):
        step = dict(
            handler=handler,
            action=action,
            solution=solution,
            outcome=outcome,
            detail=detail,
            **usage,
        )
        if key is not None:
            self.log("step", key, **step)
        run["recovery"] = step

    def program(self, run, event):
        action = event["action"]
        if action not in self.corrections:
            self.corrections[action] = self.incident(
                run,
                code=event["code"],
                message=event["message"],
                snapshot=event.get("snapshot"),
                handler="program",
                outcome="pending",
            )
        if event["outcome"] == "pending":
            self.pending[action] = event["solution"]
        else:
            self.pending.pop(action, None)
            if event["outcome"] in ("failed", "unknown"):
                self.failure = (event["code"], self.corrections[action])
        self.step(
            run,
            self.corrections[action],
            "program",
            action,
            event["solution"],
            event["outcome"],
            event.get("detail", ""),
        )

    def record_result(self, run, result, *, interrupted=False):
        for action, solution in self.pending.items():
            self.step(
                run,
                self.corrections[action],
                "program",
                action,
                solution,
                "unknown",
                "The correction did not return a confirmed result.",
            )
        self.pending.clear()
        self.log("track", run)
        if run["status"] == "done" and not run.get("review_required"):
            return
        code = run.get("code") or (
            "EVIDENCE_INCOMPLETE" if run.get("review_required") else "OUTCOME_UNKNOWN"
        )
        if self.failure and self.failure[0] == code:
            self.current = self.failure[1]
            self.failure = None
            return
        frame = result.get("frame") or {}
        self.current = self.incident(
            run,
            code=code,
            message=run["message"],
            snapshot=result.get("snapshot"),
            image=frame.get("image"),
            outcome="unknown" if run["status"] == "unknown" else "review",
        )
        if interrupted:
            self.step(
                run,
                self.current,
                "operator",
                "stop",
                "Check the arm, cup and chip before continuing.",
                "unknown" if run["status"] == "unknown" else "review",
                run["message"],
            )

    def question(self, run, result, allow_action):
        """Never infer motion permission from a code, a picture or a model response."""
        code, phase = run["code"], run["phase"]
        loading = run["direction"] == "in"
        resume = (
            allow_action
            and run["status"] == "stopped"
            and run["resume_allowed"]
            and result.get("auto_resume_allowed") is True
            and (
                (
                    loading
                    and phase == "place"
                    and code in {"SERVO", "HELD_READING"}
                    and run["held"] is True
                    and run["chip_at"] == "cup"
                )
                or (
                    not loading
                    and phase == "recover"
                    and code in {"SERVO", "CUP_READING"}
                    and run["held"] is False
                    and run["chip_at"] == "trench"
                )
            )
        )
        recheck = (
            allow_action
            and run["status"] == "stopped"
            and run["direction"] == "out"
            and phase == "trench_reference"
            and code in {"NO_TRENCH_CHIP", "CAMERA_VIEW", "TRENCH_DETECT"}
            and run["held"] is False
            and run["chip_at"] != "cup"
        )
        return dict(
            triage=True,
            outcome="stopped" if run.get("review_required") else run["status"],
            code=code or "EVIDENCE_INCOMPLETE",
            phase=phase,
            direction=run["direction"],
            held=run["held"],
            chip_at=run["chip_at"],
            corrections=list(self.corrections),
            snapshot=result.get("snapshot"),
            resume_allowed=resume,
            recheck_allowed=recheck,
        )

    @staticmethod
    def signed(service, session):
        try:
            return (
                bool(session.get("session_id"))
                and service.agent_api.active_session_id() == session["session_id"]
            )
        except Exception:
            return False

    def ask(self, service, session, origin, evidence):
        reply = chip_advice.advise(service, session, origin, evidence)
        choice = reply["choice"]
        if (
            choice == "resume"
            and not evidence["resume_allowed"]
            or choice == "recheck"
            and not evidence["recheck_allowed"]
        ):
            return dict(
                source="operator",
                choice="review",
                message="This action is unavailable. Inspect the transfer.",
            )
        return reply
