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

from . import config, usage
from .engine import Engine
from .guard import scan_sensitive
from .portal import routes as portal_routes
from .portal.repo import ContentRepo, import_bootstrap
from .store import SessionStore, StoreUnavailable
from .sync import DailyScheduler, KnowledgeStore, MockBankAPISource, SyncJobs, SyncPipeline

DATA = os.environ.get("ASKAU_DATA", "data")          # bundled index (used until the first verified sync)
STATE = os.environ.get("ASKAU_STATE_DIR", "state")
PORTAL_ENABLED = os.environ.get("ASKAU_PORTAL", "1").lower() not in ("0", "false", "no")
# Where the sync reads published content. Unset: this server's own mock content API, called in-process through
# the same HTTP routes (no port assumptions). Set it to point at a separately hosted content API.
CONTENT_API_URL = os.environ.get("ASKAU_CONTENT_API_URL", "")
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
kb: KnowledgeStore | None = None
jobs: SyncJobs | None = None
scheduler: DailyScheduler | None = None
_lock = threading.Lock()
store: SessionStore | None = None
hits: dict[str, deque] = defaultdict(deque)
metrics = {"requests": 0, "by_status": defaultdict(int), "latency_ms": deque(maxlen=500), "feedback": defaultdict(int),
           "guards": defaultdict(int)}


def get_engine() -> Engine:
    global engine
    with _lock:
        if engine is None:
            try:
                engine = Engine(get_kb().active_dir())
            except RuntimeError as e:
                # e.g. the active version was synced in light mode (no vectors) and we now run in full mode
                log.warning("active knowledge version unusable in this mode (%s); serving the bundled index",
                            str(e)[:120])
                engine = Engine(DATA)
            if not engine.index.light:
                engine.index.embedder.model()  # warm up
    return engine


def get_kb() -> KnowledgeStore:
    global kb
    if kb is None:
        kb = KnowledgeStore(STATE, DATA)
    return kb


def _swap_engine(version_id: str):
    """Loads the newly activated, verified knowledge version and swaps it in. The old engine keeps serving
    until the new one is fully loaded; if loading fails the pointer is rolled back to the previous version."""
    global engine
    prev = engine.index.data_dir if engine else DATA
    try:
        new = Engine(get_kb().active_dir())
    except Exception:
        log.error("activated index failed to load; rolling back to previous version")
        prev_id = os.path.basename(prev)
        if prev != DATA:
            get_kb().activate(prev_id)
        else:
            try:
                os.remove(get_kb().active_pointer)
            except FileNotFoundError:
                pass
        raise
    with _lock:
        engine = new
    _note_config()
    import gc
    gc.collect()
    try:  # hand freed memory of the old index back to the OS (glibc); harmless elsewhere
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


def _make_pipeline() -> SyncPipeline:
    import httpx
    tok = os.environ.get("ASKAU_CONTENT_API_TOKEN", "")
    headers = {"Authorization": f"Bearer {tok}"} if tok else {}
    if CONTENT_API_URL:
        client, base = httpx.Client(timeout=60, headers=headers), CONTENT_API_URL
    else:
        from fastapi.testclient import TestClient  # in-process HTTP client over the ASGI app
        client, base = TestClient(app, headers=headers), "http://askau.internal/mock-bank-api/v1"
    light = config.LIGHT
    return SyncPipeline(MockBankAPISource(base, client), get_kb(),
                        embedder=None if light else get_engine().index.embedder, lexical_only=light)


def get_jobs() -> SyncJobs:
    global jobs
    if jobs is None:
        jobs = SyncJobs(_make_pipeline, on_activated=_swap_engine, log_path=os.path.join(STATE, "ops_jobs.jsonl"),
                        kb=get_kb())
    return jobs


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


CURRENT_CONFIG: dict = {}


