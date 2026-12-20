"""API-boundary regression tests: validation echo (F-API08), admin token logging (T-ADMIN-LOG), CORS,
session token binding and expiry. Uses a stub engine; no model or index needed."""
import importlib
import json
import logging
import os
import time

import pytest
from fastapi.testclient import TestClient

SECRET = "tiger123-SYNTH-PASSWORD"
TOKEN = "AUDITTOKEN123-synthetic"


class StubEngine:
    class index:
        light = True
        chunks = []
        meta = {}

    class llm:
        available = False
        model = "stub"

    index_version = "test"

    def __init__(self):
        self.seen = []

    def answer(self, q, history):
        self.seen.append((q, list(history)))
        return {"status": "answered", "answer": f"echo turns={len(history)}", "sources": [], "follow_ups": []}


@pytest.fixture()
def api(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("ASKAU_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("ASKAU_ADMIN_TOKEN", TOKEN)
    monkeypatch.setenv("ASKAU_ENV", "test")
    monkeypatch.setenv("ASKAU_CORS_ORIGINS", "https://registered.example.com")
    monkeypatch.delenv("ASKAU_DATABASE_URL", raising=False)
    monkeypatch.setenv("ASKAU_PORTAL", "0")
    from askau import config
    importlib.reload(config)
    from askau import api as api_mod
    api_mod = importlib.reload(api_mod)
    api_mod.engine = StubEngine()
    caplog.set_level(logging.INFO)
    with TestClient(api_mod.app) as c:
        yield api_mod, c


def test_admin_token_never_logged(api, caplog):
    mod, c = api
    text = "\n".join(r.getMessage() for r in caplog.get_records("setup")) + caplog.text
    assert TOKEN not in text
    assert "admin_auth" in text and "configured" in text


def test_admin_endpoint_disabled_without_secret(api, monkeypatch):
    mod, c = api
    monkeypatch.delenv("ASKAU_ADMIN_TOKEN")
    r = c.get("/v1/admin/status", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 503 and TOKEN not in r.text


def test_admin_rejects_wrong_token(api):
    mod, c = api
    assert c.get("/v1/admin/status", headers={"Authorization": "Bearer nope-nope-nope"}).status_code == 401


@pytest.mark.parametrize("body,ctype", [
    ({"message": "my password is " + SECRET + " " + "x" * 1200}, "application/json"),   # oversized (F-API08)
    ({"message": 12345, "session_id": SECRET}, "application/json"),                      # wrong type
    ({"msg": "password " + SECRET}, "application/json"),                                  # missing field
    ({"message": "ok", "session_id": SECRET * 20}, "application/json"),                   # too long id
    ('{"message": "password ' + SECRET + '"', "application/json"),                        # malformed JSON
    ("password " + SECRET, "text/plain"),                                                 # wrong content type
])
def test_validation_errors_never_echo_input(api, caplog, body, ctype):
    mod, c = api
    data = body if isinstance(body, str) else json.dumps(body)
    r = c.post("/v1/chat", content=data, headers={"Content-Type": ctype})
    assert r.status_code == 422
    assert SECRET not in r.text and "tiger123" not in r.text
    assert SECRET not in caplog.text
    assert r.json()["error"] == "invalid_request"


def test_password_in_valid_request_not_stored_or_logged(api, caplog):
    mod, c = api
    r = c.post("/v1/chat", json={"message": "my password 99887766 please help"})
    assert r.status_code == 200
    sid = r.json()["session_id"]
    _, hist, _ = mod.get_store().open(sid, "testclient")
    assert "99887766" not in json.dumps(hist) and "99887766" not in caplog.text


def test_cors_allows_only_registered_origins(api):
    mod, c = api
    ok = c.options("/v1/chat", headers={"Origin": "https://registered.example.com",
                                        "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "https://registered.example.com"
    bad = c.options("/v1/chat", headers={"Origin": "https://evil.example.net", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers
    r = c.post("/v1/chat", json={"message": "hi"}, headers={"Origin": "https://evil.example.net"})
    assert "access-control-allow-origin" not in r.headers
    assert c.post("/v1/chat", json={"message": "hi"}).status_code == 200      # no Origin (same-origin widget)


def test_cors_wildcard_refused_in_production():
    from askau import config
    with pytest.raises(config.UnsafeConfig):
        config.cors_origins({"ASKAU_ENV": "production", "ASKAU_CORS_ORIGINS": "*"})
    with pytest.raises(config.UnsafeConfig):
        config.cors_origins({"ASKAU_ENV": "production", "ASKAU_CORS_ORIGINS": "http://insecure.example.com"})
    assert config.cors_origins({"ASKAU_ENV": "production", "ASKAU_CORS_ORIGINS": "https://a.example.com"}) == \
        ["https://a.example.com"]
    dev = config.cors_origins({"ASKAU_ENV": "development", "ASKAU_CORS_ORIGINS": "*"})
    assert "*" not in dev and "http://localhost:8000" in dev


def test_registered_widget_origins_file(tmp_path):
    from askau import config
    f = tmp_path / "origins.json"
    f.write_text('["https://partner.example.org"]')
    out = config.cors_origins({"ASKAU_ENV": "production", "ASKAU_WIDGET_ORIGINS_FILE": str(f)})
    assert out == ["https://partner.example.org"]


# ---------------- Group B finding 13: sessions ----------------
def test_session_continues_for_same_client_and_orders_turns(api):
    mod, c = api
    sid = c.post("/v1/chat", json={"message": "first"}).json()["session_id"]
    r2 = c.post("/v1/chat", json={"message": "second", "session_id": sid}).json()
    assert r2["session_id"] == sid and r2["answer"] == "echo turns=2"
    hist = mod.engine.seen[-1][1]
    assert [h["content"] for h in hist if h["role"] == "user"] == ["first"]


def test_session_token_from_other_client_gets_fresh_session(api):
    mod, c = api
    sid = c.post("/v1/chat", json={"message": "private question"}).json()["session_id"]
    r = c.post("/v1/chat", json={"message": "what did I ask?", "session_id": sid},
               headers={"User-Agent": "attacker-browser/1.0"}).json()
    assert r["session_id"] != sid and r["answer"] == "echo turns=0"


def test_store_keeps_only_token_hash(api):
    mod, c = api
    sid = c.post("/v1/chat", json={"message": "hello"}).json()["session_id"]
    rows = mod.get_store()._exec("SELECT token_hash FROM sessions", fetch=True)
    assert sid not in json.dumps(rows)


def test_expiry_is_enforced_on_read(api, monkeypatch):
    mod, c = api
    from askau import store as store_mod
    sid = c.post("/v1/chat", json={"message": "hello"}).json()["session_id"]
    monkeypatch.setattr(store_mod, "IDLE_TTL", -1)
    r = c.post("/v1/chat", json={"message": "again", "session_id": sid}).json()
    assert r["session_id"] != sid and r["answer"] == "echo turns=0"


def test_session_end_deletes_history(api):
    mod, c = api
    sid = c.post("/v1/chat", json={"message": "hello"}).json()["session_id"]
    assert c.post("/v1/session/end", json={"session_id": sid}).json()["ok"]
    r = c.post("/v1/chat", json={"message": "again", "session_id": sid}).json()
    assert r["session_id"] != sid


def test_sweeper_removes_expired(api, monkeypatch):
    mod, c = api
    from askau import store as store_mod
    c.post("/v1/chat", json={"message": "hello"})
    monkeypatch.setattr(store_mod, "IDLE_TTL", -1)
    assert mod.get_store().sweep() >= 1 and mod.get_store().count() == 0


def test_static_assets_contain_no_secrets(api):
    mod, c = api
    for p in ("/widget.js", "/chat.html", "/admin.html", "/index.html"):
        r = c.get(p)
        assert r.status_code == 200 and TOKEN not in r.text
