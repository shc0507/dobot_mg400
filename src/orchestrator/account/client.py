"""Server-side interface for prewritten Console functions using the signed Account."""

import re
from collections.abc import Callable

from .service import AccountError, AccountService


class AgentAPI:
    """Bind a task to its original signer without passing a key to the task."""

    def __init__(
        self,
        account: Callable[[], AccountService],
        *,
        browser: Callable[[], str | None] = lambda: None,
    ):
        self._account = account
        self.browser = browser

    def status(self) -> dict:
        """Read the active signer, expiry and session ID in the same transaction."""
        return self._account().status(browser=self.browser())

    def active_session_id(self) -> str:
        session = self.status()["session"]
        if not session:
            raise AccountError("Sign in to enable the agent.", "session_inactive", 409)
        return session["id"]

    def complete(
        self,
        *,
        session_id: str,
        operation: str,
        origin: str,
        messages: list[dict],
        browser: str | None = None,
    ) -> dict:
        """Return the completed response and usage. Use fixed labels in the activity log."""
        for label in (operation, origin):
            if not isinstance(label, str) or not re.fullmatch("[a-zA-Z0-9_.-]{1,64}", label):
                raise AccountError("Use an operation identifier and Console origin.")
        return self._account().complete(
            session_id=session_id,
            operation=operation,
            origin=origin,
            messages=messages,
            browser=browser if browser is not None else self.browser(),
        )
