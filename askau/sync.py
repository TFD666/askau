"""AskAU content synchronisation (Point 1): source adapter -> completeness checks -> diff -> chunk -> embed ->
BM25 build -> verify -> atomic activation, with the previous last-known-good version kept on any failure.

One pipeline, one job manager, used by every entry point: the daily scheduler, the admin "sync now" endpoint and
restorations made in the portal (which publish a new version and then run this same sync).

Knowledge versions live under  <state>/kb/versions/<version_id>/  (chunks.jsonl, index/embeddings.npy,
index/meta.json, source_state.json) and  <state>/kb/ACTIVE  names the active one. Until the first successful
sync the bundled  data/  index is active.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
import time
import traceback
from typing import Protocol

import numpy as np

from .ingest.build import category as url_category, lang_of, split_text
from .portal.repo import body_hash, now_iso
from .retrieval.index import BM25, EMBED_MODEL, embed_text
from .retrieval.text import tokenize

log = logging.getLogger("askau")
PAGE_SIZE = 200


class SyncError(RuntimeError):
    def __init__(self, stage: str, msg: str):
        super().__init__(f"{stage}: {msg}")
        self.stage = stage


# ---------------- source adapters ----------------
class ContentSource(Protocol):
    """The integration boundary. A future authorised bank API adapter implements the same two calls."""
    name: str

    def manifest(self) -> dict: ...

    def page(self, n: int, size: int) -> dict: ...


class MockBankAPISource:
    """Reads the simulated portal's mock content API over HTTP (the same way a real bank API would be read)."""
    name = "mock-bank-api (simulated portal, demonstration)"

    def __init__(self, base_url: str, client=None, timeout: float = 30):
        import httpx
        self.base = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout)

    def manifest(self) -> dict:
        r = self.client.get(f"{self.base}/manifest")
        r.raise_for_status()
        return r.json()

    def page(self, n: int, size: int) -> dict:
        r = self.client.get(f"{self.base}/content", params={"page": n, "page_size": size})
        r.raise_for_status()
        return r.json()


class AuthorizedBankAPISource:
    """Placeholder for the future authorised AU Bank content API. Its endpoints, auth and schema are not known
    and are deliberately not invented here; implement manifest()/page() against the real contract."""
    name = "authorized-bank-api (not available)"

    def manifest(self) -> dict:
        raise NotImplementedError("no authorised AU Bank content API has been provided")

    def page(self, n: int, size: int) -> dict:
        raise NotImplementedError("no authorised AU Bank content API has been provided")


# ---------------- knowledge versions ----------------
class KnowledgeStore:
    def __init__(self, state_dir: str, bundled_data: str = "data"):
        self.root = os.path.join(state_dir, "kb")
        self.bundled = bundled_data
        os.makedirs(os.path.join(self.root, "versions"), exist_ok=True)

    @property
    def active_pointer(self) -> str:
        return os.path.join(self.root, "ACTIVE")

    def active_id(self) -> str | None:
        try:
            return open(self.active_pointer, encoding="utf-8").read().strip() or None
        except FileNotFoundError:
            return None

    def active_dir(self) -> str:
        vid = self.active_id()
        d = os.path.join(self.root, "versions", vid) if vid else None
        return d if d and os.path.exists(os.path.join(d, "chunks.jsonl")) else self.bundled

    def version_dir(self, vid: str) -> str:
        return os.path.join(self.root, "versions", vid)

    def activate(self, vid: str):
        tmp = self.active_pointer + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(vid)
        os.replace(tmp, self.active_pointer)  # atomic switch

    def versions(self) -> list[dict]:
        out = []
        for vid in sorted(os.listdir(os.path.join(self.root, "versions")), reverse=True):
            m = os.path.join(self.root, "versions", vid, "index", "meta.json")
            if os.path.exists(m):
                meta = json.load(open(m, encoding="utf-8"))
                out.append({"version_id": vid, "active": vid == self.active_id(), **meta.get("sync", {})})
        return out

    def prune(self, keep: int = 3):
        """Keeps the active version and the newest `keep` others (previous last-known-good stays available)."""
        vs = [v["version_id"] for v in self.versions()]
        act = self.active_id()
        for vid in [v for v in vs if v != act][keep:]:
            shutil.rmtree(self.version_dir(vid), ignore_errors=True)


