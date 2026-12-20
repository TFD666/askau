"""Point 10: every model HTTP call is counted with provider-reported tokens, failures included. No network."""
import httpx

from askau import usage
from askau.llm import LLM


def _llm(monkeypatch, handler):
    monkeypatch.setenv("ASKAU_LLM_API_KEY", "test-key-not-real")
    monkeypatch.setenv("ASKAU_LLM_BASE_URL", "https://llm.invalid/v1")
    monkeypatch.setenv("ASKAU_LLM_MODEL", "primary")
    monkeypatch.setenv("ASKAU_LLM_FALLBACK", "backup")
    l = LLM()
    l.client = httpx.Client(transport=httpx.MockTransport(handler))
    return l


def test_tokens_recorded_per_model(monkeypatch):
    usage.reset()
    l = _llm(monkeypatch, lambda req: httpx.Response(200, json={
        "choices": [{"message": {"content": '{"ok": 1}'}}], "usage": {"prompt_tokens": 120, "completion_tokens": 30}}))
    assert l.chat_json("s", "u") == {"ok": 1}
    m = usage.snapshot()["models"]["primary"]
    assert m == {"calls": 1, "failed_calls": 0, "prompt_tokens": 120, "completion_tokens": 30, "est_cost_usd": 0.0}
    usage.reset()


def test_failed_primary_and_fallback_both_counted(monkeypatch):
    usage.reset()

    def handler(req):
        import json
        if json.loads(req.content)["model"] == "primary":
            return httpx.Response(503, text="overloaded")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": 2}'}}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3}})
    l = _llm(monkeypatch, handler)
    assert l.chat_json("s", "u") == {"ok": 2}
    s = usage.snapshot()
    assert s["models"]["primary"]["failed_calls"] >= 1 and s["models"]["backup"]["prompt_tokens"] >= 7
    usage.reset()


def test_price_parsing_ignores_bad_entries(monkeypatch):
    monkeypatch.setenv("ASKAU_LLM_PRICES", "a:1:2, bad, b:x:1, org/model-x:0.5:1.5")
    assert usage.prices() == {"a": (1.0, 2.0), "org/model-x": (0.5, 1.5)}
