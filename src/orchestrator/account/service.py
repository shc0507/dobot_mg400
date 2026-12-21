"""Account management, atomic signer sessions and usage attribution."""

import re
import secrets
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from datetime import date
from uuid import uuid4

from . import claude_code, gateway, reports
from .store import AccountStore

STATION = "token_station"
CLAUDE = "claude_code"
PROVIDERS = {STATION: ("Token Station", gateway), CLAUDE: ("Claude Code", claude_code)}


class AccountError(Exception):
    def __init__(self, message, code="invalid_request", status=400):
        super().__init__(message)
        self.code = code
        self.status = status


def _conflict(message):
    raise AccountError(message, "conflict", 409)


def _name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 64 or not value.isprintable():
        raise AccountError("Use 1 to 64 printable characters for the name.")
    name = value.strip()
    if re.search(r"(?:gw-|sk-ant-)[!-~]{5,}", name, re.IGNORECASE):
        raise AccountError("Keep API keys and tokens out of names.")
    return name, unicodedata.normalize("NFKC", name).casefold()


def _id(data, field):
    value = data.get(field)
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{32}", value):
        raise AccountError(f"Select a valid {field.removesuffix('_id')}.")
    return value


def _user(db, data, field="actor_id"):
    row = db.execute("SELECT * FROM users WHERE id=?", (_id(data, field),)).fetchone()
    if row is None or (field == "actor_id" and row["archived"]):
        _conflict("Select a current name from the directory.")
    return row


def _profile(db, data):
    row = db.execute("SELECT * FROM profiles WHERE id=?", (_id(data, "profile_id"),)).fetchone()
    revision = data.get("revision")
    if row is None or type(revision) is not int or revision != row["revision"]:
        _conflict("This key profile has changed. Select the current version.")
    return row


def _provider(value):
    if not isinstance(value, str) or value not in PROVIDERS:
        raise AccountError("Select Token Station or Claude Code.")
    return value


def _model(provider, value):
    if not isinstance(value, str) or value not in PROVIDERS[provider][1].MODELS:
        code = "claude_invalid_model" if provider == CLAUDE else "invalid_model"
        raise AccountError(str(gateway.GatewayError(code)), code)
    return value


def _public(row, browser):
    """Keep the browser binding internal, including on the shared status route."""
    result = dict(row)
    digest = result.pop("browser_digest")
    if result["provider"] == CLAUDE:
        result["personal_access"] = bool(
            browser and digest and secrets.compare_digest(digest, browser)
        )
    else:
        result.pop("owner_id")
    return result


def _check_owner(profile, browser, actor_id):
    if profile["provider"] == CLAUDE and (
        not browser
        or not profile["browser_digest"]
        or not secrets.compare_digest(profile["browser_digest"], browser)
        or profile["owner_id"] != actor_id
    ):
        raise AccountError(
            "Use your own Claude Code profile in the browser that saved it.",
            "personal_profile",
            403,
        )


def _expiry(data, now):
    minutes = data.get("duration_minutes", 60)
    if minutes is None:
        return None
    if type(minutes) is not int or not 1 <= minutes <= 525600:
        raise AccountError("Select 1 to 525600 minutes or Unlimited.")
    return now + minutes * 60


def _event(db, now, actor, origin, action, detail, session_id=None):
    db.execute(
        "INSERT INTO events(at,actor,origin,event,detail,session_id) VALUES(?,?,?,?,?,?)",
        (now, actor, origin, action, detail, session_id),
    )


def _end(db, now, session, actor, origin, reason):
    db.execute("DELETE FROM session")
    _event(
        db,
        now,
        actor,
        origin,
        reason,
        f"{session['user_name']} · {session['profile_name']}",
        session["id"],
    )


def _session(db, now, browser):
    row = db.execute(
        "SELECT s.*,p.model,p.provider,p.owner_id,p.browser_digest "
        "FROM session AS s JOIN profiles AS p ON p.id=s.profile_id"
    ).fetchone()
    if row is None:
        return None
    session = _public(row, browser)
    del session["singleton"]
    if session["expires_at"] is not None and now >= session["expires_at"]:
        _end(db, session["expires_at"], session, "System", "System", "expired")
        return None
    return session


