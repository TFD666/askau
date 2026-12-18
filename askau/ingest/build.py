"""Snapshot -> chunks.jsonl (+ facts.jsonl, ingest_report.json).

python -m askau.ingest.build --snapshot snapshot --out data
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import Counter, defaultdict

from .parse_html import parse_html
from .parse_pdf import parse_pdf, pdf_sections

TARGET_CHARS = 900
MAX_CHARS = 1400
MIN_CHARS = 160

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
NUM_FACT = re.compile(r"(\d+(?:\.\d+)?\s?%|₹\s?[\d,]+(?:\.\d+)?|rs\.?\s?[\d,]+(?:\.\d+)?|inr\s?[\d,]+)", re.I)


def category(url: str, kind: str) -> str:
    u = url.lower()
    if any(k in u for k in ("previous-quarter", "archive", "previous-rate", "old-rate", "note-to-fixed-income-investors")):
        return "archive"
    if kind == "pdf":
        if "charge" in u or "soc" in u:
            return "charges"
        if "interest" in u or "rate" in u:
            return "rates"
        return "pdf"
    if "/blogs" in u:
        return "blog"
    if "interest-rate" in u or "rates" in u:
        return "rates"
    if "charges" in u:
        return "charges"
    if "faq" in u:
        return "faq"
    if any(k in u for k in ("policy", "policies", "terms", "disclosure", "regulatory", "codes", "consent")):
        return "policy"
    return "product"


def lang_of(text: str) -> str:
    letters = sum(c.isalpha() for c in text) or 1
    return "hi" if len(DEVANAGARI.findall(text)) / letters > 0.3 else "en"


def norm_for_dedup(t: str) -> str:
    return re.sub(r"\W+", " ", t.lower()).strip()


def split_text(text: str, kind: str) -> list[str]:
    if len(text) <= MAX_CHARS:
        return [text]
    lines = text.split("\n")
    if kind == "table":
        header, rows = lines[0], lines[1:]
        out, cur = [], [header]
        for r in rows:
            if sum(len(x) for x in cur) + len(r) > MAX_CHARS and len(cur) > 1:
                out.append("\n".join(cur))
                cur = [header]  # repeat header so every table chunk is self-describing
            cur.append(r)
        if len(cur) > 1:
            out.append("\n".join(cur))
        return out
    # text: pack lines (sentences if a line is huge) up to TARGET, overlap last unit
    units = []
    for ln in lines:
        if len(ln) > MAX_CHARS:
            units += re.split(r"(?<=[.!?।])\s+", ln)
        else:
            units.append(ln)
    out, cur, size = [], [], 0
    for u in units:
        if size + len(u) > TARGET_CHARS and cur:
            out.append("\n".join(cur))
            cur = [cur[-1]] if len(cur[-1]) < 300 else []
            size = sum(len(x) for x in cur)
        cur.append(u)
        size += len(u)
    if cur:
        out.append("\n".join(cur))
    return out


def merge_small(sections: list[dict]) -> list[dict]:
    """Merge tiny adjacent text sections that share a parent heading (cards, short FAQ answers keep Q+A)."""
    out: list[dict] = []
    for s in sections:
        prev = out[-1] if out else None
        if (prev and s["kind"] != "table" and prev["kind"] != "table"
                and len(prev["text"]) < MIN_CHARS * 3 and len(s["text"]) < MIN_CHARS * 3
                and prev["path"][:1] == s["path"][:1] and prev.get("page") == s.get("page")):
            label = s["path"][-1] if s["path"] and s["path"] != prev["path"] else ""
            if label and s["kind"] == "faq":
                prev["text"] += f"\n{label}\n{s['text']}"
            else:
                prev["text"] += ("\n" + label if label else "") + "\n" + s["text"]
            continue
        out.append(dict(s))
    return out


def build(snapshot: str, out_dir: str):
    os.makedirs(out_dir, exist_ok=True)
    recs = {}
    with open(os.path.join(snapshot, "manifest.jsonl"), encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            recs[r["url"]] = r
    rep = Counter()
    chunks, facts = [], []
    seen_chunk = {}
    canon_seen = {}
    pdf_cache_dir = os.path.join(out_dir, "pdf_cache")
    os.makedirs(pdf_cache_dir, exist_ok=True)

    for url, r in recs.items():
        rep["manifest_urls"] += 1
        if r.get("duplicate_of"):
            rep["dup_exact_bytes"] += 1
            continue
        if r.get("status") not in (200, 304) or not r.get("file"):
            rep[f"skip_status_{r.get('status')}"] += 1
            continue
        path = os.path.join(snapshot, r["file"])
        if not os.path.exists(path):
            rep["missing_file"] += 1
            continue
        kind = r.get("kind", "html")
        doc_url = r.get("final_url") or url
        if re.match(r"^https://www\.au\.bank\.in/(te|gu|mr|ta|kn|ml|bn|pa|as|or)(/|$)", doc_url):
            rep["skip_out_of_scope_language"] += 1
            continue
        if kind == "pdf":
            cache = os.path.join(pdf_cache_dir, os.path.basename(path) + ".json")
            if os.path.exists(cache):
                doc = json.load(open(cache, encoding="utf-8"))
            else:
                doc = parse_pdf(path)
                json.dump(doc, open(cache, "w", encoding="utf-8"))
            if doc.get("error"):
                rep["pdf_parse_error"] += 1
                continue
            title = doc.get("title") or doc_url.rsplit("/", 1)[-1].replace("-", " ").replace(".pdf", "")
            sections = pdf_sections(doc)
            rep["pdf_docs"] += 1
        else:
            html = open(path, encoding="utf-8", errors="replace").read()
            d = parse_html(html)
            canon = d.get("canonical")
            if canon:
                canon = re.sub(r"^https?://publish-p\d+-e\d+\.adobeaemcloud\.com", "https://www.au.bank.in", canon)
                if canon.rstrip("/") != doc_url.rstrip("/") and canon in canon_seen:
                    rep["dup_canonical"] += 1
                    continue
                canon_seen[canon] = doc_url
            title = d["title"]
            sections = [{"path": s.path, "text": s.text, "kind": s.kind, "page": None} for s in d["sections"]]
            if doc_url.rstrip("/").endswith("/support/contact-us") and d.get("care_number"):
                # the toll-free number lives in the site header (removed as navigation); keep it once, on Contact Us
                sections.insert(0, {"path": ["Customer care"], "kind": "text", "page": None,
                                    "text": f"AU Small Finance Bank customer care number (shown on every page of the site): "
                                            f"{d['care_number']}. Contact Us page: {doc_url}"})
            rep["html_docs"] += 1
        cat = category(doc_url, kind)
        sections = merge_small(sections)
        doc_chunks = 0
        for s in sections:
            for piece in split_text(s["text"], s["kind"]):
                if len(piece.strip()) < 40:
                    continue
                key = hashlib.sha1(norm_for_dedup(piece).encode()).hexdigest()
                if key in seen_chunk:
                    rep["dup_chunks_dropped"] += 1
                    seen_chunk[key]["also_on"] = seen_chunk[key].get("also_on", 0) + 1
                    continue
                path_str = " > ".join(p for p in s["path"] if p and p != title)
                cid = hashlib.sha1(f"{doc_url}#{len(chunks)}#{key}".encode()).hexdigest()[:12]
                c = {
                    "id": cid, "url": doc_url, "title": title, "section": path_str, "kind": s["kind"],
                    "category": cat, "doc_type": kind, "page": s.get("page"), "lang": lang_of(piece),
                    "text": piece, "fetched_at": r.get("fetched_at"), "lastmod": r.get("sitemap_lastmod"),
                    "doc_sha256": r.get("sha256"),
                }
                seen_chunk[key] = c
                chunks.append(c)
                doc_chunks += 1
                # facts: table rows / lines carrying a rate or amount, kept verbatim with provenance
                if s["kind"] == "table" or cat in ("rates", "charges"):
                    lines = piece.split("\n")
                    header = lines[0] if s["kind"] == "table" else ""
                    for ln in lines[1:] if s["kind"] == "table" else lines:
                        if NUM_FACT.search(ln):
                            facts.append({"chunk_id": cid, "url": doc_url, "title": title, "section": path_str,
                                          "header": header, "row": ln[:400], "page": s.get("page"),
                                          "category": cat, "fetched_at": r.get("fetched_at")})
        rep["chunks"] = len(chunks)
        if doc_chunks == 0:
            rep["docs_without_text"] += 1

    # site-wide boilerplate (app promos, "why bank with us" blocks) repeats across many pages: drop it
    boiler = {c["id"] for c in chunks if c.get("also_on", 0) >= 4}
    if boiler:
        rep["boilerplate_chunks_dropped"] = len(boiler)
        chunks = [c for c in chunks if c["id"] not in boiler]
        facts = [x for x in facts if x["chunk_id"] not in boiler]
        rep["chunks"] = len(chunks)
    for c in chunks:
        c.pop("also_on", None)
    with open(os.path.join(out_dir, "chunks.jsonl"), "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    with open(os.path.join(out_dir, "facts.jsonl"), "w", encoding="utf-8") as f:
        for x in facts:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    by_cat = Counter(c["category"] for c in chunks)
    report = {**rep, "facts": len(facts), "chunks_by_category": by_cat,
              "chunks_by_lang": Counter(c["lang"] for c in chunks)}
    json.dump(report, open(os.path.join(out_dir, "ingest_report.json"), "w"), indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", default="snapshot")
    ap.add_argument("--out", default="data")
    a = ap.parse_args()
    build(a.snapshot, a.out)
