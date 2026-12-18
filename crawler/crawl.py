#!/usr/bin/env python3
"""AskAU polite snapshot crawler (stdlib only, Python 3.10+).

Fetches public au.bank.in pages listed in its sitemaps, plus same-site PDFs
linked from those pages, and stores raw bytes + a manifest on disk. Everything
downstream (parsing, chunking, indexing, the demo, the benchmark) reads only
this frozen snapshot, so the live site is never hit at query time.

Politeness / safety:
  * honours robots.txt (Allow/Disallow + Crawl-delay if present)
  * one request at a time, >= --delay seconds apart (default 1.0s)
  * identifies itself with a clear User-Agent
  * exponential back-off on 429/5xx, honours Retry-After
  * aborts after N consecutive 403s (we do not try to get around bot protection)
  * resumable; re-runs send If-None-Match / If-Modified-Since (incremental refresh)
  * host allowlist, http(s) only, redirects re-checked against allowlist
  * hard caps on page count and response size

Usage:
  python crawl.py --out snapshot                # full crawl
  python crawl.py --out snapshot --max-pages 5  # smoke test
  python crawl.py --out snapshot --refresh      # conditional re-crawl of known URLs
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser

BASE = "https://www.au.bank.in"
ALLOWED_HOSTS = {"www.au.bank.in", "au.bank.in"}
UA = "AskAU-SnapshotBot/0.1 (hackathon prototype; polite 1 req/s; contact via AUreka/HackerEarth)"
MAX_BYTES = 25 * 1024 * 1024
# Never fetch auth / transactional surfaces or obvious non-content.
EXCLUDE_PATTERNS = [
    r"/sample-homepage", r"^https://www\.au\.bank\.in/content/", r"/campaigns?/",
    # regional-language copies other than Hindi are out of scope for this prototype (EN/HI/Hinglish)
    r"^https://www\.au\.bank\.in/(te|gu|mr|ta|kn|ml|bn|pa|as|or)(/|$)", r"login", r"netbanking", r"/apply-now", r"/otp",
    r"\.(jpg|jpeg|png|gif|svg|webp|ico|mp4|mp3|zip|css|js|woff2?|ttf|xlsx?|docx?)$",
]
EXCLUDE_RE = re.compile("|".join(EXCLUDE_PATTERNS), re.I)
AEM_ORIGIN_RE = re.compile(r"^https?://publish-p\d+-e\d+\.adobeaemcloud\.com", re.I)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm_url(u: str) -> str | None:
    try:
        p = urllib.parse.urlsplit(u.strip())
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or (p.hostname or "").lower() not in ALLOWED_HOSTS:
        return None
    path = re.sub(r"/{2,}", "/", p.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]
    # AEM serves the same page at /x and /x.html (the .html form redirect-loops); keep one form
    if path.lower().endswith(".html"):
        path = path[:-5] or "/"
    # drop fragments and tracking queries; keep no query at all (content pages do not need it)
    return urllib.parse.urlunsplit(("https", "www.au.bank.in", path, "", ""))


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("a", "link", "iframe", "embed", "object"):
            for k, v in attrs:
                if k in ("href", "src", "data") and v:
                    self.links.append(v)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # we follow redirects ourselves so each hop is allowlist-checked


class Crawler:
    def __init__(self, out: str, delay: float, max_pages: int, max_pdfs: int, refresh: bool,
                 follow_links: bool = True, page_cap: int = 4000):
        self.follow_links = follow_links and not max_pages
        self.page_cap = page_cap
        self.out = out
        self.raw_dir = os.path.join(out, "raw")
        os.makedirs(self.raw_dir, exist_ok=True)
        self.manifest_path = os.path.join(out, "manifest.jsonl")
        self.delay = delay
        self.max_pages = max_pages
        self.max_pdfs = max_pdfs
        self.refresh = refresh
        self.opener = urllib.request.build_opener(NoRedirect)
        self.last_req = 0.0
        self.consecutive_403 = 0
        self.known: dict[str, dict] = {}
        if os.path.exists(self.manifest_path):
            with open(self.manifest_path, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                        self.known[r["url"]] = r  # last record wins
                    except Exception:
                        pass
        self.robots = urllib.robotparser.RobotFileParser()
        self.stats = {"fetched": 0, "not_modified": 0, "errors": 0, "skipped_robots": 0,
                      "redirects": 0, "duplicates": 0}

    # ---------- HTTP ----------
    def _wait(self):
        dt = time.monotonic() - self.last_req
        if dt < self.delay:
            time.sleep(self.delay - dt)
        self.last_req = time.monotonic()

    def get(self, url: str, cond: dict | None = None, max_hops: int = 5):
        """Returns (final_url, status, headers, body, redirect_chain)."""
        chain = []
        cur = url
        for _ in range(max_hops + 1):
            if not self.robots.can_fetch(UA, cur):
                return cur, -1, {}, b"", chain
            headers = {"User-Agent": UA, "Accept": "text/html,application/pdf,application/xml;q=0.9,*/*;q=0.5",
                       "Accept-Encoding": "gzip", "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"}
            if cond:
                if cond.get("etag"):
                    headers["If-None-Match"] = cond["etag"]
                if cond.get("last_modified"):
                    headers["If-Modified-Since"] = cond["last_modified"]
            req = urllib.request.Request(cur, headers=headers)
            for attempt in range(4):
                self._wait()
                try:
                    resp = self.opener.open(req, timeout=30)
                    status, hdrs = resp.status, dict(resp.headers)
                    body = resp.read(MAX_BYTES + 1)
                    break
                except urllib.error.HTTPError as e:
                    status, hdrs = e.code, dict(e.headers or {})
                    body = e.read(MAX_BYTES + 1) if e.fp else b""
                    if status in (429, 500, 502, 503, 504) and attempt < 3:
                        ra = hdrs.get("Retry-After", "")
                        wait = int(ra) if ra.isdigit() else 2 ** (attempt + 2)
                        print(f"  {status} on {cur}, backing off {wait}s", flush=True)
                        time.sleep(min(wait, 120))
                        continue
                    break
                except Exception as e:  # network error
                    if attempt < 3:
                        time.sleep(2 ** (attempt + 1))
                        continue
                    return cur, 0, {"error": str(e)}, b"", chain
            if hdrs.get("Content-Encoding", "").lower() == "gzip" and body:
                try:
                    body = gzip.decompress(body)
                except OSError:
                    pass
            if status in (301, 302, 303, 307, 308):
                loc = hdrs.get("Location", "")
                nxt = norm_url(urllib.parse.urljoin(cur, loc))
                chain.append({"from": cur, "to": nxt or loc, "status": status})
                if not nxt:
                    return cur, status, hdrs, b"", chain  # off-site redirect: stop
                cur = nxt
                cond = None
                continue
            return cur, status, hdrs, body, chain
        return cur, 310, {}, b"", chain

    # ---------- sitemaps ----------
    def sitemap_urls(self) -> list[tuple[str, str | None, str]]:
        """Returns [(url, lastmod, sitemap_name)]"""
        seeds = list(dict.fromkeys(self.robots.site_maps() or []))
        for s in ("/sitemap-index.xml", "/sitemap.xml", "/blog-sitemap.xml"):
            u = BASE + s
            if u not in seeds:
                seeds.append(u)
        seen_maps, out, queue = set(), {}, list(seeds)
        while queue:
            sm = queue.pop(0)
            if sm in seen_maps:
                continue
            seen_maps.add(sm)
            final, status, hdrs, body, _ = self.get(sm)
            print(f"sitemap {sm} -> {status} ({len(body)} bytes)", flush=True)
            self._check_block(status)
            if status != 200 or not body:
                continue
            if body[:2] == b"\x1f\x8b":
                body = gzip.decompress(body)
            try:
                root = ET.fromstring(body)
            except ET.ParseError:
                continue
            ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
            for loc in root.findall(".//s:sitemap/s:loc", ns):
                queue.append(loc.text.strip())
            for u in root.findall(".//s:url", ns):
                loc = u.find("s:loc", ns)
                lm = u.find("s:lastmod", ns)
                if loc is None or not loc.text:
                    continue
                # AU's sitemap.xml lists the AEM origin host; map those paths onto the
                # public site so every request goes through the public CDN, never the origin.
                raw_loc = AEM_ORIGIN_RE.sub("https://www.au.bank.in", loc.text.strip())
                n = norm_url(raw_loc)
                if n and not EXCLUDE_RE.search(n):
                    out.setdefault(n, (n, lm.text.strip() if lm is not None and lm.text else None,
                                       sm.rsplit("/", 1)[-1]))
        return list(out.values())

    def _check_block(self, status: int):
        if status == 403:
            self.consecutive_403 += 1
            if self.consecutive_403 >= 5:
                print("\nSTOP: 5 consecutive 403s. The site is refusing this client; "
                      "we do not try to bypass bot protection. Exiting.", flush=True)
                sys.exit(2)
        elif status > 0:
            self.consecutive_403 = 0

    # ---------- storage ----------
    def save(self, rec: dict, body: bytes | None):
        if body is not None:
            ext = "pdf" if rec.get("kind") == "pdf" else "html"
            name = hashlib.sha1(rec["url"].encode()).hexdigest()[:16] + "." + ext
            with open(os.path.join(self.raw_dir, name), "wb") as f:
                f.write(body)
            rec["file"] = "raw/" + name
        with open(self.manifest_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.known[rec["url"]] = rec

    def fetch_one(self, url: str, lastmod: str | None, source: str, content_hashes: dict) -> bytes | None:
        prev = self.known.get(url)
        if prev and not self.refresh and prev.get("status") in (200, 304, 404, 410, -1):
            return None  # resume: already done
        cond = {"etag": prev.get("etag"), "last_modified": prev.get("last_modified")} if (prev and self.refresh) else None
        final, status, hdrs, body, chain = self.get(url, cond)
        self._check_block(status)
        ctype = (hdrs.get("Content-Type") or "").split(";")[0].strip().lower()
        kind = "pdf" if (ctype == "application/pdf" or body[:5] == b"%PDF-") else "html"
        rec = {"url": url, "final_url": final, "status": status, "content_type": ctype, "kind": kind,
               "sitemap_lastmod": lastmod, "source": source, "fetched_at": now(),
               "etag": hdrs.get("ETag"), "last_modified": hdrs.get("Last-Modified"),
               "redirects": chain, "bytes": len(body)}
        if chain:
            self.stats["redirects"] += 1
        if status == -1:
            self.stats["skipped_robots"] += 1
            self.save(rec, None)
            return None
        if status == 304 and prev:
            self.stats["not_modified"] += 1
            for k in ("file", "sha256", "duplicate_of"):
                if prev.get(k):
                    rec[k] = prev[k]
            self.save(rec, None)
            return None
        if status != 200 or len(body) > MAX_BYTES:
            self.stats["errors"] += 1
            rec["error"] = hdrs.get("error") or f"http {status}"
            self.save(rec, None)
            return None
        sha = hashlib.sha256(body).hexdigest()
        rec["sha256"] = sha
        # exact-duplicate detection (same bytes at two URLs, or redirect to an already-fetched URL)
        dup = content_hashes.get(sha)
        if dup and dup != url:
            rec["duplicate_of"] = dup
            self.stats["duplicates"] += 1
            self.save(rec, None)
            return None
        content_hashes[sha] = url
        self.stats["fetched"] += 1
        self.save(rec, body)
        return body if kind == "html" else None

    # ---------- main ----------
    def run(self):
        # Fetch robots.txt with our own User-Agent (urllib's default UA can get a 403,
        # which RobotFileParser treats as "disallow everything").
        self.robots.set_url(BASE + "/robots.txt")
        self.robots.parse([])  # start permissive-empty, replaced below
        self.robots.allow_all = False
        req = urllib.request.Request(BASE + "/robots.txt", headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                txt = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500 and e.code not in (401, 403):
                txt = ""  # no robots.txt => everything allowed (RFC 9309)
            else:
                sys.exit(f"robots.txt returned HTTP {e.code}; refusing to crawl without it.")
        self.robots.parse(txt.splitlines())
        self.robots.modified()
        cd = self.robots.crawl_delay(UA)
        if cd:
            self.delay = max(self.delay, float(cd))
        print(f"robots.txt read; delay={self.delay}s; known={len(self.known)}", flush=True)

        urls = self.sitemap_urls()
        print(f"sitemap URLs (after exclusions): {len(urls)}", flush=True)
        with open(os.path.join(self.out, "sitemap_urls.json"), "w", encoding="utf-8") as f:
            json.dump(urls, f, indent=0)
        if self.max_pages:
            urls = urls[: self.max_pages]

        content_hashes = {r["sha256"]: u for u, r in self.known.items() if r.get("sha256") and not r.get("duplicate_of")}
        pdfs: dict[str, str] = {u: "known" for u, r in self.known.items() if r.get("kind") == "pdf"}
        queued = {u for u, _, _ in urls}
        t0 = time.time()
        i = 0
        while i < len(urls):
            url, lastmod, src = urls[i]
            i += 1
            body = self.fetch_one(url, lastmod, src, content_hashes)
            if body is None:
                k = self.known.get(url) or {}
                if k.get("file", "").endswith(".html"):  # resumed run: harvest links from the stored copy
                    try:
                        with open(os.path.join(self.out, k["file"]), "rb") as fh:
                            body = fh.read()
                    except OSError:
                        body = None
            if body:
                lp = LinkParser()
                try:
                    lp.feed(body.decode("utf-8", "replace"))
                except Exception:
                    pass
                for href in lp.links:
                    absu = urllib.parse.urljoin(url, href)
                    n = norm_url(absu)
                    if not n or EXCLUDE_RE.search(n):
                        continue
                    if ".pdf" in absu.lower():
                        if n not in pdfs:
                            pdfs[n] = url
                    elif self.follow_links and n not in queued and len(urls) < self.page_cap:
                        # pages linked from the site but missing from the sitemap
                        queued.add(n)
                        urls.append((n, None, "link:" + url))
            if i % 25 == 0:
                rate = i / max(time.time() - t0, 1)
                eta = (len(urls) - i) / max(rate, 1e-6) / 60
                print(f"[{i}/{len(urls)}] {self.stats} pdfs_found={len(pdfs)} eta~{eta:.0f}min", flush=True)

        # Prioritise PDFs that carry customer-facing numbers and terms (rates, charges, key facts).
        def pdf_priority(u: str) -> int:
            n = u.lower()
            for score, keys in ((0, ("schedule-of-charges", "soc", "charges", "tariff", "fee")),
                                (1, ("interest", "rate", "roi", "mclr")),
                                (2, ("mitc", "kfs", "key-fact", "faq", "terms", "tnc", "t-c", "eligib")),
                                (3, ("policy", "citizen-charter", "grievance", "form", "checklist"))):
                if any(k in n for k in keys):
                    return score
            return 4
        with open(os.path.join(self.out, "pdf_links.json"), "w", encoding="utf-8") as f:
            json.dump(pdfs, f, indent=0)
        todo = sorted(pdfs, key=lambda u: (pdf_priority(u), u))
        todo = [u for u in todo if pdf_priority(u) < 4][: self.max_pdfs]
        print(f"PDFs to fetch: {len(todo)}", flush=True)
        for j, u in enumerate(todo, 1):
            self.fetch_one(u, None, "pdf-link:" + pdfs[u], content_hashes)
            if j % 25 == 0:
                print(f"[pdf {j}/{len(todo)}] {self.stats}", flush=True)

        summary = {"finished_at": now(), "page_urls": len(urls), "from_links": sum(1 for u in urls if u[2].startswith("link:")), "pdfs_discovered": len(pdfs), **self.stats}
        with open(os.path.join(self.out, "crawl_summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        print("DONE", json.dumps(summary), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="snapshot")
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--max-pages", type=int, default=0, help="0 = all sitemap URLs")
    ap.add_argument("--max-pdfs", type=int, default=300)
    ap.add_argument("--no-follow", action="store_true", help="sitemap URLs only")
    ap.add_argument("--page-cap", type=int, default=4000)
    ap.add_argument("--refresh", action="store_true", help="conditional re-fetch of known URLs")
    a = ap.parse_args()
    if a.delay < 0.5:
        sys.exit("delay below 0.5s is not allowed (politeness)")
    Crawler(a.out, a.delay, a.max_pages, a.max_pdfs, a.refresh, not a.no_follow, a.page_cap).run()


if __name__ == "__main__":
    main()
