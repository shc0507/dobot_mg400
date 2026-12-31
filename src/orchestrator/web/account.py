"""Account workspace. Only the fixed connection test can invoke the provider here."""

import hashlib
import os
import re
import secrets
import sqlite3
import threading
from pathlib import Path
from urllib.parse import urlsplit

from flask import Response, has_request_context, jsonify, request

from ..account import reports
from ..account.client import AgentAPI
from ..account.service import CLAUDE, AccountError, AccountService
from ..account.store import StoreError

_COOKIE = "mg400_personal_account"


def _digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _browser():
    if has_request_context():
        value = request.cookies.get(_COOKIE, "")
        if re.fullmatch("[a-f0-9]{64}", value):
            return _digest(value)
    return None


def _body():
    if not request.is_json or (request.content_length or 0) > 32768:
        raise AccountError("Send a small JSON object.")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise AccountError("Send a JSON object.")
    return body


def _origin():
    try:
        port = urlsplit(request.host_url).port
    except ValueError:
        port = None
    return str(port or (443 if request.is_secure else 80))


def register(blueprint, service):
    lock = threading.Lock()
    instance = None

    def account():
        nonlocal instance
        with lock:
            if instance is None:
                if getattr(service, "demo", False):
                    live = getattr(service, "live_account", False)
                    root = Path(service.temporary.name) / (
                        "account-live" if live else "account-demo"
                    )
                    instance = AccountService(root, simulated=not live)
                else:
                    directory = os.environ.get("MG400_ACCOUNT_DIR")
                    if not directory:
                        raise AccountError(
                            "Shared Account storage is not configured.", "not_configured", 503
                        )
                    instance = AccountService(
                        directory, key_path=os.environ.get("MG400_ACCOUNT_KEY_FILE")
                    )
            return instance

    service.agent_api = AgentAPI(account, browser=_browser)

    @blueprint.before_request
    def check_origin():
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
                raise AccountError("Use the Console origin for Account changes.", "origin", 403)

    @blueprint.after_request
    def private(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @blueprint.errorhandler(AccountError)
    def refusal(error):
        return jsonify(error=str(error), code=error.code), error.status

    @blueprint.errorhandler(OSError)
    @blueprint.errorhandler(sqlite3.Error)
    @blueprint.errorhandler(StoreError)
    def unavailable(error):
        return jsonify(
            error="Account storage is unavailable. Check the database and key file.",
            code="storage_unavailable",
        ), 503

    @blueprint.get("/status")
    def status():
        return jsonify(account().status(browser=_browser()))

    @blueprint.get("/state")
    def state():
        return jsonify(account().state(browser=_browser()))

    @blueprint.post("/action")
    def action():
        body = _body()
        browser = _browser()
        new_cookie = None
        if body.get("action") == "profile_add" and body.get("provider") == CLAUDE and not browser:
            new_cookie = secrets.token_hex(32)
            browser = _digest(new_cookie)
        response = jsonify(account().action(body, _origin(), browser=browser))
        if new_cookie:
            # Restrict the cookie to Console workspaces, including Chip Transfer.
            response.set_cookie(
                _COOKIE,
                new_cookie,
                max_age=365 * 86400,
                path=request.path.rsplit("/account/", 1)[0] + "/",
                httponly=True,
                samesite="Strict",
                secure=request.is_secure,
            )
        return response

    @blueprint.post("/test")
    def test_connection():
        body = _body()
        if set(body) != {"session_id"} or not isinstance(body["session_id"], str):
            raise AccountError("Select the current session for the connection test.")
        broker = account()
        session = broker.status(browser=_browser())["session"]
        service.agent_api.complete(
            session_id=body["session_id"],
            origin=_origin(),
            operation="connection_test",
            messages=[{"role": "user", "content": "Reply with OK only."}],
        )
        provider = "Claude Code" if session and session["provider"] == CLAUDE else "Token Station"
        return jsonify(
            message="Simulation complete." if broker.simulated else f"{provider} connected.",
            simulated=broker.simulated,
        )

    @blueprint.get("/usage", defaults={"kind": "usage"})
    @blueprint.get("/activity", defaults={"kind": "activity"})
    @blueprint.get("/usage.csv", defaults={"kind": "usage", "csv": True})
    @blueprint.get("/activity.csv", defaults={"kind": "activity", "csv": True})
    def report(kind, csv=False):
        data = account().report(kind, request.args.get("range", "month"))
        if not csv:
            return jsonify(data)
        return Response(
            reports.as_csv(data),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="account-{kind}.csv"'},
        )