def _note_config():
    """Point 5: version the answer configuration (prompt, model, thresholds, index) and log changes."""
    global CURRENT_CONFIG
    try:
        CURRENT_CONFIG = config.answer_config(get_engine())
        ch = config.record_answer_config(STATE, CURRENT_CONFIG)
        if ch["changed"]:
            log.info(json.dumps({"evt": "answer_config_changed", "config_id": CURRENT_CONFIG["config_id"],
                                 "previous": ch["previous"]}))
    except Exception as e:  # never block startup or a swap on bookkeeping
        log.warning(json.dumps({"evt": "answer_config_record_failed", "error": type(e).__name__}))


@app.on_event("startup")
def _startup():
    if PORTAL_ENABLED:
        repo = ContentRepo(os.environ.get("ASKAU_PORTAL_DB", os.path.join(STATE, "portal.db")))
        portal_routes.set_repo(repo)
        if not repo.counts() and os.environ.get("ASKAU_PORTAL_BOOTSTRAP", "1") != "0":
            res = import_bootstrap(repo, os.path.join(DATA, "chunks.jsonl"))
            log.info(json.dumps({"evt": "portal_bootstrap_import", **res}))
    get_engine()
    get_store()
    threading.Thread(target=_sweeper, daemon=True, name="session-sweeper").start()
    global scheduler
    if PORTAL_ENABLED and os.environ.get("ASKAU_SYNC_SCHEDULE", "1") != "0":
        scheduler = DailyScheduler(get_jobs(), float(os.environ.get("ASKAU_SYNC_INTERVAL_H", "24")),
                                   float(os.environ.get("ASKAU_SYNC_FIRST_DELAY_S", "300")))
        scheduler.start()
    _note_config()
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
    session_id: str | None = Field(None, max_length=64)
    session_token: str | None = Field(None, max_length=128)
    request_id: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")  # idempotency key per message
    site_id: str | None = Field(None, max_length=64, pattern=r"^[\w.-]*$")


# Bounded concurrent answer generation (CPU/RAM protection); independent sessions still run in parallel.
CHAT_SLOTS = threading.BoundedSemaphore(int(os.environ.get("ASKAU_MAX_CONCURRENT_CHATS", "4")))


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


def _client_fingerprint(request: Request) -> str:
    return request.headers.get("user-agent", "")[:300]


@app.post("/v1/chat")
def chat(body: ChatIn, request: Request):
    _rate_limit(request.client.host if request.client else "?")
    st = get_store()
    site = body.site_id or ""
    client = _client_fingerprint(request)
    try:
        sid, new_token, _new = st.open(body.session_id, body.session_token, client, site)
    except StoreUnavailable:
        raise HTTPException(503, "Chat is temporarily unavailable. Please try again shortly.")
    with st.lock(sid):  # same-session turns are processed one at a time, in order
        cached = st.replay(sid, body.request_id) if not _new else None
        if cached is not None:  # retried submission: return the stored answer, no duplicate turn
            return {"session_id": sid, **cached, "replayed": True}
        history = st.history(sid)
        if not CHAT_SLOTS.acquire(timeout=20):
            raise HTTPException(503, "AskAU is busy. Please try again in a moment.")
        try:
            res = get_engine().answer(body.message, history)
        except Exception:
            log.exception("engine failure")
            res = {"status": "error", "answer": "Sorry, something went wrong. Please try again.", "sources": [],
                   "follow_ups": []}
        finally:
            CHAT_SLOTS.release()
        public = {k: res.get(k) for k in ("status", "answer", "sources", "follow_ups", "query_lang", "mode",
                                          "latency_ms", "confidence", "guard", "cached")}
        # only the redacted user text and a truncated answer are stored (no secrets)
        try:
            st.append_turn(sid, scan_sensitive(body.message).redacted, res.get("answer", "")[:600], body.request_id,
                           public)
        except StoreUnavailable:
            log.warning("could not store chat turn")
    metrics["requests"] += 1
    usage.record_answer(res.get("mode") or "", bool(res.get("cached")))
    metrics["by_status"][res.get("status", "?")] += 1
    if res.get("guard"):
        metrics["guards"][res["guard"]] += 1
    if "latency_ms" in res:
        metrics["latency_ms"].append(res["latency_ms"])
    # structured log without user content
    log.info(json.dumps({"evt": "chat", "status": res.get("status"), "guard": res.get("guard"),
                         "lang": res.get("query_lang"), "mode": res.get("mode"), "ms": res.get("latency_ms"),
                         "n_src": len(res.get("sources", [])), "config_id": CURRENT_CONFIG.get("config_id")}))
    out = {"session_id": sid, **public}
    if new_token:
        out["session_token"] = new_token  # returned once; the widget keeps it in sessionStorage for this tab
    return out


