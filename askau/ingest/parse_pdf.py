"""PDF -> page sections. Tables extracted as pipe rows so rates/charges stay intact.

Runs pdfplumber in a subprocess per file with a timeout (isolates malformed or
hostile PDFs from the main process).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys

MAX_PAGES = 80

_WORKER = r'''
import json, sys, re
import pdfplumber
path, max_pages = sys.argv[1], int(sys.argv[2])
out = {"title": "", "pages": []}
with pdfplumber.open(path) as pdf:
    meta = pdf.metadata or {}
    out["title"] = (meta.get("Title") or "").strip()
    for i, page in enumerate(pdf.pages[:max_pages]):
        tables = []
        bboxes = []
        try:
            for t in page.find_tables():
                rows = t.extract()
                lines = []
                for r in rows:
                    cells = [re.sub(r"\s+", " ", c or "").strip() for c in r]
                    cells = [c for c in cells if c]
                    if cells:
                        lines.append(" | ".join(cells))
                if lines:
                    tables.append("\n".join(lines))
                    bboxes.append(t.bbox)
        except Exception:
            pass
        try:
            p2 = page
            for bb in bboxes:
                p2 = p2.outside_bbox(bb)
            text = p2.extract_text() or ""
        except Exception:
            text = page.extract_text() or ""
        out["pages"].append({"page": i + 1, "text": text, "tables": tables})
print(json.dumps(out))
'''


def parse_pdf(path: str, timeout: int = 90) -> dict:
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _WORKER, path, str(MAX_PAGES)],
                           capture_output=True, timeout=timeout, text=True)
        if r.returncode != 0:
            return {"title": "", "pages": [], "error": r.stderr[-300:]}
        return json.loads(r.stdout)
    except subprocess.TimeoutExpired:
        return {"title": "", "pages": [], "error": "timeout"}


def pdf_sections(doc: dict) -> list[dict]:
    """Returns [{'path': [...], 'text': str, 'kind': 'text'|'table', 'page': n}]"""
    out = []
    for p in doc.get("pages", []):
        text = re.sub(r"[ \t]+", " ", p.get("text") or "").strip()
        if text:
            # first non-trivial line of the page is a useful heading proxy
            first = next((l.strip() for l in text.splitlines() if len(l.strip()) > 6), "")
            out.append({"path": [f"Page {p['page']}", first[:90]], "text": text, "kind": "text", "page": p["page"]})
        for t in p.get("tables", []):
            out.append({"path": [f"Page {p['page']}", "Table"], "text": t, "kind": "table", "page": p["page"]})
    return out