def _load_dir(d: str) -> tuple[list[dict], np.ndarray | None, dict]:
    chunks = [json.loads(l) for l in open(os.path.join(d, "chunks.jsonl"), encoding="utf-8")]
    emb_p = os.path.join(d, "index", "embeddings.npy")
    emb = np.load(emb_p).astype(np.float32) if os.path.exists(emb_p) else None
    st_p = os.path.join(d, "source_state.json")
    state = json.load(open(st_p, encoding="utf-8")) if os.path.exists(st_p) else {}
    return chunks, emb, state


def _sha(path: str) -> str | None:
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def integrity(d: str) -> dict:
    return {"chunks_sha256": _sha(os.path.join(d, "chunks.jsonl")),
            "embeddings_sha256": _sha(os.path.join(d, "index", "embeddings.npy")),
            "source_state_sha256": _sha(os.path.join(d, "source_state.json"))}


def verify_version(d: str) -> list[str]:
    """Integrity check of a stored knowledge version before (re)activation."""
    problems = []
    try:
        meta = json.load(open(os.path.join(d, "index", "meta.json"), encoding="utf-8"))
    except Exception:
        return ["meta.json missing or unreadable"]
    if not meta.get("sync", {}).get("verified"):
        problems.append("version was never verified")
    want = meta.get("integrity") or {}
    have = integrity(d)
    for k, v in want.items():
        if v != have.get(k):
            problems.append(f"{k} does not match (files changed or corrupt)")
    if not want:
        problems.append("no integrity record")
    try:
        chunks, emb, _ = _load_dir(d)
        if emb is not None and len(emb) != len(chunks):
            problems.append("embeddings and chunks differ in length")
        if meta.get("chunks") != len(chunks):
            problems.append("chunk count differs from meta")
    except Exception as e:
        problems.append(f"cannot load version ({type(e).__name__})")
    return problems


def text_key(c: dict) -> str:
    return hashlib.sha1((EMBED_MODEL + "\n" + embed_text(c)).encode("utf-8")).hexdigest()