class EndIn(BaseModel):
    session_id: str = Field(..., max_length=64)
    session_token: str = Field(..., max_length=128)
    site_id: str | None = Field(None, max_length=64, pattern=r"^[\w.-]*$")


@app.post("/v1/session/end")
def end_session(body: EndIn, request: Request):
    """Ends a conversation now (the widget's "new chat" button): the credential is revoked and history deleted."""
    try:
        ok = get_store().end(body.session_id, body.session_token, _client_fingerprint(request), body.site_id or "")
    except StoreUnavailable:
        raise HTTPException(503, "temporarily unavailable")
    return {"ok": ok}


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
                        "latency_p50_ms": p(0.5), "latency_p95_ms": p(0.95)},
            "llm_usage": usage.snapshot(),
            "answer_config": CURRENT_CONFIG, "answer_config_history": config.answer_config_history(STATE, 5),
            "environment": {"env": config.ENV, "light_mode": config.LIGHT,
                            "llm_configured": get_engine().llm.available if hasattr(get_engine(), "llm") else None,
                            "llm_model": getattr(getattr(get_engine(), "llm", None), "model", None),
                            "admin_auth": config.admin_status(), "store": _store_kind(),
                            "portal_enabled": PORTAL_ENABLED}}


def _store_kind():
    try:
        return get_store().kind
    except Exception:
        return "unavailable"


@app.post("/v1/admin/sync")
def admin_sync(authorization: str = Header("")):
    """On-demand sync (Point 3 core): same pipeline and job manager as the daily schedule."""
    config.require_admin(authorization)
    if not PORTAL_ENABLED:
        raise HTTPException(409, "content sync is disabled (ASKAU_PORTAL=0)")
    return get_jobs().start("admin")


@app.get("/v1/admin/sync")
def admin_sync_status(authorization: str = Header("")):
    config.require_admin(authorization)
    k = get_kb()
    src_snap = portal_routes.repo().snapshot_version() if PORTAL_ENABLED else None
    act = (get_engine().index.meta.get("sync") or {}).get("snapshot_version")
    gov = portal_routes.repo().governance_report() if PORTAL_ENABLED else None
    return {"jobs": get_jobs().status(), "content_governance": gov,
            "source_snapshot_version": src_snap, "active_snapshot_version": act,
            "index_behind_source": (src_snap is not None and (act is None or act < src_snap)), "active_version": k.active_id() or "bundled data/ (pre-sync)",
            "active_dir_meta": get_engine().index.meta.get("sync"), "versions": k.versions(),
            "next_scheduled_run": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(scheduler.next_run))
            if scheduler and scheduler.next_run else None,
            # synchronisation freshness only; content validity (is a rate still effective?) is a separate question
            "freshness_note": "last_success is sync freshness, not proof that each document is currently valid"}


class RecoverIn(BaseModel):
    version_id: str = Field(..., max_length=60, pattern=r"^[0-9TZs-]+$")
    reason: str = Field(..., min_length=3, max_length=300)


@app.post("/v1/admin/index/recover")
def admin_recover(body: RecoverIn, authorization: str = Header("")):
    """Point 5: re-activate a previously verified index version (integrity re-checked first). Does not change
    the bank portal's published content; restore content in the portal instead when that is what is needed."""
    config.require_admin(authorization)
    snap = portal_routes.repo().snapshot_version() if PORTAL_ENABLED else None
    return get_jobs().recover(body.version_id, body.reason, "admin", snap)


app.include_router(portal_routes.portal)
app.include_router(portal_routes.content_api)


@app.get("/")
def root():
    return FileResponse(os.path.join(WEB, "index.html"))


app.mount("/", StaticFiles(directory=WEB), name="web")
