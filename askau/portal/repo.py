"""Content repository of the simulated bank portal: versions, lifecycle states, maker-checker, publication log.

Lifecycle of a version:  draft -> pending_approval -> approved -> published
                                         \\-> rejected          published -> superseded (by a newer version)
A content item can be withdrawn (explicit publication event) and a previously approved version can be restored
(a new publication event re-publishing that version's content as a new version; history is never overwritten).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid

from .. import guard

BOOTSTRAP_PROVENANCE = ("bootstrap: imported from the Dec 18 2026 crawl of AU's public website. Demonstration "
                        "snapshot only; not bank-approved and not delivered by an official AU Bank API.")
PORTAL_PROVENANCE = "simulated-portal: created and approved through the demo portal's maker-checker workflow."


class PortalError(ValueError):
    pass


def body_hash(title: str, url: str, sections: list[dict]) -> str:
    canon = json.dumps({"title": title, "url": url, "sections": sections}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def now_iso(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t or time.time()))


class ContentRepo:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        # timeout: several API workers share this file; writers wait for each other instead of failing
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=60)
        self.db.execute("PRAGMA busy_timeout=60000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.RLock()
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS versions (
            content_id TEXT NOT NULL, version INTEGER NOT NULL, state TEXT NOT NULL,
            title TEXT NOT NULL, url TEXT NOT NULL, category TEXT NOT NULL, doc_type TEXT NOT NULL,
            sections TEXT NOT NULL, hash TEXT NOT NULL, provenance TEXT NOT NULL,
            effective_from TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
            submitted_at TEXT, reviewed_by TEXT, reviewed_at TEXT, review_note TEXT,
            published_at TEXT, validation TEXT,
            PRIMARY KEY (content_id, version));
        CREATE TABLE IF NOT EXISTS events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, content_id TEXT NOT NULL, version INTEGER,
            event TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL, note TEXT);
        CREATE INDEX IF NOT EXISTS ix_versions_state ON versions(state);
        """)
        try:  # content validity window end (Point 2); added after the first schema
            self.db.execute("ALTER TABLE versions ADD COLUMN effective_to TEXT")
        except sqlite3.OperationalError:
            pass

    # ---------- helpers ----------
    def _q(self, sql, args=(), one=False):
        with self.lock:
            cur = self.db.execute(sql, args)
            cols = [d[0] for d in cur.description] if cur.description else []
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        return (rows[0] if rows else None) if one else rows

    def _event(self, cid, version, event, actor, note=None):
        self._q("INSERT INTO events (content_id, version, event, actor, at, note) VALUES (?,?,?,?,?,?)",
                (cid, version, event, actor, now_iso(), note))

    def get(self, cid: str, version: int | None = None) -> dict | None:
        if version is None:
            r = self._q("SELECT * FROM versions WHERE content_id=? ORDER BY version DESC LIMIT 1", (cid,), one=True)
        else:
            r = self._q("SELECT * FROM versions WHERE content_id=? AND version=?", (cid, version), one=True)
        if r:
            r["sections"] = json.loads(r["sections"])
            r["validation"] = json.loads(r["validation"]) if r["validation"] else None
        return r

    def published(self, cid: str) -> dict | None:
        r = self._q("SELECT content_id, version FROM versions WHERE content_id=? AND state='published'", (cid,), one=True)
        return self.get(cid, r["version"]) if r else None

    def snapshot_version(self) -> int:
        r = self._q("SELECT MAX(seq) AS s FROM events WHERE event IN ('published','withdrawn','restored')", one=True)
        return int(r["s"] or 0)

    # ---------- validation ----------
    @staticmethod
    def validate(title: str, url: str, sections: list[dict]) -> list[str]:
        errs = []
        if not title or len(title.strip()) < 3:
            errs.append("title is required")
        if not re.match(r"^https://[\w.-]+(/[\w\-./%?=&#()]*)?$", url or ""):
            errs.append("url must be an https URL")
        if not sections:
            errs.append("at least one section is required")
        total = 0
        for i, s in enumerate(sections or []):
            text = (s.get("text") or "").strip()
            total += len(text)
            if not text:
                errs.append(f"section {i + 1} is empty")
            if re.search(r"<\s*script|javascript:", text, re.I):
                errs.append(f"section {i + 1} contains script content")
            if guard.scan_sensitive(text).secrets:
                errs.append(f"section {i + 1} contains a credential-like value")
            if guard.injection_score(text):
                errs.append(f"section {i + 1} contains instruction-like text aimed at an AI assistant")
        if total < 40:
            errs.append("content is too short to be useful (min 40 characters)")
        return errs

    @staticmethod
    def validate_dates(effective_from: str | None, effective_to: str | None) -> list[str]:
        errs = []
        for name, v in (("effective_from", effective_from), ("effective_to", effective_to)):
            if v and not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
                errs.append(f"{name} must be YYYY-MM-DD")
        if effective_from and effective_to and not errs and effective_to < effective_from:
            errs.append("effective_to is before effective_from")
        return errs

    # ---------- maker ----------
    def create_draft(self, actor: str, title: str, url: str, sections: list[dict], category: str = "product",
                     doc_type: str = "html", content_id: str | None = None, effective_from: str | None = None,
                     effective_to: str | None = None) -> dict:
        sections = [{"section": (s.get("section") or "")[:200], "text": (s.get("text") or "").strip(),
                     "kind": s.get("kind") or "text", "page": s.get("page")} for s in sections or []]
        with self.lock:
            if content_id:
                latest = self.get(content_id)
                if not latest:
                    raise PortalError("unknown content_id")
                if latest["state"] in ("draft", "pending_approval"):
                    raise PortalError("this content already has an open draft; edit that draft instead")
                version = latest["version"] + 1
            else:
                content_id = "c-" + uuid.uuid4().hex[:12]
                version = 1
            self._q("""INSERT INTO versions (content_id, version, state, title, url, category, doc_type, sections, hash,
                       provenance, effective_from, effective_to, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (content_id, version, "draft", title.strip(), url.strip(), category, doc_type,
                     json.dumps(sections, ensure_ascii=False), body_hash(title.strip(), url.strip(), sections),
                     PORTAL_PROVENANCE, effective_from, effective_to, actor, now_iso()))
            self._event(content_id, version, "draft_created", actor)
        return self.get(content_id, version)

    def edit_draft(self, actor: str, cid: str, version: int, title: str, url: str, sections: list[dict]) -> dict:
        v = self.get(cid, version)
        if not v or v["state"] != "draft":
            raise PortalError("only drafts can be edited")
        if v["created_by"] != actor:
            raise PortalError("only the draft's author can edit it")
        sections = [{"section": (s.get("section") or "")[:200], "text": (s.get("text") or "").strip(),
                     "kind": s.get("kind") or "text", "page": s.get("page")} for s in sections or []]
        self._q("UPDATE versions SET title=?, url=?, sections=?, hash=?, validation=NULL WHERE content_id=? AND version=?",
                (title.strip(), url.strip(), json.dumps(sections, ensure_ascii=False),
                 body_hash(title.strip(), url.strip(), sections), cid, version))
        self._event(cid, version, "draft_edited", actor)
        return self.get(cid, version)

    def submit(self, actor: str, cid: str, version: int) -> dict:
        v = self.get(cid, version)
        if not v or v["state"] != "draft":
            raise PortalError("only drafts can be submitted")
        errs = self.validate(v["title"], v["url"], v["sections"]) + \
            self.validate_dates(v.get("effective_from"), v.get("effective_to"))
        self._q("UPDATE versions SET validation=? WHERE content_id=? AND version=?",
                (json.dumps({"ok": not errs, "errors": errs, "at": now_iso()}), cid, version))
        if errs:
            self._event(cid, version, "validation_failed", actor, "; ".join(errs))
            raise PortalError("validation failed: " + "; ".join(errs))
        self._q("UPDATE versions SET state='pending_approval', submitted_at=? WHERE content_id=? AND version=?",
                (now_iso(), cid, version))
        self._event(cid, version, "submitted", actor)
        return self.get(cid, version)

    # ---------- checker ----------
    def review(self, actor: str, cid: str, version: int, approve: bool, note: str = "") -> dict:
        with self.lock:
            v = self.get(cid, version)
            if not v or v["state"] != "pending_approval":
                raise PortalError("only versions pending approval can be reviewed")
            if v["created_by"] == actor:
                raise PortalError("maker-checker: the author cannot approve or reject their own content")
            if approve:
                clash = self.conflicts_for(cid, version)
                if clash:
                    raise PortalError("conflict: " + ", ".join(c["content_id"] for c in clash) +
                                      " already publishes this page for an overlapping period; withdraw it or set dates first")
            state = "approved" if approve else "rejected"
            self._q("UPDATE versions SET state=?, reviewed_by=?, reviewed_at=?, review_note=? WHERE content_id=? AND version=?",
                    (state, actor, now_iso(), note[:500], cid, version))
            self._event(cid, version, state, actor, note[:500] or None)
        return self.get(cid, version)

    def publish(self, actor: str, cid: str, version: int, event: str = "published") -> dict:
        with self.lock:
            v = self.get(cid, version)
            if not v or v["state"] != "approved":
                raise PortalError("only approved versions can be published")
            self._q("UPDATE versions SET state='superseded' WHERE content_id=? AND state='published'", (cid,))
            self._q("UPDATE versions SET state='published', published_at=? WHERE content_id=? AND version=?",
                    (now_iso(), cid, version))
            self._event(cid, version, event, actor)
        return self.get(cid, version)

    def withdraw(self, actor: str, cid: str, note: str = "") -> dict:
        with self.lock:
            v = self.published(cid)
            if not v:
                raise PortalError("no published version to withdraw")
            self._q("UPDATE versions SET state='withdrawn' WHERE content_id=? AND version=?", (cid, v["version"]))
            self._event(cid, v["version"], "withdrawn", actor, note[:500] or None)
        return self.get(cid, v["version"])

    def restore(self, actor: str, cid: str, version: int) -> dict:
        """Controlled restoration: copies a previously approved/published version into a new version that goes
        through approval again (maker = restorer). History is preserved; nothing is overwritten."""
        old = self.get(cid, version)
        if not old or old["state"] not in ("superseded", "withdrawn", "published"):
            raise PortalError("only previously published versions can be restored")
        latest = self.get(cid)
        if latest["state"] in ("draft", "pending_approval"):
            raise PortalError("this content already has an open draft")
        new_v = latest["version"] + 1
        self._q("""INSERT INTO versions (content_id, version, state, title, url, category, doc_type, sections, hash,
                   provenance, effective_from, created_by, created_at, review_note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (cid, new_v, "draft", old["title"], old["url"], old["category"], old["doc_type"],
                 json.dumps(old["sections"], ensure_ascii=False), old["hash"], old["provenance"], old["effective_from"],
                 actor, now_iso(), f"restoration of version {version}"))
        self._event(cid, new_v, "restore_requested", actor, f"from version {version}")
        return self.get(cid, new_v)

    # ---------- listing ----------
    def list(self, state: str | None = None, q: str = "", limit: int = 50, offset: int = 0) -> list[dict]:
        where, args = [], []
        if state:
            where.append("state=?")
            args.append(state)
        if q:
            where.append("(title LIKE ? OR url LIKE ?)")
            args += [f"%{q}%", f"%{q}%"]
        sql = ("SELECT content_id, version, state, title, url, category, provenance, created_by, reviewed_by, "
               "published_at, created_at FROM versions" + (" WHERE " + " AND ".join(where) if where else "") +
               " ORDER BY created_at DESC, content_id LIMIT ? OFFSET ?")
        return self._q(sql, tuple(args) + (limit, offset))

    def counts(self) -> dict:
        return {r["state"]: r["n"] for r in self._q("SELECT state, COUNT(*) AS n FROM versions GROUP BY state")}

    def history(self, cid: str) -> list[dict]:
        return self._q("SELECT * FROM events WHERE content_id=? ORDER BY seq", (cid,))

    # ---------- content governance (Point 2: stale and conflicting content) ----------
    @staticmethod
    def _norm_url(u: str) -> str:
        from urllib.parse import urlsplit
        x = urlsplit((u or "").strip())
        return (x.netloc.lower().removeprefix("www.") + x.path.rstrip("/").lower()) or (u or "").lower()

    @staticmethod
    def _overlap(a_from, a_to, b_from, b_to) -> bool:
        lo = max(a_from or "0000-00-00", b_from or "0000-00-00")
        hi = min(a_to or "9999-12-31", b_to or "9999-12-31")
        return lo <= hi

    def conflicts_for(self, cid: str, version: int | None = None) -> list[dict]:
        """Other live (published) items for the same page URL whose validity windows overlap this version.
        Two live answers for one page means the assistant could cite contradictory content."""
        v = self.get(cid, version)
        if not v:
            return []
        key = self._norm_url(v["url"])
        out = []
        for r in self._q("SELECT content_id, version, title, url, effective_from, effective_to FROM versions "
                         "WHERE state='published' AND content_id<>?", (cid,)):
            if self._norm_url(r["url"]) == key and self._overlap(v.get("effective_from"), v.get("effective_to"),
                                                                    r["effective_from"], r["effective_to"]):
                out.append({"content_id": r["content_id"], "version": r["version"], "title": r["title"],
                            "reason": "same page URL already published with an overlapping validity window"})
        return out

    def governance_report(self, today: str | None = None) -> dict:
        today = today or now_iso()[:10]
        pub = self._q("SELECT content_id, version, title, url, effective_from, effective_to, published_at, provenance "
                      "FROM versions WHERE state='published'")
        expired = [{"content_id": r["content_id"], "title": r["title"], "effective_to": r["effective_to"]}
                   for r in pub if r["effective_to"] and r["effective_to"] < today]
        upcoming = [{"content_id": r["content_id"], "title": r["title"], "effective_from": r["effective_from"]}
                    for r in pub if r["effective_from"] and r["effective_from"] > today]
        by_url: dict = {}
        for r in pub:
            by_url.setdefault(self._norm_url(r["url"]), []).append(r)
        dup = []
        for key, rows in by_url.items():
            if len(rows) < 2:
                continue
            for i, a in enumerate(rows):
                for b in rows[i + 1:]:
                    if self._overlap(a["effective_from"], a["effective_to"], b["effective_from"], b["effective_to"]):
                        dup.append({"url": a["url"], "content_ids": sorted([a["content_id"], b["content_id"]])})
        return {"checked_at": now_iso(), "published": len(pub),
                "expired_still_published": expired[:50], "expired_count": len(expired),
                "not_yet_effective": upcoming[:50], "not_yet_effective_count": len(upcoming),
                "conflicting_live_pages": dup[:50], "conflict_count": len(dup),
                "note": "expired items are already excluded from answers by the engine; withdraw them in the portal"}

    # ---------- mock content API views (published content only) ----------
    def manifest(self) -> dict:
        """Complete inventory: every item that is published or has been explicitly withdrawn.
        Contract: an item absent from the manifest has never been published; withdrawal is always explicit."""
        with self.lock:
            snap = self.snapshot_version()
            pub = self._q("SELECT content_id, version, hash, published_at FROM versions WHERE state='published' "
                          "ORDER BY content_id")
            wd = self._q("""SELECT v.content_id, MAX(v.version) AS version FROM versions v WHERE v.state='withdrawn'
                            AND NOT EXISTS (SELECT 1 FROM versions p WHERE p.content_id=v.content_id AND p.state='published')
                            GROUP BY v.content_id ORDER BY v.content_id""")
        items = [{"content_id": r["content_id"], "version": r["version"], "hash": r["hash"], "status": "published",
                  "published_at": r["published_at"]} for r in pub]
        items += [{"content_id": r["content_id"], "version": r["version"], "status": "withdrawn"} for r in wd]
        return {"snapshot_version": snap, "generated_at": now_iso(), "published_total": len(pub),
                "withdrawn_total": len(wd), "items": items}

    def published_page(self, page: int, page_size: int) -> dict:
        with self.lock:
            snap = self.snapshot_version()
            total = self._q("SELECT COUNT(*) AS n FROM versions WHERE state='published'", one=True)["n"]
            rows = self._q("SELECT content_id, version FROM versions WHERE state='published' ORDER BY content_id "
                           "LIMIT ? OFFSET ?", (page_size, (page - 1) * page_size))
            items = [self.get(r["content_id"], r["version"]) for r in rows]
        pages = max(1, -(-total // page_size))
        out = []
        for v in items:
            out.append({"content_id": v["content_id"], "version": v["version"], "status": "published",
                        "hash": v["hash"], "title": v["title"], "url": v["url"], "category": v["category"],
                        "doc_type": v["doc_type"], "sections": v["sections"], "effective_from": v["effective_from"],
                        "effective_to": v.get("effective_to"),
                        "published_at": v["published_at"], "provenance": v["provenance"],
                        "approved_by": v["reviewed_by"]})
        return {"snapshot_version": snap, "page": page, "page_size": page_size, "total_pages": pages,
                "published_total": total, "items": out}


def import_bootstrap(repo: ContentRepo, chunks_path: str, actor: str = "bootstrap-import") -> dict:
    """Imports the existing crawled corpus (data/chunks.jsonl, derived from the Dec 18 crawl) as the initial
    published demonstration snapshot. One content item per page URL, one section per existing chunk, stable
    content_id derived from the URL. No approval record is invented: reviewed_by stays empty and provenance says
    'bootstrap'. Idempotent: pages already imported are skipped."""
    pages: dict[str, dict] = {}
    with open(chunks_path, encoding="utf-8") as f:
        for line in f:
            c = json.loads(line)
            p = pages.setdefault(c["url"], {"title": c["title"], "category": c["category"],
                                            "doc_type": c.get("doc_type", "html"), "fetched_at": c.get("fetched_at"),
                                            "sections": []})
            p["sections"].append({"section": c.get("section", ""), "text": c["text"], "kind": c.get("kind", "text"),
                                  "page": c.get("page")})
    added = 0
    with repo.lock:
        repo.db.execute("BEGIN IMMEDIATE")  # take the write lock first: a second worker waits, then skips everything
        try:
            for url, p in pages.items():
                cid = "crawl-" + hashlib.sha1(url.encode()).hexdigest()[:12]
                if repo._q("SELECT 1 AS x FROM versions WHERE content_id=?", (cid,), one=True):
                    continue
                at = p["fetched_at"] or now_iso()
                repo.db.execute("""INSERT INTO versions (content_id, version, state, title, url, category, doc_type,
                    sections, hash, provenance, created_by, created_at, published_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (cid, 1, "published", p["title"], url, p["category"], p["doc_type"],
                     json.dumps(p["sections"], ensure_ascii=False), body_hash(p["title"], url, p["sections"]),
                     BOOTSTRAP_PROVENANCE, actor, at, at))
                repo.db.execute("INSERT INTO events (content_id, version, event, actor, at, note) VALUES (?,?,?,?,?,?)",
                                (cid, 1, "published", actor, now_iso(), "bootstrap demonstration snapshot"))
                added += 1
            repo.db.execute("COMMIT")
        except Exception:
            repo.db.execute("ROLLBACK")
            raise
    return {"pages": len(pages), "imported": added, "skipped_existing": len(pages) - added}
