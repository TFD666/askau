"""Model gateway: one OpenAI-compatible client for Gemini (free tier), the organisers' ChatGPT key,
Bedrock-compatible proxies or a local server. Provider is pure config, never code.

Env:
  ASKAU_LLM_BASE_URL  default Gemini's OpenAI-compatible endpoint
  ASKAU_LLM_API_KEY   (or GEMINI_API_KEY / OPENAI_API_KEY)
  ASKAU_LLM_MODEL     default gemini-3.1-flash-lite (fallback gemini-3.5-flash-lite: separate free-tier quota bucket)
No key -> engine runs in extractive mode (still grounded, still cited).
"""
from __future__ import annotations

import json
import os
import re
import time

import httpx

from . import usage
from concurrent.futures import ThreadPoolExecutor, wait, as_completed, FIRST_COMPLETED, TimeoutError as FuturesTimeout

GEMINI_OPENAI = "https://generativelanguage.googleapis.com/v1beta/openai"


class LLM:
    def __init__(self):
        self.key = (os.environ.get("ASKAU_LLM_API_KEY") or os.environ.get("GEMINI_API_KEY")
                    or os.environ.get("OPENAI_API_KEY") or "")
        default_base = GEMINI_OPENAI if (os.environ.get("GEMINI_API_KEY") or not os.environ.get("OPENAI_API_KEY")) \
            else "https://api.openai.com/v1"
        self.base = os.environ.get("ASKAU_LLM_BASE_URL", default_base).rstrip("/")
        google = "googleapis" in self.base
        self.model = os.environ.get("ASKAU_LLM_MODEL", "gemini-3.1-flash-lite" if google else "gpt-4o-mini")
        # same-provider fallback on overload (429/503); never silently switches provider
        self.fallback = os.environ.get("ASKAU_LLM_FALLBACK", "gemini-3.5-flash-lite" if google else "")
        self.timeout = float(os.environ.get("ASKAU_LLM_TIMEOUT", "9"))
        self.hedge_s = float(os.environ.get("ASKAU_LLM_HEDGE_S", "3.5"))  # start fallback if primary is slower
        self.client = httpx.Client(timeout=self.timeout)

    @property
    def available(self) -> bool:
        return bool(self.key)

    def chat_json(self, system: str, user: str, temperature: float = 0.1, max_tokens: int = 900,
                  deadline: float | None = None) -> dict:
        """Calls the model and parses a JSON object (hedged primary/fallback, then a retry). Raises on failure."""
        body = {"model": self.model, "temperature": temperature, "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if "googleapis" in self.base:
            body["reasoning_effort"] = os.environ.get("ASKAU_REASONING", "none")
        last = None
        fb = self.fallback or self.model

        def remaining() -> float:
            return 3600.0 if deadline is None else deadline - time.monotonic()

        def call(model: str) -> dict:
            b = dict(body, model=model)
            per_try = max(1.0, min(self.timeout, remaining()))
            try:
                r = self.client.post(f"{self.base}/chat/completions", json=b, timeout=per_try,
                                     headers={"Authorization": f"Bearer {self.key}"})
            except Exception:
                usage.record_call(model, None, ok=False)
                raise
            if r.status_code in (429, 500, 502, 503, 504):
                usage.record_call(model, None, ok=False)
                raise httpx.HTTPStatusError(f"http {r.status_code}: {r.text[:200]}", request=r.request, response=r)
            if r.status_code >= 400:
                usage.record_call(model, None, ok=False)
            r.raise_for_status()
            data = r.json()
            usage.record_call(model, data.get("usage") if isinstance(data, dict) else None)
            out = parse_json(data["choices"][0]["message"]["content"] or "")
            self.last_model = model
            return out

        # 1) hedged request: primary first; if it is slow (free-tier queues) or fails, race the fallback.
        #    At most 2 calls, first valid JSON wins. Same provider only.
        pool = ThreadPoolExecutor(max_workers=2)
        futs = {pool.submit(call, self.model): self.model}
        try:
            done, _ = wait(futs, timeout=min(self.hedge_s, max(0.0, remaining())), return_when=FIRST_COMPLETED)
            if not (done and next(iter(done)).exception() is None) and fb != self.model and remaining() > 1.0:
                futs[pool.submit(call, fb)] = fb
            for f in as_completed(futs, timeout=max(0.5, remaining())):
                if f.exception() is None:
                    return f.result()
                last = str(f.exception())[:200]
        except FuturesTimeout:
            last = "time budget exhausted"
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        # 2) one more sequential try after a short pause, if time allows
        for model, pause in ((self.model, 1.0), (fb, 1.0)):
            if remaining() < pause + 1.5:
                break
            time.sleep(pause)
            try:
                return call(model)
            except (httpx.HTTPError, KeyError, ValueError) as e:
                last = str(e)[:200]
        raise RuntimeError(f"LLM failed: {last}")


def parse_json(txt: str) -> dict:
    txt = txt.strip()
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", txt, re.S)
        if m:
            return json.loads(m.group(0))
        raise ValueError("model did not return JSON")