def _recover_interrupted(db, now):
    # A crashed process cannot finalize its request. Never resend an unknown outcome.
    cutoff = now - gateway.TIMEOUT_S - 15
    rows = db.execute(
        "SELECT * FROM requests WHERE status='running' AND at<?", (cutoff,)
    ).fetchall()
    for row in rows:
        db.execute("UPDATE requests SET status='interrupted' WHERE id=?", (row["id"],))
        db.execute(
            "UPDATE profiles SET test_status='interrupted' WHERE last_test_id=?", (row["id"],)
        )
        _event(
            db,
            now,
            row["user_name"],
            row["origin"],
            "request_finished",
            row["operation"] + " · interrupted",
            row["session_id"],
        )


def _directory(db, now, origin, action, data, session):
    actor = _user(db, data)["name"] if "actor_id" in data else "Console"
    if action == "user_add":
        name, normalized = _name(data.get("name"))
        db.execute(
            "INSERT INTO users(id,name,normalized) VALUES(?,?,?)", (uuid4().hex, name, normalized)
        )
        _event(db, now, actor, origin, action, name)
        return
    user = _user(db, data, "user_id")
    if session and session["user_id"] == user["id"]:
        _conflict("End the active session before changing its signer.")
    detail = user["name"]
    if action == "user_rename":
        name, normalized = _name(data.get("name"))
        db.execute(
            "UPDATE users SET name=?,normalized=? WHERE id=?", (name, normalized, user["id"])
        )
        detail += " → " + name
    else:
        db.execute("UPDATE users SET archived=? WHERE id=?", (action == "user_archive", user["id"]))
    _event(db, now, actor, origin, action, detail)


def _sign(db, now, origin, action, data, session, actor, browser):
    if action == "activate":
        if session is not None:
            _conflict("Another session is active. End it before signing in.")
        profile = _profile(db, data)
        _check_owner(profile, browser, actor["id"])
        if not profile["enabled"]:
            _conflict("Enable this key profile first.")
        session_id = uuid4().hex
        expiry = _expiry(data, now)
        db.execute(
            "INSERT INTO session VALUES(1,?,?,?,?,?,?,?,?)",
            (
                session_id,
                actor["id"],
                actor["name"],
                profile["id"],
                profile["name"],
                now,
                expiry,
                origin,
            ),
        )
        detail = profile["name"]
    else:
        if not session or _id(data, "session_id") != session["id"]:
            _conflict("This session has ended. Check the current signer.")
        if action == "disable":
            _end(db, now, session, actor["name"], origin, "disable")
            return
        if actor["id"] != session["user_id"]:
            _conflict("Only the current signer can renew this session.")
        if not session.get("personal_access", True):
            _conflict("Renew Claude Code in the browser that saved the profile.")
        expiry = _expiry(data, now)
        if session["expires_at"] is None or (
            expiry is not None and expiry <= session["expires_at"]
        ):
            _conflict("Select a duration longer than the time remaining.")
        session_id = session["id"]
        detail = session["profile_name"]
        db.execute("UPDATE session SET expires_at=?", (expiry,))
    db.execute("UPDATE users SET last_session_at=? WHERE id=?", (now, actor["id"]))
    duration = "Unlimited" if expiry is None else f"{int((expiry - now) / 60)} min"
    _event(db, now, actor["name"], origin, action, f"{detail} · {duration}", session_id)


