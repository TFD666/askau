"""AskAU HTTP API (versioned) + static widget/demo.

uvicorn askau.api:app --port 8000
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
import uuid
from collections import OrderedDict, defaultdict, deque

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .engine import Engine

DATA = os.environ.get("ASKAU_DATA", "data")
SNAPSHOT = os.environ.get("ASKAU_SNAPSHOT", "snapshot")
WEB = os.path.join(os.path.dirname(__file__), "..", "web")
RATE_PER_MIN = int(os.environ.get("ASKAU_RATE_PER_MIN", "20"))
ADMIN_TOKEN = os.environ.get("ASKAU_ADMIN_TOKEN") or secrets.token_urlsafe(16)
SESSION_TTL = 30 * 60
MAX_TURNS = 6

log = logging.getLogger("askau")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

app = FastAPI(title="AskAU API", version="1.0.0",
              description="Grounded conversational search over AU Small Finance Bank's public website.")
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("ASKAU_CORS", "*").split(","),
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type", "Authorization"])

engine: Engine | None = None
_lock = threading.Lock()
sessions: OrderedDict[str, dict] = OrderedDict()
hits: dict[str, deque] = defaultdict(deque)
metrics = {"requests": 0, "by_status": defaultdict(int), "latency_ms": deque(maxlen=500), "feedback": defaultdict(int),
           "guards": defaultdict(int)}


def get_engine() -> Engine:
    global engine
    with _lock:
        if engine is None:
            engine = Engine(DATA)
            engine.index.embedder.model()  # warm up
    return engine


@app.on_event("startup")
def _startup():
    get_engine()
    log.info("AskAU ready. Admin token (this run only): %s", ADMIN_TOKEN)


class ChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    session_id: str | None = Field(None, max_length=64)


class FeedbackIn(BaseModel):
    session_id: str = Field(..., max_length=64)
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


def _session(sid: str | None) -> tuple[str, list]:
    now = time.time()
    for k in [k for k, v in sessions.items() if now - v["t"] > SESSION_TTL]:
        sessions.pop(k, None)
    if not sid or sid not in sessions:
        sid = uuid.uuid4().hex
        sessions[sid] = {"t": now, "history": []}
    sessions[sid]["t"] = now
    return sid, sessions[sid]["history"]


@app.post("/v1/chat")
def chat(body: ChatIn, request: Request):
    _rate_limit(request.client.host if request.client else "?")
    sid, history = _session(body.session_id)
    try:
        res = get_engine().answer(body.message, history)
    except Exception:
        log.exception("engine failure")
        res = {"status": "error", "answer": "Sorry, something went wrong. Please try again, or call AU customer care "
                                            "on 1800 1200 1200.", "sources": [], "follow_ups": []}
    # history stores only the redacted user text and the answer (no secrets kept in memory)
    from .guard import scan_sensitive
    history.append({"role": "user", "content": scan_sensitive(body.message).redacted})
    history.append({"role": "assistant", "content": res.get("answer", "")[:600]})
    del history[:-MAX_TURNS * 2]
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


@app.post("/v1/feedback")
def feedback(body: FeedbackIn):
    metrics["feedback"]["up" if body.helpful else "down"] += 1
    return {"ok": True}


@app.get("/v1/health")
def health():
    e = get_engine()
    return {"ok": True, "chunks": len(e.index.chunks), "index_built": e.index_version,
            "llm": e.llm.model if e.llm.available else None, "mode": "llm" if e.llm.available else "extractive"}


def _read_json(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return None


@app.get("/v1/admin/status")
def admin_status(authorization: str = Header("")):
    if not secrets.compare_digest(authorization, f"Bearer {ADMIN_TOKEN}"):
        raise HTTPException(401, "admin token required")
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
