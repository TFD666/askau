"""Operational store for conversation sessions (Point 9, Group B finding 13).

Backends (chosen by config, same interface):
  * SQLite  (default, "light mode"): one local file, no extra service. ASKAU_STATE_DIR (default ./state).
  * Postgres: set ASKAU_DATABASE_URL=postgresql://user:pass@host:5432/db (needs `psycopg`).

Session security:
  * The client holds a random 256-bit session token. The server stores only its SHA-256 hash, so a copy of the
    database or a log line can never be replayed as a bearer token.
  * Each session is bound to a hash of the client's User-Agent; a token presented from a different client
    fingerprint is treated as unknown and a fresh, empty session is issued (no history is exposed).
  * Expiry is enforced on every read (idle timeout and absolute lifetime), not lazily, plus a periodic sweeper.
  * Only redacted user text and truncated answers are stored (see api.chat); nothing else about the user.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time

IDLE_TTL = int(os.environ.get("ASKAU_SESSION_IDLE_S", str(30 * 60)))
ABS_TTL = int(os.environ.get("ASKAU_SESSION_MAX_S", str(4 * 60 * 60)))
MAX_TURNS = 6


def _h(v: str) -> str:
    return hashlib.sha256(v.encode("utf-8")).hexdigest()


class SessionStore:
    def __init__(self, url: str | None = None, state_dir: str | None = None):
        self.url = url if url is not None else os.environ.get("ASKAU_DATABASE_URL", "")
        self._lock = threading.Lock()
        if self.url.startswith(("postgres://", "postgresql://")):
            import psycopg  # optional dependency, only for the Postgres backend
            self.kind = "postgres"
            self.conn = psycopg.connect(self.url, autocommit=True)
            self.ph = "%s"
        else:
            self.kind = "sqlite"
            d = state_dir or os.environ.get("ASKAU_STATE_DIR", "state")
            os.makedirs(d, exist_ok=True)
            self.conn = sqlite3.connect(os.path.join(d, "askau.db"), check_same_thread=False, isolation_level=None)
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.ph = "?"
        self._exec("""CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY, client_hash TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL,
            last_seen DOUBLE PRECISION NOT NULL, history TEXT NOT NULL)""")

    def _exec(self, sql: str, args: tuple = (), fetch: bool = False):
        sql = sql.replace("?", self.ph)
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(sql, args)
            rows = cur.fetchall() if fetch else None
            cur.close()
            return rows

    def _expired(self, created: float, last: float, now: float) -> bool:
        return now - last > IDLE_TTL or now - created > ABS_TTL

    def open(self, token: str | None, client: str) -> tuple[str, list[dict], bool]:
        """Returns (token, history, is_new). Unknown, expired or foreign-client tokens get a fresh session."""
        now = time.time()
        ch = _h(client or "")
        if token and 16 <= len(token) <= 128:
            rows = self._exec("SELECT client_hash, created_at, last_seen, history FROM sessions WHERE token_hash=?",
                              (_h(token),), fetch=True)
            if rows:
                c_hash, created, last, hist = rows[0]
                if self._expired(created, last, now):
                    self._exec("DELETE FROM sessions WHERE token_hash=?", (_h(token),))
                elif secrets.compare_digest(c_hash, ch):
                    return token, json.loads(hist), False
        token = secrets.token_urlsafe(32)
        self._exec("INSERT INTO sessions (token_hash, client_hash, created_at, last_seen, history) VALUES (?,?,?,?,?)",
                   (_h(token), ch, now, now, "[]"))
        return token, [], True

    def save(self, token: str, history: list[dict]):
        history = history[-MAX_TURNS * 2:]
        self._exec("UPDATE sessions SET history=?, last_seen=? WHERE token_hash=?",
                   (json.dumps(history, ensure_ascii=False), time.time(), _h(token)))

    def end(self, token: str):
        self._exec("DELETE FROM sessions WHERE token_hash=?", (_h(token),))

    def sweep(self) -> int:
        now = time.time()
        rows = self._exec("SELECT COUNT(*) FROM sessions WHERE last_seen < ? OR created_at < ?",
                          (now - IDLE_TTL, now - ABS_TTL), fetch=True)
        self._exec("DELETE FROM sessions WHERE last_seen < ? OR created_at < ?", (now - IDLE_TTL, now - ABS_TTL))
        return int(rows[0][0]) if rows else 0

    def count(self) -> int:
        return int(self._exec("SELECT COUNT(*) FROM sessions", fetch=True)[0][0])
