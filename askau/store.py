"""Operational store: chat sessions and turns (Point 9, Group B finding 13).

Backends (same schema and interface, chosen by config):
  * Postgres: ASKAU_DATABASE_URL=postgresql://user:pass@host:5432/db (shared by all API workers; needs `psycopg`).
  * SQLite (default, "light mode"): one local file in ASKAU_STATE_DIR, single machine, no extra service.

Session security model (anonymous chatbot sessions, not banking identity):
  * A session has a public id (session_id) AND a separate random credential (session_token). Every operation needs
    both. The server stores only a SHA-256 hash of the credential, so ids or a database copy cannot be replayed.
  * The session is bound to the widget site scope and to a hash of the client's User-Agent.
  * Expiry (idle and absolute) is checked synchronously on every request; the sweeper only frees storage.
  * Ending a session revokes the credential immediately.
Turns are stored per session with a strictly increasing sequence number; a request_id makes a retried message
idempotent (the stored answer is replayed instead of creating duplicate turns).
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time
from collections import defaultdict

IDLE_TTL = int(os.environ.get("ASKAU_SESSION_IDLE_S", str(30 * 60)))
ABS_TTL = int(os.environ.get("ASKAU_SESSION_MAX_S", str(4 * 60 * 60)))
MAX_TURNS = 6           # turn pairs given to the answer engine (context budget); storage keeps up to KEEP_TURNS
KEEP_TURNS = int(os.environ.get("ASKAU_SESSION_KEEP_TURNS", "50"))


class StoreUnavailable(RuntimeError):
    pass


def _h(v: str) -> str:
    return hashlib.sha256((v or "").encode("utf-8")).hexdigest()


class SessionStore:
    def __init__(self, url: str | None = None, state_dir: str | None = None):
        self.url = url if url is not None else os.environ.get("ASKAU_DATABASE_URL", "")
        self._state_dir = state_dir
        self._lock = threading.RLock()
        self._session_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._connect()
        self._migrate()

    # ---------- connection ----------
    def _connect(self):
        if self.url.startswith(("postgres://", "postgresql://")):
            import psycopg  # optional dependency, only for the Postgres backend
            self.kind = "postgres"
            last = None
            for attempt in range(5):  # database may still be starting (docker compose)
                try:
                    self.conn = psycopg.connect(self.url, autocommit=True, connect_timeout=5)
                    break
                except Exception as e:
                    last = e
                    time.sleep(1 + attempt)
            else:
                raise StoreUnavailable(f"cannot reach the session database ({type(last).__name__})")
            self.ph = "%s"
        else:
            self.kind = "sqlite"
            d = getattr(self, "_state_dir", None) or os.environ.get("ASKAU_STATE_DIR", "state")
            os.makedirs(d, exist_ok=True)
            self.conn = sqlite3.connect(os.path.join(d, "askau.db"), check_same_thread=False, isolation_level=None,
                                        timeout=10)
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.ph = "?"

    def _exec(self, sql: str, args: tuple = (), fetch: bool = False):
        sql = sql.replace("?", self.ph)
        with self._lock:
            try:
                cur = self.conn.cursor()
                cur.execute(sql, args)
                rows = cur.fetchall() if fetch else None
                cur.close()
                return rows
            except Exception as e:
                if self.kind == "postgres" and getattr(self.conn, "closed", False):
                    try:
                        self._connect()
                    except StoreUnavailable:
                        pass
                if isinstance(e, (sqlite3.IntegrityError,)) or type(e).__name__ == "UniqueViolation":
                    raise
                raise StoreUnavailable(f"session database error ({type(e).__name__})") from e

    def _migrate(self):
        self._exec("""CREATE TABLE IF NOT EXISTS chat_sessions (
            session_id TEXT PRIMARY KEY, cred_hash TEXT NOT NULL, site_scope TEXT NOT NULL, client_hash TEXT NOT NULL,
            created_at DOUBLE PRECISION NOT NULL, last_seen DOUBLE PRECISION NOT NULL, revoked_at DOUBLE PRECISION)""")
        self._exec("""CREATE TABLE IF NOT EXISTS chat_turns (
            session_id TEXT NOT NULL, seq INTEGER NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL,
            request_id TEXT, response TEXT, created_at DOUBLE PRECISION NOT NULL, PRIMARY KEY (session_id, seq))""")
        self._exec("CREATE UNIQUE INDEX IF NOT EXISTS ux_turn_request ON chat_turns (session_id, request_id)")
        self._exec("CREATE INDEX IF NOT EXISTS ix_sessions_seen ON chat_sessions (last_seen)")
        self._exec("DROP TABLE IF EXISTS sessions")  # pre-Dec-20 single-token table (no data worth keeping)

    # ---------- sessions ----------
    def _expired(self, created: float, last: float, now: float) -> bool:
        return now - last > IDLE_TTL or now - created > ABS_TTL

    def validate(self, session_id: str | None, token: str | None, client: str, site: str = "") -> bool:
        if not session_id or not token or not (8 <= len(session_id) <= 64) or not (16 <= len(token) <= 128):
            return False
        rows = self._exec("SELECT cred_hash, site_scope, client_hash, created_at, last_seen, revoked_at "
                          "FROM chat_sessions WHERE session_id=?", (session_id,), fetch=True)
        if not rows:
            return False
        cred, scope, ch, created, last, revoked = rows[0]
        if revoked or self._expired(created, last, time.time()):
            return False
        return (secrets.compare_digest(cred, _h(token)) and secrets.compare_digest(scope, site or "")
                and secrets.compare_digest(ch, _h(client)))

    def create(self, client: str, site: str = "") -> tuple[str, str]:
        sid, token, now = secrets.token_hex(16), secrets.token_urlsafe(32), time.time()
        self._exec("INSERT INTO chat_sessions (session_id, cred_hash, site_scope, client_hash, created_at, last_seen) "
                   "VALUES (?,?,?,?,?,?)", (sid, _h(token), site or "", _h(client), now, now))
        return sid, token

    def open(self, session_id: str | None, token: str | None, client: str, site: str = "") -> tuple[str, str | None, bool]:
        """Returns (session_id, new_token_or_None, is_new). Unknown, expired, revoked, foreign-client or
        wrong-credential sessions get a fresh empty session; the old one is never exposed."""
        if self.validate(session_id, token, client, site):
            return session_id, None, False
        sid, tok = self.create(client, site)
        return sid, tok, True

    def history(self, session_id: str, pairs: int = MAX_TURNS) -> list[dict]:
        rows = self._exec("SELECT role, content FROM chat_turns WHERE session_id=? ORDER BY seq DESC LIMIT ?",
                          (session_id, pairs * 2), fetch=True)
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def replay(self, session_id: str, request_id: str | None) -> dict | None:
        if not request_id:
            return None
        rows = self._exec("SELECT response FROM chat_turns WHERE session_id=? AND request_id=? AND role='assistant'",
                          (session_id, "a:" + request_id), fetch=True)
        return json.loads(rows[0][0]) if rows and rows[0][0] else None

    def lock(self, session_id: str) -> threading.Lock:
        """Same-session coordination inside one worker; across workers, ordering is protected by the
        (session_id, seq) primary key and idempotency by the (session_id, request_id) unique index."""
        with self._lock:
            return self._session_locks[session_id]

    def append_turn(self, session_id: str, user_text: str, answer_text: str, request_id: str | None = None,
                    response: dict | None = None) -> bool:
        """Appends a user+assistant pair atomically with the next sequence numbers. Returns False if this
        request_id was already stored (duplicate submission)."""
        now = time.time()
        for attempt in range(20):
            try:
                with self._lock:
                    # Serialise writers of one session across workers: Postgres advisory lock for the
                    # transaction, SQLite write lock via BEGIN IMMEDIATE. seq is read inside the lock.
                    self._exec("BEGIN IMMEDIATE" if self.kind == "sqlite" else "BEGIN")
                    try:
                        if self.kind == "postgres":
                            self._exec("SELECT pg_advisory_xact_lock(hashtext(?))", (session_id,), fetch=True)
                        rows = self._exec("SELECT COALESCE(MAX(seq), 0) FROM chat_turns WHERE session_id=?",
                                          (session_id,), fetch=True)
                        seq = int(rows[0][0]) + 1
                        self._exec("INSERT INTO chat_turns (session_id, seq, role, content, request_id, created_at) "
                                   "VALUES (?,?,?,?,?,?)", (session_id, seq, "user", user_text,
                                                            ("u:" + request_id) if request_id else None, now))
                        self._exec("INSERT INTO chat_turns (session_id, seq, role, content, request_id, response, created_at) "
                                   "VALUES (?,?,?,?,?,?,?)", (session_id, seq + 1, "assistant", answer_text,
                                                              ("a:" + request_id) if request_id else None,
                                                              json.dumps(response, ensure_ascii=False) if response else None, now))
                        self._exec("UPDATE chat_sessions SET last_seen=? WHERE session_id=?", (now, session_id))
                        self._exec("COMMIT")
                    except BaseException:
                        self._exec("ROLLBACK")
                        raise
            except Exception as e:
                if request_id and self.replay(session_id, request_id) is not None:
                    return False
                if isinstance(e, StoreUnavailable) and "database is locked" not in str(e.__cause__ or ""):
                    raise
                time.sleep(0.01 * (attempt + 1))
                continue  # seq taken by a concurrent writer in another worker: retry with the next number
            self._exec("DELETE FROM chat_turns WHERE session_id=? AND seq <= ?", (session_id, seq + 1 - KEEP_TURNS * 2))
            return True
        raise StoreUnavailable("could not store the turn after retries")

    def end(self, session_id: str, token: str | None = None, client: str = "", site: str = "") -> bool:
        """Revokes a session. Requires its credential (a bare id cannot end someone else's session)."""
        if not self.validate(session_id, token, client, site):
            return False
        self._exec("UPDATE chat_sessions SET revoked_at=? WHERE session_id=?", (time.time(), session_id))
        self._exec("DELETE FROM chat_turns WHERE session_id=?", (session_id,))
        return True

    def sweep(self) -> int:
        now = time.time()
        rows = self._exec("SELECT session_id FROM chat_sessions WHERE last_seen < ? OR created_at < ? OR revoked_at IS NOT NULL",
                          (now - IDLE_TTL, now - ABS_TTL), fetch=True)
        for (sid,) in rows:
            self._exec("DELETE FROM chat_turns WHERE session_id=?", (sid,))
            self._exec("DELETE FROM chat_sessions WHERE session_id=?", (sid,))
        return len(rows)

    def count(self) -> int:
        return int(self._exec("SELECT COUNT(*) FROM chat_sessions WHERE revoked_at IS NULL", fetch=True)[0][0])