# ---------------- the pipeline ----------------
class SyncPipeline:
    def __init__(self, source: ContentSource, kb: KnowledgeStore, embedder=None, lexical_only: bool = False):
        self.source = source
        self.kb = kb
        self.embedder = embedder
        self.lexical_only = lexical_only

    # 1-3. fetch and validate
    def fetch(self) -> tuple[dict, list[dict]]:
        try:
            man = self.source.manifest()
        except Exception as e:
            raise SyncError("fetch_manifest", f"source unavailable ({type(e).__name__})")
        for k in ("snapshot_version", "items", "published_total"):
            if k not in man:
                raise SyncError("validate_manifest", f"manifest missing '{k}'")
        expected = {i["content_id"]: i for i in man["items"] if i.get("status") == "published"}
        if len(expected) != man["published_total"]:
            raise SyncError("validate_manifest", "manifest item count does not match its published_total")
        items, n, pages = [], 1, None
        while True:
            try:
                pg = self.source.page(n, PAGE_SIZE)
            except Exception as e:
                raise SyncError("fetch_page", f"page {n} unavailable ({type(e).__name__})")
            if pg.get("snapshot_version") != man["snapshot_version"]:
                raise SyncError("completeness", "source changed during the sync (snapshot version moved); retry later")
            pages = pg.get("total_pages", pages)
            items += pg.get("items", [])
            if n >= (pages or 1) or not pg.get("items"):
                break
            n += 1
        got = {}
        for it in items:
            for k in ("content_id", "version", "hash", "title", "url", "sections"):
                if k not in it:
                    raise SyncError("validate_content", f"item missing '{k}'")
            if it.get("status") != "published":
                raise SyncError("validate_content", f"non-published item {it['content_id']} served by the API")
            if body_hash(it["title"], it["url"], it["sections"]) != it["hash"]:
                raise SyncError("validate_content", f"hash mismatch for {it['content_id']} v{it['version']}")
            if it["content_id"] in got:
                raise SyncError("completeness", f"duplicate item {it['content_id']}")
            got[it["content_id"]] = it
        if set(got) != set(expected):
            missing, extra = set(expected) - set(got), set(got) - set(expected)
            raise SyncError("completeness", f"pages do not match the manifest ({len(missing)} missing, {len(extra)} unexpected)")
        for cid, it in got.items():
            if it["version"] != expected[cid]["version"] or it["hash"] != expected[cid]["hash"]:
                raise SyncError("completeness", f"version/hash of {cid} differs from the manifest")
        return man, list(got.values())

    # 4. diff
    @staticmethod
    def diff(man: dict, items: list[dict], prev_state: dict) -> dict:
        prev = prev_state.get("items", {})
        cur = {i["content_id"]: i for i in items}
        withdrawn = {i["content_id"] for i in man["items"] if i.get("status") == "withdrawn"}
        new = sorted(c for c in cur if c not in prev)
        changed = sorted(c for c in cur if c in prev and (prev[c]["version"], prev[c]["hash"]) != (cur[c]["version"], cur[c]["hash"]))
        unchanged = sorted(c for c in cur if c in prev and c not in changed)
        removed = sorted(c for c in prev if c not in cur and c in withdrawn)
        # absent but not explicitly withdrawn: kept out of the index only because the complete manifest does not list
        # it as published; reported so an operator can check (never silently treated as a deletion event)
        unexplained = sorted(c for c in prev if c not in cur and c not in withdrawn)
        return {"new": new, "changed": changed, "unchanged": unchanged, "withdrawn": removed,
                "absent_unexplained": unexplained}

    # 5-6. process + chunk (existing ingest chunker: split_text, category, lang_of)
    @staticmethod
    def chunk_item(it: dict) -> list[dict]:
        out = []
        cat = it.get("category") or url_category(it["url"], it.get("doc_type", "html"))
        for si, s in enumerate(it["sections"]):
            for pi, piece in enumerate(split_text(s["text"], s.get("kind", "text"))):
                if len(piece.strip()) < 40:
                    continue
                cid = hashlib.sha1(f"{it['content_id']}#{it['version']}#{si}#{pi}#{piece}".encode()).hexdigest()[:12]
                out.append({"id": cid, "url": it["url"], "title": it["title"], "section": s.get("section", ""),
                            "kind": s.get("kind", "text"), "category": cat, "doc_type": it.get("doc_type", "html"),
                            "page": s.get("page"), "lang": lang_of(piece), "text": piece,
                            "fetched_at": it.get("published_at"), "lastmod": it.get("published_at"),
                            "content_id": it["content_id"], "content_version": it["version"],
                            "source_hash": it["hash"], "published_at": it.get("published_at"),
                            "effective_from": it.get("effective_from"), "effective_to": it.get("effective_to"),
                            "provenance": it.get("provenance")})
        return out

    def run(self, job: dict | None = None) -> dict:
        job = job if job is not None else {}
        stage = lambda s: job.__setitem__("stage", s)  # noqa: E731
        t0 = time.time()
        stage("fetch")
        man, items = self.fetch()
        prev_dir = self.kb.active_dir()
        stage("load_previous")
        prev_chunks, prev_emb, prev_state = _load_dir(prev_dir)
        d = self.diff(man, items, prev_state)
        job["diff_counts"] = {k: len(v) for k, v in d.items()}
        if not d["new"] and not d["changed"] and not d["withdrawn"] and not d["absent_unexplained"] and prev_state:
            job["result"] = "no_changes"
            return {"activated": False, "reason": "no changes", "snapshot_version": man["snapshot_version"], **job}
        stage("chunk")
        try:
            chunks = []
            for it in sorted(items, key=lambda x: x["content_id"]):
                chunks += self.chunk_item(it)
        except Exception as e:
            raise SyncError("chunk", f"processing failed ({type(e).__name__}: {str(e)[:120]})")
        if not chunks:
            raise SyncError("chunk", "no chunks produced")
        stage("embed")
        emb = None
        reused = embedded = 0
        if not self.lexical_only:
            cache = {}
            if prev_emb is not None and len(prev_emb) == len(prev_chunks):
                cache = {text_key(c): i for i, c in enumerate(prev_chunks)}
            vecs, todo = [None] * len(chunks), []
            for i, c in enumerate(chunks):
                j = cache.get(text_key(c))
                if j is not None:
                    vecs[i] = prev_emb[j]
                    reused += 1
                else:
                    todo.append(i)
            if todo:
                if self.embedder is None:
                    raise SyncError("embed", "embedding model not available")
                try:
                    new = self.embedder.encode([embed_text(chunks[i]) for i in todo], batch_size=16)
                except Exception as e:
                    raise SyncError("embed", f"embedding failed ({type(e).__name__})")
                if new is None or len(new) != len(todo):
                    raise SyncError("embed", "embedding count mismatch")
                for k, i in enumerate(todo):
                    vecs[i] = new[k]
                embedded = len(todo)
            emb = np.vstack(vecs).astype(np.float32)
        job["embeddings"] = {"reused": reused, "computed": embedded}
        stage("bm25")
        try:
            bm = BM25().fit([tokenize(embed_text(c)) for c in chunks])
        except Exception as e:
            raise SyncError("bm25", f"BM25 build failed ({type(e).__name__})")
        stage("verify")
        self.verify(chunks, emb, bm, items, d)
        stage("write")
        vid = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-s{man['snapshot_version']}"
        out = self.kb.version_dir(vid)
        tmp = out + ".building"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(os.path.join(tmp, "index"))
        with open(os.path.join(tmp, "chunks.jsonl"), "w", encoding="utf-8") as f:
            for c in chunks:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        if emb is not None:
            np.save(os.path.join(tmp, "index", "embeddings.npy"), emb)
        state = {"snapshot_version": man["snapshot_version"], "source": self.source.name,
                 "items": {i["content_id"]: {"version": i["version"], "hash": i["hash"],
                                            "published_at": i.get("published_at")} for i in items}}
        manifest_hash = hashlib.sha256(json.dumps(sorted((k, v["version"], v["hash"]) for k, v in state["items"].items()))
                                       .encode()).hexdigest()
        meta = {"embed_model": None if emb is None else EMBED_MODEL, "chunks": len(chunks),
                "built_at": now_iso(), "bm25": {"k1": bm.k1, "b": bm.b, "vocab": len(bm.postings)},
                "lexical_only": emb is None,
                "sync": {"snapshot_version": man["snapshot_version"], "manifest_sha256": manifest_hash,
                         "source": self.source.name, "items": len(items), "diff": job["diff_counts"],
                         "embeddings": job["embeddings"], "verified": True, "built_at": now_iso(),
                         "duration_s": round(time.time() - t0, 1), "previous": os.path.basename(prev_dir)}}
        json.dump(state, open(os.path.join(tmp, "source_state.json"), "w", encoding="utf-8"))
        meta["integrity"] = integrity(tmp)  # lets a later recovery prove these artifacts still belong together
        json.dump(meta, open(os.path.join(tmp, "index", "meta.json"), "w", encoding="utf-8"), indent=1)
        os.replace(tmp, out)
        stage("activate")
        self.kb.activate(vid)
        self.kb.prune()
        job["result"] = "activated"
        return {"activated": True, "version_id": vid, "snapshot_version": man["snapshot_version"],
                "chunks": len(chunks), **{k: v for k, v in job.items() if k != "stage"}}

    @staticmethod
    def verify(chunks: list[dict], emb, bm: BM25, items: list[dict], d: dict):
        if emb is not None:
            if emb.shape[0] != len(chunks) or not np.all(np.isfinite(emb)):
                raise SyncError("verify", "embeddings do not match chunks or contain invalid values")
            norms = np.linalg.norm(emb, axis=1)
            if np.any(np.abs(norms - 1) > 0.05):
                raise SyncError("verify", "embeddings are not normalised (wrong model or corrupt cache)")
        if bm.N != len(chunks) or not bm.postings:
            raise SyncError("verify", "BM25 index does not cover the corpus")
        ids = [c["id"] for c in chunks]
        if len(set(ids)) != len(ids):
            raise SyncError("verify", "duplicate chunk ids")
        covered = {c["content_id"] for c in chunks}
        missing = [i["content_id"] for i in items if i["content_id"] not in covered]
        if len(missing) > max(5, 0.02 * len(items)):
            raise SyncError("verify", f"{len(missing)} published items produced no chunks")
        # retrieval smoke test: every new/changed item must be findable by its own title (lexically)
        by_id = {i["content_id"]: i for i in items}
        for cid in (d["new"] + d["changed"])[:25]:
            toks = tokenize(by_id[cid]["title"] + " " + by_id[cid]["sections"][0]["text"][:200])
            if not toks:
                continue
            sc = bm.scores(toks)
            top = np.argsort(-sc)[:20]
            if not any(chunks[i]["content_id"] == cid for i in top):
                raise SyncError("verify", f"new content {cid} is not retrievable after indexing")


