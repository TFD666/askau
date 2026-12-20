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


# ---------------- Group B finding 13 / Point 9: sessions ----------------
def _new(c, msg="first", **kw):
    r = c.post("/v1/chat", json={"message": msg, **kw}).json()
    return r["session_id"], r["session_token"], r


def test_session_continues_with_id_and_credential_and_orders_turns(api):
    mod, c = api
    sid, tok, r1 = _new(c)
    r2 = c.post("/v1/chat", json={"message": "second", "session_id": sid, "session_token": tok}).json()
    assert r2["session_id"] == sid and "session_token" not in r2 and r2["answer"] == "echo turns=2"
    hist = mod.engine.seen[-1][1]
    assert [h["content"] for h in hist if h["role"] == "user"] == ["first"]


@pytest.mark.parametrize("variant", ["no_token", "bad_token", "other_session_token", "guessed_id"])
def test_session_id_alone_or_wrong_credential_gets_fresh_session(api, variant):
    mod, c = api
    sid, tok, _ = _new(c, "private question")
    sid2, tok2, _ = _new(c, "other visitor")
    body = {"message": "what did I ask?", "session_id": sid}
    if variant == "bad_token":
        body["session_token"] = "x" * 43
    elif variant == "other_session_token":
        body["session_token"] = tok2
    elif variant == "guessed_id":
        body = {"message": "what did I ask?", "session_id": sid[:-1] + ("0" if sid[-1] != "0" else "1"), "session_token": tok}
    r = c.post("/v1/chat", json=body).json()
    assert r["session_id"] not in (sid, sid2) and r["answer"] == "echo turns=0" and r["session_token"]


def test_session_from_other_client_or_site_gets_fresh_session(api):
    mod, c = api
    sid, tok, _ = _new(c, "private question", site_id="site-a")
    r = c.post("/v1/chat", json={"message": "x", "session_id": sid, "session_token": tok, "site_id": "site-a"},
               headers={"User-Agent": "attacker-browser/1.0"}).json()
    assert r["session_id"] != sid
    r = c.post("/v1/chat", json={"message": "x", "session_id": sid, "session_token": tok, "site_id": "site-b"}).json()
    assert r["session_id"] != sid
    r = c.post("/v1/chat", json={"message": "x", "session_id": sid, "session_token": tok, "site_id": "site-a"}).json()
    assert r["session_id"] == sid


def test_store_keeps_only_credential_hash(api):
    mod, c = api
    sid, tok, _ = _new(c, "hello")
    rows = mod.get_store()._exec("SELECT * FROM chat_sessions", fetch=True)
    assert tok not in json.dumps(rows)


def test_expiry_is_enforced_on_read_before_cleanup(api, monkeypatch):
    mod, c = api
    from askau import store as store_mod
    sid, tok, _ = _new(c, "hello")
    monkeypatch.setattr(store_mod, "IDLE_TTL", -1)
    r = c.post("/v1/chat", json={"message": "again", "session_id": sid, "session_token": tok}).json()
    assert r["session_id"] != sid and r["answer"] == "echo turns=0"


def test_session_end_revokes_credential(api):
    mod, c = api
    sid, tok, _ = _new(c, "hello")
    assert c.post("/v1/session/end", json={"session_id": sid, "session_token": "y" * 43}).json()["ok"] is False
    assert c.post("/v1/session/end", json={"session_id": sid, "session_token": tok}).json()["ok"] is True
    r = c.post("/v1/chat", json={"message": "again", "session_id": sid, "session_token": tok}).json()
    assert r["session_id"] != sid


def test_idempotent_retry_does_not_duplicate_turns(api):
    mod, c = api
    sid, tok, _ = _new(c, "hello")
    body = {"message": "second", "session_id": sid, "session_token": tok, "request_id": "req-123"}
    r1 = c.post("/v1/chat", json=body).json()
    n = len(mod.engine.seen)
    r2 = c.post("/v1/chat", json=body).json()
    assert r2.get("replayed") and r2["answer"] == r1["answer"] and len(mod.engine.seen) == n
    rows = mod.get_store()._exec("SELECT COUNT(*) FROM chat_turns WHERE session_id=?", (sid,), fetch=True)
    assert rows[0][0] == 4


