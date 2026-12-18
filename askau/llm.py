"""Model gateway: one OpenAI-compatible client for Gemini (free tier), the organisers' ChatGPT key,
Bedrock-compatible proxies or a local server. Provider is pure config, never code.

Env:
  ASKAU_LLM_BASE_URL  default Gemini's OpenAI-compatible endpoint
  ASKAU_LLM_API_KEY   (or GEMINI_API_KEY / OPENAI_API_KEY)
  ASKAU_LLM_MODEL     default gemini-3.5-flash-lite (fallback gemini-flash-lite-latest)
No key -> engine runs in extractive mode (still grounded, still cited).
"""
from __future__ import annotations

import json
import os
import re
import time

import httpx

GEMINI_OPENAI = "https://generativelanguage.googleapis.com/v1beta/openai"


class LLM:
    def __init__(self):
        self.key = (os.environ.get("ASKAU_LLM_API_KEY") or os.environ.get("GEMINI_API_KEY")
                    or os.environ.get("OPENAI_API_KEY") or "")
        default_base = GEMINI_OPENAI if (os.environ.get("GEMINI_API_KEY") or not os.environ.get("OPENAI_API_KEY")) \
            else "https://api.openai.com/v1"
        self.base = os.environ.get("ASKAU_LLM_BASE_URL", default_base).rstrip("/")
        google = "googleapis" in self.base
        self.model = os.environ.get("ASKAU_LLM_MODEL", "gemini-3.5-flash-lite" if google else "gpt-4o-mini")
        # same-provider fallback on overload (429/503); never silently switches provider
        self.fallback = os.environ.get("ASKAU_LLM_FALLBACK", "gemini-flash-lite-latest" if google else "")
        self.timeout = float(os.environ.get("ASKAU_LLM_TIMEOUT", "30"))
        self.client = httpx.Client(timeout=self.timeout)

    @property
    def available(self) -> bool:
        return bool(self.key)

    def chat_json(self, system: str, user: str, temperature: float = 0.1, max_tokens: int = 900) -> dict:
        """Calls the model and parses a JSON object. Retries on 429/5xx with back-off. Raises on failure."""
        body = {"model": self.model, "temperature": temperature, "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if "googleapis" in self.base:
            body["reasoning_effort"] = os.environ.get("ASKAU_REASONING", "low")
        last = None
        for attempt in range(4):
            if attempt >= 2 and self.fallback:
                body["model"] = self.fallback
            try:
                r = self.client.post(f"{self.base}/chat/completions", json=body,
                                     headers={"Authorization": f"Bearer {self.key}"})
                if r.status_code in (429, 500, 502, 503, 504):
                    last = f"http {r.status_code}: {r.text[:200]}"
                    ra = r.headers.get("retry-after")
                    time.sleep(min(float(ra) if ra and ra.replace('.', '').isdigit() else 2 ** (attempt + 1), 30))
                    continue
                r.raise_for_status()
                txt = r.json()["choices"][0]["message"]["content"] or ""
                return parse_json(txt)
            except (httpx.HTTPError, KeyError, ValueError) as e:
                last = str(e)
                time.sleep(1.5 * (attempt + 1))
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
