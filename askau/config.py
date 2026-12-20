"""Environment-specific runtime configuration (secrets, CORS, light mode). Secret values are never logged."""
from __future__ import annotations

import json
import logging
import os
import secrets

from fastapi import HTTPException

log = logging.getLogger("askau")

ENV = os.environ.get("ASKAU_ENV", "development").lower()      # development | test | production
LIGHT = os.environ.get("ASKAU_LIGHT", "0").lower() in ("1", "true", "yes")
MIN_ADMIN_TOKEN = 12
DEV_ORIGINS = ["http://localhost:8000", "http://127.0.0.1:8000", "http://localhost:3000", "http://127.0.0.1:3000"]


class UnsafeConfig(RuntimeError):
    pass


def cors_origins(env: dict | None = None) -> list[str]:
    """Allowed browser origins: ASKAU_CORS_ORIGINS (comma list) plus registered widget sites in
    ASKAU_WIDGET_ORIGINS_FILE (JSON list). Development adds localhost. Wildcards are refused in production."""
    env = os.environ if env is None else env
    stage = env.get("ASKAU_ENV", "development").lower()
    raw = env.get("ASKAU_CORS_ORIGINS", env.get("ASKAU_CORS", ""))
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    path = env.get("ASKAU_WIDGET_ORIGINS_FILE", "")
    if path and os.path.exists(path):
        try:
            origins += [str(o).strip().rstrip("/") for o in json.load(open(path, encoding="utf-8"))]
        except Exception:
            raise UnsafeConfig("ASKAU_WIDGET_ORIGINS_FILE is not a JSON list of origins")
    if "*" in origins:
        if stage == "production":
            raise UnsafeConfig("Wildcard CORS origin is not allowed in production; list explicit origins")
        log.warning("CORS wildcard requested outside production; ignoring it and using explicit origins only")
        origins = [o for o in origins if o != "*"]
    for o in origins:
        if not (o.startswith("https://") or (stage != "production" and o.startswith("http://"))):
            raise UnsafeConfig("CORS origins must be full https:// origins in production")
    if stage != "production":
        origins += [o for o in DEV_ORIGINS if o not in origins]
    return sorted(set(origins))


def _admin_token() -> str:
    return os.environ.get("ASKAU_ADMIN_TOKEN", "")


def admin_status() -> str:
    t = _admin_token()
    if not t:
        return "not_configured (admin endpoints disabled)"
    if len(t) < MIN_ADMIN_TOKEN:
        return f"invalid (shorter than {MIN_ADMIN_TOKEN} chars; admin endpoints disabled)"
    return "configured"


def require_admin(authorization: str):
    """Fails safe: with no (or too short) admin secret configured, admin endpoints are disabled."""
    t = _admin_token()
    if not t or len(t) < MIN_ADMIN_TOKEN:
        raise HTTPException(503, "admin access is not configured on this server")
    if not secrets.compare_digest((authorization or "").encode(), f"Bearer {t}".encode()):
        raise HTTPException(401, "admin token required")


_SAFE_TYPES = {"missing": "missing_required_field", "string_too_long": "too_long", "string_too_short": "too_short",
               "string_type": "invalid_type", "bool_type": "invalid_type", "bool_parsing": "invalid_type",
               "json_invalid": "invalid_json", "model_attributes_type": "invalid_request_structure",
               "dict_type": "invalid_request_structure", "extra_forbidden": "unknown_field"}


def safe_error_type(t: str) -> str:
    return _SAFE_TYPES.get(t, "invalid_value")


# ---------- answer-config versioning (Point 5) ----------
def answer_config(engine) -> dict:
    """Everything that changes how answers are produced, without secrets. Its hash goes into admin status and
    each chat log line, so any answer can be traced to the prompt, model, thresholds and index that produced it."""
    from . import engine as eng
    llm = getattr(engine, "llm", None)
    cfg = {"prompt_version": eng.PROMPT_VERSION, "top_sources": eng.TOP_SOURCES, "candidates": eng.CANDIDATES,
           "min_dense_llm": eng.MIN_DENSE_LLM, "min_dense_extractive": eng.MIN_DENSE_EXTRACTIVE,
           "min_lexical_light": eng.MIN_LEXICAL_LIGHT, "light_mode": LIGHT,
           "llm_configured": bool(llm and llm.available), "llm_model": getattr(llm, "model", None),
           "llm_fallback": getattr(llm, "fallback", None), "index_version": getattr(engine, "index_version", None)}
    import hashlib
    import json as _json
    cfg["config_id"] = hashlib.sha256(_json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:12]
    return cfg


def record_answer_config(state_dir: str, cfg: dict) -> dict:
    """Appends the config to state/answer_config_history.jsonl when it differs from the last entry.
    Rolling back = restoring the previous entry's values (env vars / index version), which the history lists."""
    import json as _json
    import time as _time
    path = os.path.join(state_dir, "answer_config_history.jsonl")
    last = None
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    last = _json.loads(line)
    except (OSError, ValueError):
        pass
    if last and last.get("config_id") == cfg["config_id"]:
        return {"changed": False, "previous": last.get("previous_config_id")}
    os.makedirs(state_dir, exist_ok=True)
    entry = dict(cfg, recorded_at=_time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
                 previous_config_id=last.get("config_id") if last else None)
    with open(path, "a", encoding="utf-8") as f:
        f.write(_json.dumps(entry) + "\n")
    return {"changed": True, "previous": entry["previous_config_id"]}


def answer_config_history(state_dir: str, limit: int = 20) -> list:
    import json as _json
    try:
        with open(os.path.join(state_dir, "answer_config_history.jsonl"), encoding="utf-8") as f:
            rows = [_json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError):
        return []
    return rows[-limit:][::-1]
