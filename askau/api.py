"""AskAU HTTP API (versioned) + static widget/demo.

uvicorn askau.api:app --port 8000
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import config
from .engine import Engine
from .guard import scan_sensitive
from .store import SessionStore

DATA = os.environ.get("ASKAU_DATA", "data")
SNAPSHOT = os.environ.get("ASKAU_SNAPSHOT", "snapshot")
WEB = os.path.join(os.path.dirname(__file__), "..", "web")
RATE_PER_MIN = int(os.environ.get("ASKAU_RATE_PER_MIN", "20"))
MAX_TURNS = 6

log = logging.getLogger("askau")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

app = FastAPI(title="AskAU API", version="1.0.0",
              description="Grounded conversational search over AU Small Finance Bank's public website.")
# CORS (Finding 10): explicit, environment-specific allowlist. The widget itself runs in an iframe served from this
# API's own origin, so it needs no CORS at all; the allowlist only covers registered sites that call the API directly.
# Unsafe production config (wildcard) stops startup instead of silently allowing every origin.
CORS_ORIGINS = config.cors_origins()
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_credentials=False,
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

engine: Engine | None = None
_lock = threading.Lock()
store: SessionStore | None = None
hits: dict[str, deque] = defaultdict(deque)
metrics = {"requests": 0, "by_status": defaultdict(int), "latency_ms": deque(maxlen=500), "feedback": defaultdict(int),
           "guards": defaultdict(int)}


def get_engine() -> Engine:
    global engine
    with _lock:
        if engine is None:
            engine = Engine(DATA)
            if not engine.index.light:
                engine.index.embedder.model()  # warm up
    return engine


def get_store() -> SessionStore:
    global store
    with _lock:
        if store is None:
            store = SessionStore()
    return store


def _sweeper():
    while True:
        time.sleep(60)
        try:
            get_store().sweep()
        except Exception:
            log.warning("session sweep failed")


@app.on_event("startup")
def _startup():
    get_engine()
    get_store()
    threading.Thread(target=_sweeper, daemon=True, name="session-sweeper").start()
    # Finding 6: report only whether the admin secret is configured, never its value
    log.info(json.dumps({"evt": "startup", "env": config.ENV, "admin_auth": config.admin_status(),
                         "session_store": get_store().kind, "light_mode": config.LIGHT,
                         "mode": "llm" if get_engine().llm.available else "extractive",
                         "cors_origins": len(CORS_ORIGINS)}))


# Finding 5: validation errors never echo submitted values (FastAPI's default 422 body includes "input").
@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    errs = []
    for e in exc.errors()[:10]:
        loc = [str(x) for x in e.get("loc", ()) if x != "body"]
        errs.append({"field": ".".join(loc) or "body", "error": config.safe_error_type(e.get("type", ""))})
    log.info(json.dumps({"evt": "validation_error", "path": request.url.path, "fields": [x["field"] for x in errs]}))
    return JSONResponse(status_code=422, content={"error": "invalid_request", "detail": errs})


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": "http_error", "detail": str(exc.detail)[:200]},
                        headers=getattr(exc, "headers", None))


class ChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    session_id: str | None = Field(None, max_length=128)


class FeedbackIn(BaseModel):
    session_id: str = Field(..., max_length=128)
    helpful: bool
    reason: str | None = Field(None, max_length=200)


def _rate_limit(ip: str):
    now = time.time()
    q = hits[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= RATE_PER_MIN:
        raise HTTPException(429, "Too many requests. Please wait a minute.")
    q.append(now)


def _client_fingerprint(request: Request) -> str:
    return request.headers.get("user-agent", "")[:300]


@app.post("/v1/chat")
def chat(body: ChatIn, request: Request):
    _rate_limit(request.client.host if request.client else "?")
    sid, history, _new = get_store().open(body.session_id, _client_fingerprint(request))
    try:
        res = get_engine().answer(body.message, history)
    except Exception:
        log.exception("engine failure")
        res = {"status": "error", "answer": "Sorry, something went wrong. Please try again, or call AU customer care "
                                            "on 1800 1200 1200.", "sources": [], "follow_ups": []}
    # history stores only the redacted user text and the answer (no secrets kept in memory)
    history.append({"role": "user", "content": scan_sensitive(body.message).redacted})
    history.append({"role": "assistant", "content": res.get("answer", "")[:600]})
    get_store().save(sid, history[-MAX_TURNS * 2:])
    metrics["requests"] += 1
    metrics["by_status"][res.get("status", "?")] += 1
    if res.get("guard"):
        metrics["guards"][res["guard"]] += 1
    if "latency_ms" in res:
        metrics["latency_ms"].append(res["latency_ms"])
    # structured log without user content
    log.info(json.dumps({"evt": "chat", "status": res.get("status"), "guard": res.get("guard"),
                         "lang": res.get("query_lang"), "mode": res.get("mode"), "ms": res.get("latency_ms"),
                         "n_src": len(res.get("sources", []))}))
    public = {k: res.get(k) for k in ("status", "answer", "sources", "follow_ups", "query_lang", "mode",
                                      "latency_ms", "confidence", "guard", "cached")}
    return {"session_id": sid, **public}


class EndIn(BaseModel):
    session_id: str = Field(..., max_length=128)


@app.post("/v1/session/end")
def end_session(body: EndIn):
    """Ends a conversation now (the widget's "new chat" button); stored history is deleted."""
    get_store().end(body.session_id)
    return {"ok": True}


@app.post("/v1/feedback")
def feedback(body: FeedbackIn):
    metrics["feedback"]["up" if body.helpful else "down"] += 1
    return {"ok": True}


@app.get("/v1/health")
def health():
    e = get_engine()
    return {"ok": True, "chunks": len(e.index.chunks), "index_built": e.index_version,
            "llm": e.llm.model if e.llm.available else None, "mode": "llm" if e.llm.available else "extractive",
            "light_mode": config.LIGHT}


def _read_json(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return None


@app.get("/v1/admin/status")
def admin_status(authorization: str = Header("")):
    config.require_admin(authorization)
    lat = sorted(metrics["latency_ms"])
    p = lambda q: lat[min(len(lat) - 1, int(q * len(lat)))] if lat else None
    return {"crawl": _read_json(os.path.join(SNAPSHOT, "crawl_summary.json")),
            "ingest": _read_json(os.path.join(DATA, "ingest_report.json")),
            "index": get_engine().index.meta,
            "traffic": {"requests": metrics["requests"], "by_status": metrics["by_status"],
                        "guards": metrics["guards"], "feedback": metrics["feedback"],
                        "latency_p50_ms": p(0.5), "latency_p95_ms": p(0.95)}}


@app.get("/")
def root():
    return FileResponse(os.path.join(WEB, "index.html"))


app.mount("/", StaticFiles(directory=WEB), name="web")