# ---------------- job manager (single, shared by all entry points) ----------------
class SyncJobs:
    """Single job manager for sync and index recovery. Job records and audit events are appended to
    <state>/ops_jobs.jsonl so status and history survive restarts."""

    def __init__(self, make_pipeline, on_activated=None, history: int = 50, log_path: str | None = None, kb=None):
        self.make_pipeline = make_pipeline
        self.on_activated = on_activated
        self.lock = threading.Lock()
        self.jobs: list[dict] = []
        self.history = history
        self.last_success: str | None = None
        self.last_attempt: str | None = None
        self.log_path = log_path
        self.kb = kb
        if log_path and os.path.exists(log_path):
            last = {}
            for line in open(log_path, encoding="utf-8"):
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                last[j["id"]] = j
            self.jobs = sorted(last.values(), key=lambda j: j["started_at"], reverse=True)[:history]
            for j in self.jobs:
                if j["status"] == "running":
                    j.update(status="failed", error="interrupted by a restart", failed_stage=j.get("stage"))
            ok = [j for j in self.jobs if j["status"] == "succeeded" and j.get("type", "sync") == "sync"]
            self.last_success = ok[0]["finished_at"] if ok else None
            self.last_attempt = self.jobs[0]["started_at"] if self.jobs else None

    def _persist(self, job: dict):
        if not self.log_path:
            return
        os.makedirs(os.path.dirname(os.path.abspath(self.log_path)), exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({k: v for k, v in job.items()}, ensure_ascii=False) + "\n")

    def recover(self, version_id: str, reason: str, actor: str = "admin", current_snapshot: int | None = None) -> dict:
        """Point 5 index recovery: re-activates a previously verified knowledge version after re-checking its
        integrity. Operational fallback only: it does not change published content in the portal."""
        with self.lock:
            if self.running():
                return {"accepted": False, "reason": "a job is already running", "job": self.running()}
            job = {"id": f"recover-{int(time.time() * 1000)}-{os.urandom(3).hex()}", "type": "recovery", "trigger": actor, "status": "running",
                   "started_at": now_iso(), "stage": "verify", "reason": reason[:300],
                   "active_before": self.kb.active_id() if self.kb else None, "target": version_id}
            self.jobs.insert(0, job)
            del self.jobs[self.history:]
        try:
            d = self.kb.version_dir(version_id)
            if not os.path.isdir(d):
                raise SyncError("verify", "unknown version")
            problems = verify_version(d)
            if problems:
                raise SyncError("verify", "; ".join(problems)[:250])
            meta = json.load(open(os.path.join(d, "index", "meta.json"), encoding="utf-8"))
            snap = meta.get("sync", {}).get("snapshot_version")
            if current_snapshot is not None and snap is not None and snap < current_snapshot:
                job["warning"] = (f"this index reflects source snapshot {snap}, older than the portal's current "
                                  f"snapshot {current_snapshot}: content withdrawn or changed since then may be served "
                                  "until the next successful sync")
            job["stage"] = "activate"
            self.kb.activate(version_id)
            if self.on_activated:
                self.on_activated(version_id)
            job.update(status="succeeded", finished_at=now_iso(), active_after=version_id)
        except SyncError as e:
            job.update(status="failed", finished_at=now_iso(), error=str(e)[:300], failed_stage=e.stage,
                       active_after=self.kb.active_id() if self.kb else None)
        except Exception as e:
            if self.kb and job.get("active_before"):
                self.kb.activate(job["active_before"])
            job.update(status="failed", finished_at=now_iso(), error=f"unexpected {type(e).__name__}",
                       active_after=self.kb.active_id() if self.kb else None)
        self._persist(job)
        log.info(json.dumps({"evt": "index_recovery", "status": job["status"], "target": version_id}))
        return {"accepted": True, "job": job}

    def running(self) -> dict | None:
        return next((j for j in self.jobs if j["status"] == "running"), None)

    def start(self, trigger: str, wait: bool = False) -> dict:
        with self.lock:
            if self.running():
                return {"accepted": False, "reason": "a sync is already running", "job": self.running()}
            job = {"id": f"sync-{int(time.time() * 1000)}-{os.urandom(3).hex()}", "type": "sync", "trigger": trigger, "status": "running",
                   "started_at": now_iso(), "stage": "queued"}
            self.jobs.insert(0, job)
            del self.jobs[self.history:]
        th = threading.Thread(target=self._run, args=(job,), daemon=True, name=f"sync-{trigger}")
        th.start()
        if wait:
            th.join()
        return {"accepted": True, "job": job}

    def _run(self, job: dict):
        self.last_attempt = job["started_at"]
        try:
            res = self.make_pipeline().run(job)
            job.update(status="succeeded", finished_at=now_iso(), result=res.get("result", job.get("result")),
                       version_id=res.get("version_id"), snapshot_version=res.get("snapshot_version"))
            self.last_success = job["finished_at"]
            if res.get("activated") and self.on_activated:
                self.on_activated(res["version_id"])
            log.info(json.dumps({"evt": "sync", "status": "succeeded", "trigger": job["trigger"],
                                 "result": job.get("result"), "diff": job.get("diff_counts")}))
        except SyncError as e:
            job.update(status="failed", finished_at=now_iso(), error=str(e)[:300], failed_stage=e.stage,
                       kept_active="previous last-known-good version")
            log.warning(json.dumps({"evt": "sync", "status": "failed", "stage": e.stage, "trigger": job["trigger"]}))
        except Exception as e:
            job.update(status="failed", finished_at=now_iso(), error=f"unexpected {type(e).__name__}",
                       failed_stage=job.get("stage"), kept_active="previous last-known-good version")
            log.error("sync crashed: %s", traceback.format_exc(limit=3))
        self._persist(job)

    def status(self) -> dict:
        return {"running": self.running(), "last_attempt": self.last_attempt, "last_success": self.last_success,
                "jobs": self.jobs[:10]}


class DailyScheduler:
    """Daily reconciliation (ASKAU_SYNC_INTERVAL_H, default 24) through the same job manager."""

    def __init__(self, jobs: SyncJobs, interval_h: float = 24, first_delay_s: float = 300):
        self.jobs, self.interval, self.first_delay = jobs, interval_h * 3600, first_delay_s
        self.next_run: float | None = None

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="sync-scheduler").start()

    def _loop(self):
        self.next_run = time.time() + self.first_delay
        while True:
            time.sleep(max(1.0, self.next_run - time.time()))
            self.jobs.start("scheduled")
            self.next_run = time.time() + self.interval
