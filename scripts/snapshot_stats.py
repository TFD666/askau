"""Totals over the whole snapshot manifest (latest record per URL) -> data/snapshot_stats.json"""
import json, collections, sys
snap = sys.argv[1] if len(sys.argv) > 1 else "snapshot"
recs = {}
for l in open(f"{snap}/manifest.jsonl", encoding="utf-8"):
    r = json.loads(l); recs[r["url"]] = r
st = collections.Counter()
for r in recs.values():
    ok = r["status"] in (200, 304) and r.get("file")
    st["urls_requested"] += 1
    st["html_saved" if ok and r["kind"] == "html" else "pdf_saved" if ok else "not_saved"] += 1
    st["with_redirects"] += bool(r.get("redirects"))
    st["exact_duplicates"] += bool(r.get("duplicate_of"))
    st[f"status_{r['status']}"] += 1
    if r.get("source", "").startswith("link:"): st["discovered_via_links"] += 1
first = min(r["fetched_at"] for r in recs.values()); last = max(r["fetched_at"] for r in recs.values())
out = {**st, "first_fetch": first, "last_fetch": last}
json.dump(out, open("data/snapshot_stats.json", "w"), indent=1); print(json.dumps(out, indent=1))
