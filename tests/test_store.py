"""Session store contract, run against SQLite always and against Postgres when ASKAU_TEST_DATABASE_URL is set
(e.g. postgresql://askau:...@localhost:5432/askau). Postgres verified locally on Dec 20 with PostgreSQL 16."""
import os

import pytest

from askau import store as store_mod
from askau.store import SessionStore

BACKENDS = ["sqlite"] + (["postgres"] if os.environ.get("ASKAU_TEST_DATABASE_URL") else [])


@pytest.fixture(params=BACKENDS)
def st(request, tmp_path):
    if request.param == "sqlite":
        return SessionStore(url="", state_dir=str(tmp_path))
    s = SessionStore(url=os.environ["ASKAU_TEST_DATABASE_URL"])
    s._exec("DELETE FROM sessions")
    return s


def test_roundtrip_binding_and_isolation(st):
    t, h, new = st.open(None, "ua-1")
    assert new and h == []
    st.save(t, [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}])
    t2, h2, new2 = st.open(t, "ua-1")
    assert t2 == t and not new2 and h2[0]["content"] == "q1"
    t3, h3, _ = st.open(t, "ua-2")           # same token, different client: no history
    assert t3 != t and h3 == []
    t4, h4, _ = st.open("not-a-real-token-xxxxxxxx", "ua-1")
    assert h4 == []


def test_history_capped(st):
    t, _, _ = st.open(None, "ua")
    st.save(t, [{"role": "user", "content": str(i)} for i in range(40)])
    assert len(st.open(t, "ua")[1]) == store_mod.MAX_TURNS * 2


def test_expiry_and_end(st, monkeypatch):
    t, _, _ = st.open(None, "ua")
    monkeypatch.setattr(store_mod, "ABS_TTL", -1)
    assert st.open(t, "ua")[0] != t
    monkeypatch.setattr(store_mod, "ABS_TTL", 3600)
    t, _, _ = st.open(None, "ua")
    st.end(t)
    assert st.open(t, "ua")[0] != t