def test_concurrent_messages_in_one_session_keep_order(api):
    mod, c = api
    from concurrent.futures import ThreadPoolExecutor
    sid, tok, _ = _new(c, "m0")
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda i: c.post("/v1/chat", json={"message": f"m{i}", "session_id": sid, "session_token": tok,
                                                      "request_id": f"r{i}"}), range(1, 7)))
    rows = mod.get_store()._exec("SELECT seq, role FROM chat_turns WHERE session_id=? ORDER BY seq", (sid,), fetch=True)
    assert [r[0] for r in rows] == list(range(1, 15)) and [r[1] for r in rows] == ["user", "assistant"] * 7


def test_concurrent_independent_sessions(api):
    mod, c = api
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        out = list(ex.map(lambda i: c.post("/v1/chat", json={"message": f"s{i}"}).json()["session_id"], range(8)))
    assert len(set(out)) == 8


def test_restart_resumes_session(api, tmp_path):
    mod, c = api
    sid, tok, _ = _new(c, "before restart")
    from askau.store import SessionStore
    fresh = SessionStore(url="", state_dir=os.environ["ASKAU_STATE_DIR"])   # a new process would open the same DB
    assert fresh.validate(sid, tok, "testclient", "")
    assert fresh.history(sid)[0]["content"] == "before restart"


def test_database_unavailable_gives_controlled_503(api, monkeypatch):
    mod, c = api
    from askau.store import StoreUnavailable

    def boom(*a, **k):
        raise StoreUnavailable("down")
    monkeypatch.setattr(mod.get_store(), "open", boom)
    r = c.post("/v1/chat", json={"message": "hi"})
    assert r.status_code == 503 and "temporarily unavailable" in r.text


def test_sweeper_removes_expired(api, monkeypatch):
    mod, c = api
    from askau import store as store_mod
    _new(c, "hello")
    monkeypatch.setattr(store_mod, "IDLE_TTL", -1)
    assert mod.get_store().sweep() >= 1 and mod.get_store().count() == 0


def test_password_in_valid_request_not_stored_or_logged_v2(api, caplog):
    mod, c = api
    sid, tok, _ = _new(c, "my password 99887766 please help")
    rows = mod.get_store()._exec("SELECT content FROM chat_turns", fetch=True)
    assert "99887766" not in json.dumps(rows) and "99887766" not in caplog.text


def test_static_assets_contain_no_secrets(api):
    mod, c = api
    for p in ("/widget.js", "/chat.html", "/admin.html", "/index.html"):
        r = c.get(p)
        assert r.status_code == 200 and TOKEN not in r.text


def test_admin_status_reports_usage_and_environment_without_secrets(api, monkeypatch):
    mod, c = api
    from askau import usage
    usage.reset()
    monkeypatch.setenv("ASKAU_LLM_PRICES", "m-paid:1:2")
    usage.record_call("m-paid", {"prompt_tokens": 1_000_000, "completion_tokens": 500_000})
    usage.record_call("m-free", {"prompt_tokens": 10, "completion_tokens": 5})
    c.post("/v1/chat", json={"message": "hello there"})
    r = c.get("/v1/admin/status", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and TOKEN not in r.text
    u, env = r.json()["llm_usage"], r.json()["environment"]
    assert u["models"]["m-paid"]["est_cost_usd"] == 2.0 and u["unpriced_models"] == ["m-free"]
    assert u["llm_calls"] == 2 and u["answers"]["extractive_or_search_only"] == 1 and u["est_cost_per_answer_usd"] == 2.0
    assert env["env"] == "test" and env["admin_auth"] == "configured" and env["llm_configured"] is False
    usage.reset()


def test_answer_config_versioned(api, tmp_path):
    mod, c = api
    from askau import config
    mod._note_config()
    r = c.get("/v1/admin/status", headers={"Authorization": f"Bearer {TOKEN}"}).json()
    cid = r["answer_config"]["config_id"]
    assert len(cid) == 12 and r["answer_config_history"][0]["config_id"] == cid and "key" not in json.dumps(r["answer_config"]).lower()
    mod._note_config()  # unchanged config is not re-recorded
    assert len(config.answer_config_history(mod.STATE)) == 1
    cfg = dict(r["answer_config"], prompt_version="other"); cfg.pop("config_id")
    import hashlib
    cfg["config_id"] = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:12]
    assert config.record_answer_config(mod.STATE, cfg) == {"changed": True, "previous": cid}
