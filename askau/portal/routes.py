"""HTTP routes for the simulated bank portal (/portal/api/...) and its mock content API (/mock-bank-api/v1/...).

Roles (demo): ASKAU_PORTAL_USERS="alice:editor:<token>,bob:approver:<token>". Tokens are never logged. Without
configured users the portal is read-only (fail safe). The mock content API serves published content only; if
ASKAU_CONTENT_API_TOKEN is set it requires that bearer token (AskAU's sync sends it).
"""
from __future__ import annotations

import os
import secrets

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

from .repo import ContentRepo, PortalError

portal = APIRouter(prefix="/portal/api", tags=["simulated bank portal (demo)"])
content_api = APIRouter(prefix="/mock-bank-api/v1", tags=["mock bank content API (demo)"])
_repo: ContentRepo | None = None


def set_repo(repo: ContentRepo):
    global _repo
    _repo = repo


def repo() -> ContentRepo:
    if _repo is None:
        raise HTTPException(503, "portal not initialised")
    return _repo


def _users() -> dict[str, tuple[str, str]]:
    out = {}
    for part in os.environ.get("ASKAU_PORTAL_USERS", "").split(","):
        bits = part.strip().split(":", 2)
        if len(bits) == 3 and bits[1] in ("editor", "approver") and len(bits[2]) >= 12:
            out[bits[2]] = (bits[0], bits[1])
    return out


def _who(authorization: str, role: str) -> str:
    users = _users()
    if not users:
        raise HTTPException(503, "portal users are not configured (read-only)")
    tok = (authorization or "").removeprefix("Bearer ").strip()
    for t, (name, r) in users.items():
        if secrets.compare_digest(t.encode(), tok.encode()):
            if r != role:
                raise HTTPException(403, f"this action needs the {role} role")
            return name
    raise HTTPException(401, "portal login required")


def _err(e: PortalError):
    raise HTTPException(409, str(e))


class Section(BaseModel):
    section: str = Field("", max_length=200)
    text: str = Field(..., max_length=20000)
    kind: str = Field("text", pattern="^(text|table|faq)$")


class DraftIn(BaseModel):
    title: str = Field(..., max_length=300)
    url: str = Field(..., max_length=500)
    sections: list[Section] = Field(..., max_length=100)
    category: str = Field("product", max_length=30)
    content_id: str | None = Field(None, max_length=40)
    effective_from: str | None = Field(None, max_length=30)
    effective_to: str | None = Field(None, max_length=30)


class ReviewIn(BaseModel):
    approve: bool
    note: str = Field("", max_length=500)


class NoteIn(BaseModel):
    note: str = Field("", max_length=500)


# ---------------- portal (maker / checker) ----------------
@portal.get("/whoami")
def whoami(authorization: str = Header("")):
    tok = (authorization or "").removeprefix("Bearer ").strip()
    for t, (name, r) in _users().items():
        if secrets.compare_digest(t.encode(), tok.encode()):
            return {"user": name, "role": r}
    raise HTTPException(401, "portal login required")


@portal.get("/content")
def list_content(state: str | None = Query(None, max_length=20), q: str = Query("", max_length=100),
                 limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return {"counts": repo().counts(), "items": repo().list(state, q, limit, offset)}


@portal.get("/content/{cid}")
def get_content(cid: str, version: int | None = None):
    v = repo().get(cid, version)
    if not v:
        raise HTTPException(404, "not found")
    return {"version": v, "history": repo().history(cid), "conflicts": repo().conflicts_for(cid, v["version"])}


@portal.get("/governance")
def governance():
    """Stale and conflicting published content (read-only)."""
    return repo().governance_report()


@portal.post("/drafts")
def create_draft(body: DraftIn, authorization: str = Header("")):
    who = _who(authorization, "editor")
    try:
        return repo().create_draft(who, body.title, body.url, [s.model_dump() for s in body.sections], body.category,
                                   content_id=body.content_id, effective_from=body.effective_from,
                                   effective_to=body.effective_to)
    except PortalError as e:
        _err(e)


@portal.put("/drafts/{cid}/{version}")
def edit_draft(cid: str, version: int, body: DraftIn, authorization: str = Header("")):
    who = _who(authorization, "editor")
    try:
        return repo().edit_draft(who, cid, version, body.title, body.url, [s.model_dump() for s in body.sections])
    except PortalError as e:
        _err(e)


@portal.post("/drafts/{cid}/{version}/submit")
def submit(cid: str, version: int, authorization: str = Header("")):
    who = _who(authorization, "editor")
    try:
        return repo().submit(who, cid, version)
    except PortalError as e:
        _err(e)


@portal.post("/review/{cid}/{version}")
def review(cid: str, version: int, body: ReviewIn, authorization: str = Header("")):
    who = _who(authorization, "approver")
    try:
        return repo().review(who, cid, version, body.approve, body.note)
    except PortalError as e:
        _err(e)


@portal.post("/publish/{cid}/{version}")
def publish(cid: str, version: int, authorization: str = Header("")):
    who = _who(authorization, "approver")
    try:
        return repo().publish(who, cid, version)
    except PortalError as e:
        _err(e)


@portal.post("/withdraw/{cid}")
def withdraw(cid: str, body: NoteIn, authorization: str = Header("")):
    who = _who(authorization, "approver")
    try:
        return repo().withdraw(who, cid, body.note)
    except PortalError as e:
        _err(e)


@portal.post("/restore/{cid}/{version}")
def restore(cid: str, version: int, authorization: str = Header("")):
    who = _who(authorization, "editor")
    try:
        return repo().restore(who, cid, version)
    except PortalError as e:
        _err(e)


# ---------------- mock content API (published content only) ----------------
def _api_auth(authorization: str):
    want = os.environ.get("ASKAU_CONTENT_API_TOKEN", "")
    if want and not secrets.compare_digest((authorization or "").encode(), f"Bearer {want}".encode()):
        raise HTTPException(401, "content API token required")


@content_api.get("/manifest")
def manifest(authorization: str = Header("")):
    _api_auth(authorization)
    return repo().manifest()


@content_api.get("/content")
def content_page(page: int = Query(1, ge=1), page_size: int = Query(200, ge=1, le=500), authorization: str = Header("")):
    _api_auth(authorization)
    return repo().published_page(page, page_size)


@content_api.get("/content/{cid}")
def content_item(cid: str, authorization: str = Header("")):
    _api_auth(authorization)
    v = repo().published(cid)
    if not v:
        raise HTTPException(404, "no published version")
    return {k: v[k] for k in ("content_id", "version", "hash", "title", "url", "category", "doc_type", "sections",
                              "effective_from", "effective_to", "published_at", "provenance")} | {"status": "published",
                                                                                  "approved_by": v["reviewed_by"]}
