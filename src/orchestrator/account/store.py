"""One local database for all Console processes on a host."""

import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from ..agent_connect.credential_protection import (
    CredentialProtectionError,
    WindowsCredentialProtector,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS store (
    id INTEGER PRIMARY KEY CHECK(id=1), marker BLOB NOT NULL, version INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0, last_session_at REAL
);
CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
    secret BLOB NOT NULL, masked_key TEXT NOT NULL, added_by TEXT NOT NULL,
    created_at REAL NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, revision INTEGER DEFAULT 1,
    last_test_at REAL, test_status TEXT, last_test_id TEXT
);
CREATE TABLE IF NOT EXISTS session (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), id TEXT UNIQUE NOT NULL,
    user_id TEXT REFERENCES users, user_name TEXT NOT NULL,
    profile_id TEXT REFERENCES profiles, profile_name TEXT NOT NULL,
    started_at REAL NOT NULL, expires_at REAL, origin TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY, at REAL, session_id TEXT, user_id TEXT, user_name TEXT,
    profile_id TEXT, profile_name TEXT, model TEXT, operation TEXT, origin TEXT,
    status TEXT, input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
    cache_write_tokens INTEGER, cost_usd REAL, duration_ms INTEGER, simulated INTEGER
);
CREATE INDEX IF NOT EXISTS request_time ON requests(at);
CREATE INDEX IF NOT EXISTS request_session ON requests(session_id);
CREATE INDEX IF NOT EXISTS pending_requests ON requests(at) WHERE status='running';
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, at REAL, actor TEXT, origin TEXT, event TEXT,
    detail TEXT, session_id TEXT
);
CREATE INDEX IF NOT EXISTS event_time ON events(at);
CREATE TRIGGER IF NOT EXISTS event_version AFTER INSERT ON events
BEGIN UPDATE store SET version=version+1; END;
"""


class StoreError(Exception):
    """Account storage is not available. Do not reset existing credentials."""


def _cipher(path, marker, simulated):
    # Bind the database to this key and mode, including when two servers start together.
    expected = b"account-simulated" if simulated else b"account-live"
    try:
        protector = WindowsCredentialProtector() if os.name == "nt" else None
        if marker is None and not path.exists():
            raw = Fernet.generate_key()
            protected = protector.protect(raw) if protector else raw
            with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
                file.write(protected)
        if os.name == "posix" and path.stat().st_mode & 0o077:
            raise StoreError
        protected = path.read_bytes()
        cipher = Fernet(protector.unprotect(protected) if protector else protected)
        if marker is not None and cipher.decrypt(marker[0]) != expected:
            raise StoreError
        return cipher, cipher.encrypt(expected)
    except (OSError, InvalidToken, ValueError, CredentialProtectionError) as exc:
        raise StoreError from exc


class AccountStore:
    def __init__(self, directory, *, simulated, key_path=None):
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = root / "account.sqlite3"
        key = Path(key_path) if key_path else root / "account.key"
        with closing(self._connect()) as db:
            if os.name == "posix":
                self.path.chmod(0o600)
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
            marker = db.execute("SELECT marker FROM store").fetchone()
            self.cipher, encrypted = _cipher(key, marker, simulated)
            if marker is None:
                db.execute("INSERT INTO store(id,marker) VALUES(1,?)", (encrypted,))
            # Keep the original route for pre-selector profiles, including a signed session.
            columns = {row["name"] for row in db.execute("PRAGMA table_info(profiles)")}
            for name, declaration in (
                ("model", "TEXT NOT NULL DEFAULT 'anthropic/claude-opus-5-5'"),
                ("provider", "TEXT NOT NULL DEFAULT 'token_station'"),
                ("owner_id", "TEXT REFERENCES users(id)"),
                ("browser_digest", "TEXT"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE profiles ADD COLUMN {name} {declaration}")
            db.commit()

    def _connect(self):
        db = sqlite3.connect(self.path, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self, *, write=True):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def encrypt(self, key):
        return self.cipher.encrypt(key.encode("ascii"))

    def decrypt(self, secret):
        try:
            return self.cipher.decrypt(secret).decode("ascii")
        except (ValueError, InvalidToken) as exc:
            raise StoreError from exc