class AccountService:
    """The two Console processes use the same directory and encryption key."""

    def __init__(self, directory, *, simulated=False, key_path=None, clock=time.time):
        self.store = AccountStore(directory, simulated=simulated, key_path=key_path)
        self.simulated = simulated
        self.clock = clock

    @contextmanager
    def _transaction(self, browser=None):
        with self.store.transaction() as db:
            now = self.clock()
            session = _session(db, now, browser)
            _recover_interrupted(db, now)
            # Commit any expiry even if the following action is rejected.
            db.execute("SAVEPOINT action")
            try:
                yield db, now, session
            except AccountError:
                db.execute("ROLLBACK TO action")
                db.commit()
                raise

    def _status(self, db, now, session):
        version = db.execute("SELECT version FROM store").fetchone()[0]
        return dict(
            now=now,
            session=session,
            simulated=self.simulated,
            version=f"{date.fromtimestamp(now)}-{version}",
        )

    def status(self, *, browser=None):
        with self._transaction(browser) as args:
            return self._status(*args)

    def state(self, *, browser=None):
        with self._transaction(browser) as (db, now, session):
            state = self._status(db, now, session)
            profiles = db.execute(
                """SELECT id,name,enabled,masked_key,added_by,created_at,last_test_at,
                          test_status,revision,model,provider,owner_id,browser_digest
                     FROM profiles ORDER BY normalized"""
            )
            users = db.execute(
                "SELECT id,name,archived,last_session_at FROM users ORDER BY normalized"
            )
            state.update(
                provider=PROVIDERS[session["provider"] if session else STATION][0],
                providers=[
                    dict(id=pid, name=name, models=list(route.MODELS), default_model=route.MODEL)
                    for pid, (name, route) in PROVIDERS.items()
                ],
                model=session["model"] if session else gateway.MODEL,
                default_model=gateway.MODEL,
                models=list(gateway.MODELS),
                profiles=[
                    dict(_public(row, browser), enabled=bool(row["enabled"])) for row in profiles
                ],
                users=[dict(row, archived=bool(row["archived"])) for row in users],
                **reports.summary(db, now, session and session["id"]),
            )
            return state

    def report(self, kind, period):
        if kind not in ("usage", "activity"):
            raise AccountError("Select a report.")
        with self._transaction() as (db, now, _):
            try:
                return getattr(reports, kind)(db, now, period)
            except ValueError:
                raise AccountError("Select a valid report period.") from None

    def action(self, data, origin, *, browser=None):
        action = data.get("action")
        with self._transaction(browser) as (db, now, session):
            try:
                if action in ("user_add", "user_rename", "user_archive", "user_restore"):
                    _directory(db, now, origin, action, data, session)
                elif action in ("profile_add", "profile_edit", "profile_delete"):
                    self._profile_action(
                        db, now, origin, action, data, session, _user(db, data), browser
                    )
                elif action in ("activate", "extend", "disable"):
                    _sign(db, now, origin, action, data, session, _user(db, data), browser)
                else:
                    raise AccountError("Choose an Account action.")
            except sqlite3.IntegrityError:
                _conflict("That name is already in use. Check archived names too.")
        return self.state(browser=browser)

    def _credential(self, data, provider):
        prefix = "sk-ant-oat01-" if provider == CLAUDE else "gw-"
        if self.simulated and data.get("demo") is True and "key" not in data:
            return self.store.encrypt(prefix + "demo-" + uuid4().hex), prefix + "••••demo"
        key = data.get("key")
        if not isinstance(key, str) or not PROVIDERS[provider][1].KEY_PATTERN.fullmatch(key):
            if provider == CLAUDE:
                raise AccountError("Enter the token from claude setup-token.", "claude_auth")
            raise AccountError("Enter a Token Station key starting with gw- and no spaces.")
        return self.store.encrypt(key), prefix + "••••" + key[-4:]

    def _profile_action(self, db, now, origin, action, data, session, actor, browser):
        if action == "profile_add":
            provider = _provider(data.get("provider", STATION))
            personal = provider == CLAUDE
            if personal and not browser:
                raise AccountError("Save a Claude Code profile in your personal browser.")
            name, normalized = _name(data.get("name"))
            model = _model(provider, data.get("model", PROVIDERS[provider][1].MODEL))
            secret, masked = self._credential(data, provider)
            db.execute(
                """INSERT INTO profiles(
                       id,name,normalized,secret,masked_key,added_by,created_at,model,
                       provider,owner_id,browser_digest)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    uuid4().hex,
                    name,
                    normalized,
                    secret,
                    masked,
                    actor["name"],
                    now,
                    model,
                    provider,
                    actor["id"] if personal else None,
                    browser if personal else None,
                ),
            )
            _event(db, now, actor["name"], origin, action, f"{name} · {model}")
            return
        profile = _profile(db, data)
        provider = _provider(profile["provider"])
        if data.get("provider", provider) != provider:
            raise AccountError("Add a separate profile to change the provider.")
        pid = profile["id"]
        detail = profile["name"]
        active = session and session["profile_id"] == pid
        if action == "profile_delete":
            if active:
                _end(db, now, session, actor["name"], origin, "profile_deactivated")
            db.execute("DELETE FROM profiles WHERE id=?", (pid,))
        else:
            if data.get("enabled") is not False or set(data) - {
                "action",
                "actor_id",
                "profile_id",
                "revision",
                "enabled",
            }:
                _check_owner(profile, browser, actor["id"])
            name, normalized = _name(data.get("name", profile["name"]))
            model = _model(provider, data.get("model", profile["model"]))
            enabled = data.get("enabled", bool(profile["enabled"]))
            if type(enabled) is not bool:
                raise AccountError("Select enabled or disabled.")
            replace = "key" in data or data.get("demo") is True
            if active and (replace or not enabled):
                _end(db, now, session, actor["name"], origin, "profile_deactivated")
            if replace:
                secret, masked = self._credential(data, provider)
                db.execute(
                    "UPDATE profiles SET secret=?,masked_key=? WHERE id=?",
                    (secret, masked, pid),
                )
                detail += " · Key replaced"
            if replace or model != profile["model"]:
                db.execute(
                    "UPDATE profiles SET last_test_at=NULL,test_status=NULL,last_test_id=NULL "
                    "WHERE id=?",
                    (pid,),
                )
            if model != profile["model"]:
                detail += f" · {profile['model']} → {model}"
            if name != profile["name"]:
                detail += " → " + name
                db.execute("UPDATE session SET profile_name=? WHERE profile_id=?", (name, pid))
            if enabled != bool(profile["enabled"]):
                detail += " · Enabled" if enabled else " · Disabled"
            db.execute(
                "UPDATE profiles SET name=?,normalized=?,enabled=?,model=?,revision=revision+1 "
                "WHERE id=?",
                (name, normalized, enabled, model, pid),
            )
        _event(db, now, actor["name"], origin, action, detail)

    def _active(self, session_id):
        with self.store.transaction(write=False) as db:
            row = db.execute("SELECT expires_at FROM session WHERE id=?", (session_id,)).fetchone()
            return row is not None and (row[0] is None or self.clock() < row[0])

    def complete(self, *, session_id, origin, messages, operation, browser=None):
        """Only internal callers supply prompts. Never persist inputs, outputs or exceptions."""
        request_id = uuid4().hex
        with self._transaction(browser) as (db, now, session):
            if not session or session["id"] != session_id:
                raise AccountError("Sign in to enable the agent.", "session_inactive", 409)
            pid = session["profile_id"]
            provider = _provider(session["provider"])
            if provider == CLAUDE:
                if not session["personal_access"] or session["owner_id"] != session["user_id"]:
                    raise AccountError(
                        "Use your own Claude Code profile in this browser.", "personal_profile", 403
                    )
                if operation not in ("connection_test", "chip_transfer.review"):
                    raise AccountError(
                        "Claude Code is available for Chip Transfer error review only."
                    )
            model = _model(provider, session["model"])
            key = self.store.decrypt(
                db.execute(
                    "SELECT secret FROM profiles WHERE id=? AND enabled=1", (pid,)
                ).fetchone()[0]
            )
            db.execute(
                """INSERT INTO requests(id,at,session_id,user_id,user_name,profile_id,
                   profile_name,model,operation,origin,status,simulated)
                   VALUES(?,?,?,?,?,?,?,?,?,?,'running',?)""",
                (
                    request_id,
                    now,
                    session_id,
                    session["user_id"],
                    session["user_name"],
                    pid,
                    session["profile_name"],
                    model,
                    operation,
                    origin,
                    self.simulated,
                ),
            )
            if operation == "connection_test":
                db.execute(
                    "UPDATE profiles SET last_test_at=?,last_test_id=?,test_status='running' "
                    "WHERE id=?",
                    (now, request_id, pid),
                )
            _event(db, now, session["user_name"], origin, "request_started", operation, session_id)

        started = time.monotonic()
        route = PROVIDERS[provider][1]
        send = route.simulated_complete if self.simulated else route.complete
        result = {}
        try:
            result = send(key, messages, model=model, is_active=lambda: self._active(session_id))
            status = "ok"
        except gateway.GatewayError as error:
            status = error.code
        except Exception:
            status = "claude_failed" if provider == CLAUDE else "gateway_unavailable"
        elapsed = round(1000 * (time.monotonic() - started))
        with self._transaction() as (db, now, current):
            if not current or current["id"] != session_id:
                status = "session_inactive"
            db.execute(
                """UPDATE requests SET status=?,input_tokens=?,output_tokens=?,cache_read_tokens=?,
                   cache_write_tokens=?,cost_usd=?,duration_ms=? WHERE id=?""",
                (
                    status,
                    result.get("input_tokens"),
                    result.get("output_tokens"),
                    result.get("cache_read_tokens"),
                    result.get("cache_write_tokens"),
                    result.get("cost_usd"),
                    elapsed,
                    request_id,
                ),
            )
            db.execute(
                "UPDATE profiles SET test_status=? WHERE last_test_id=?", (status, request_id)
            )
            _event(
                db,
                now,
                session["user_name"],
                origin,
                "request_finished",
                f"{operation} · {status}",
                session_id,
            )
        if status != "ok":
            raise AccountError(
                str(gateway.GatewayError(status)),
                status,
                409 if status == "session_inactive" else 502,
            )
        return result
