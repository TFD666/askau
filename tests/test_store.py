"""Session store contract, run against SQLite always and against Postgres when ASKAU_TEST_DATABASE_URL is set
(e.g. postgresql://askau:...@localhost:5432/askau). Postgres verified locally on Dec 20 with PostgreSQL 16."""
import os
import threading

import pytest

from askau import store as store_mod
from askau.store import SessionStore

BACKENDS = ["sqlite"] + (["postgres"] if os.environ.get("ASKAU_TEST_DATABASE_URL") else [])


@pytest.fixture(params=BACKENDS)
def st(request, tmp_path):
    if request.param == "sqlite":
        return SessionStore(url="", state_dir=str(tmp_path))
    s = SessionStore(url=os.environ["ASKAU_TEST_DATABASE_URL"])
    s._exec("DELETE FROM chat_turns")
    s._exec("DELETE FROM chat_sessions")
    return s


def test_isolation_binding_and_credential(st):
    a, ta = st.create("ua-1", "site")
    b, tb = st.create("ua-1", "site")
    st.append_turn(a, "qa", "aa")
    st.append_turn(b, "qb", "ab")
    assert [h["content"] for h in st.history(a)] == ["qa", "aa"]
    assert [h["content"] for h in st.history(b)] == ["qb", "ab"]
    assert st.validate(a, ta, "ua-1", "site")
    assert not st.validate(a, tb, "ua-1", "site")       # other session's credential
    assert not st.validate(a, None, "ua-1", "site")     # id alone
    assert not st.validate(a, ta, "ua-2", "site")       # other client
    assert not st.validate(a, ta, "ua-1", "other")      # other site scope


def test_idempotency_and_order(st):
    s, t = st.create("ua")
    assert st.append_turn(s, "q1", "a1", "r1", {"answer": "a1"})
    assert st.append_turn(s, "q1", "a1", "r1", {"answer": "a1"}) is False
    assert st.replay(s, "r1") == {"answer": "a1"}
    st.append_turn(s, "q2", "a2", "r2")
    assert [h["content"] for h in st.history(s)] == ["q1", "a1", "q2", "a2"]


def test_concurrent_writers_keep_sequence(st, tmp_path):
    s, t = st.create("ua")
    # a second store object = a second API worker on the same database
    other = SessionStore(url=st.url, state_dir=str(tmp_path)) if st.kind == "sqlite" else SessionStore(url=st.url)
    errs = []

    def w(store, i):
        try:
            store.append_turn(s, f"q{i}", f"a{i}", f"r{i}")
        except Exception as e:
            errs.append(e)
    ths = [threading.Thread(target=w, args=(st if i % 2 else other, i)) for i in range(10)]
    [x.start() for x in ths]
    [x.join() for x in ths]
    assert not errs
    rows = st._exec("SELECT seq, role FROM chat_turns WHERE session_id=? ORDER BY seq", (s,), fetch=True)
    assert [r[0] for r in rows] == list(range(1, 21)) and [r[1] for r in rows] == ["user", "assistant"] * 10


def test_expiry_revocation_and_sweep(st, monkeypatch):
    s, t = st.create("ua")
    monkeypatch.setattr(store_mod, "ABS_TTL", -1)
    assert not st.validate(s, t, "ua")
    monkeypatch.setattr(store_mod, "ABS_TTL", 3600)
    s, t = st.create("ua")
    assert st.end(s, t, "ua") and not st.validate(s, t, "ua")
    assert st.sweep() >= 1
