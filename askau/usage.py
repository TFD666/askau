"""LLM usage and cost attribution (Point 10). In-process counters, reset on restart; no prompts or answers are kept.

Every HTTP call to the model is counted, including the losing side of a hedged request (it is still billed).
Prices are config, never hardcoded: ASKAU_LLM_PRICES="model:input_usd_per_1M:output_usd_per_1M,..."
Unpriced models (e.g. the free Gemini tier) report cost 0 and are listed under unpriced_models.
"""
from __future__ import annotations

import os
import threading
from collections import defaultdict

_lock = threading.Lock()
_models: dict = defaultdict(lambda: {"calls": 0, "failed_calls": 0, "prompt_tokens": 0, "completion_tokens": 0})
_answers = {"llm_answers": 0, "extractive_or_search_only": 0, "cached": 0}


def prices() -> dict:
    out = {}
    for part in (os.environ.get("ASKAU_LLM_PRICES") or "").split(","):
        bits = part.strip().rsplit(":", 2)
        if len(bits) == 3:
            try:
                out[bits[0].strip()] = (float(bits[1]), float(bits[2]))
            except ValueError:
                pass
    return out


def record_call(model: str, usage: dict | None, ok: bool = True) -> None:
    usage = usage or {}
    with _lock:
        m = _models[model]
        m["calls"] += 1
        if not ok:
            m["failed_calls"] += 1
        m["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        m["completion_tokens"] += int(usage.get("completion_tokens") or 0)


def record_answer(mode: str, cached: bool = False) -> None:
    with _lock:
        if cached:
            _answers["cached"] += 1
        elif mode == "llm":
            _answers["llm_answers"] += 1
        else:
            _answers["extractive_or_search_only"] += 1


def snapshot() -> dict:
    pr = prices()
    with _lock:
        models = {k: dict(v) for k, v in _models.items()}
        answers = dict(_answers)
    total_cost, unpriced = 0.0, []
    for name, m in models.items():
        if name in pr:
            m["est_cost_usd"] = round(m["prompt_tokens"] / 1e6 * pr[name][0] + m["completion_tokens"] / 1e6 * pr[name][1], 6)
            total_cost += m["est_cost_usd"]
        else:
            m["est_cost_usd"] = 0.0
            unpriced.append(name)
    calls = sum(m["calls"] for m in models.values())
    served = answers["llm_answers"] + answers["extractive_or_search_only"] + answers["cached"]
    return {"models": models, "answers": answers, "llm_calls": calls,
            "llm_calls_per_llm_answer": round(calls / answers["llm_answers"], 2) if answers["llm_answers"] else None,
            "est_cost_usd": round(total_cost, 6),
            "est_cost_per_answer_usd": round(total_cost / served, 6) if served else None,
            "unpriced_models": sorted(unpriced),
            "note": "estimates from provider-reported token usage since the last restart"}


def reset() -> None:
    with _lock:
        _models.clear()
        for k in _answers:
            _answers[k] = 0
