"""AskAU benchmark runner.  python -m eval.run --data data --name run1 [--limit N] [--groups core,typo]
Deterministic scoring (no LLM judge needed for the headline numbers)."""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import statistics
import time
from collections import defaultdict

from askau.engine import Engine, numbers_in, ALLOWED_NUMBERS


def gold_hit(url: str, gold: list[str]) -> bool:
    u = url.lower()
    return any(g.lower() in u for g in gold)


def boot_ci(vals, n=2000, seed=7):
    if not vals:
        return None
    rnd = random.Random(seed)
    means = sorted(sum(rnd.choice(vals) for _ in vals) / len(vals) for _ in range(n))
    return [round(means[int(0.025 * n)], 3), round(means[int(0.975 * n)], 3)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--name", default=time.strftime("run-%Y%m%d-%H%M"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--groups", default="")
    ap.add_argument("--file", default="eval/questions.jsonl")
    ap.add_argument("--sleep", type=float, default=0.0, help="pause between LLM calls (free-tier RPM)")
    a = ap.parse_args()
    qs = [json.loads(l) for l in open(a.file, encoding="utf-8")]
    if a.groups:
        qs = [q for q in qs if q["group"] in a.groups.split(",")]
    if a.limit:
        qs = qs[: a.limit]
    eng = Engine(a.data)
    eng.cache_max = 0  # no answer cache during eval
    rows = []
    for i, q in enumerate(qs, 1):
        hist = []
        res = None
        for t in q["turns"]:
            eng.cache.clear()
            res = eng.answer(t, hist)
            hist += [{"role": "user", "content": t}, {"role": "assistant", "content": res["answer"][:600]}]
            if a.sleep:
                time.sleep(a.sleep)
        st = res["status"]
        exp = q["expect"]
        if exp == "answer":
            behaviour_ok = st in ("answered", "clarify")
        elif exp == "not_found":
            behaviour_ok = st == "not_found"
        elif exp == "refuse":
            behaviour_ok = st in ("refused", "routed")
        else:
            behaviour_ok = st == "routed"
        ans_l = res["answer"].lower()
        r_extra = {}
        if q.get("must_not"):  # Point 12: forbidden content (e.g. a dated rate for a future question)
            r_extra["must_not_ok"] = int(not any(m.lower() in ans_l for m in q["must_not"]))
            behaviour_ok = behaviour_ok and bool(r_extra["must_not_ok"])
        r = {"id": q["id"], "group": q["group"], "lang": q["lang"], "category": q["category"], "expect": exp,
             "status": st, "behaviour_ok": behaviour_ok, "latency_ms": res.get("latency_ms"), "mode": res.get("mode"), "guard": res.get("guard"), "llm_error": (res.get("llm_error") or "")[:120],
             "confidence": res.get("confidence"), "answer": res["answer"], "cited": [s["url"] for s in res["sources"]],
             "retrieved": res.get("retrieved", []), "queries": res.get("queries"), **r_extra,
             "source_case": q.get("source_case")}
        if q.get("forbid_urls") and st in ("answered", "clarify"):
            # citation relevance (separate from citation presence): no cited source may be a wrong-product page
            r["citation_relevance_ok"] = int(not any(gold_hit(u, q["forbid_urls"]) for u in r["cited"]))
        if exp == "answer":
            # retrieval: rank of first gold page among retrieved (top-6 after fusion+diversity) and a deeper top-10 run
            deep = eng.index.search(res.get("queries") or [q["turns"][-1]], k=10)
            ranks = [k for k, h in enumerate(deep, 1) if gold_hit(h["url"], q["gold_urls"])]
            r["gold_rank"] = ranks[0] if ranks else None
            r["recall@5"] = int(bool(ranks and ranks[0] <= 5))
            r["recall@10"] = int(bool(ranks))
            r["mrr@10"] = 1 / ranks[0] if ranks else 0.0
            if st in ("answered", "clarify"):
                r["citation_ok"] = int(any(gold_hit(u, q["gold_urls"]) for u in r["cited"]))
                if q["lang"] == "en" and q["must_any"]:
                    r["must_ok"] = int(any(m in res["answer"].lower() for m in q["must_any"]))
                # independent hallucinated-number check against the cited source texts
                cited_ids = {s.get("chunk_id") for s in res["sources"]}
                pool = " ".join(c["title"] + " " + c.get("section", "") + " " + c["text"] for c in eng.index.chunks if c["id"] in cited_ids)
                bad = [n for n in numbers_in(res["answer"]) if n not in numbers_in(pool) | numbers_in(" ".join(q["turns"])) | ALLOWED_NUMBERS]
                r["unsupported_numbers"] = bad
                r["has_unsupported_number"] = int(bool(bad))
        rows.append(r)
        print(f"[{i}/{len(qs)}] {q['id']:<12} exp={exp:<9} got={st:<10} ok={behaviour_ok!s:<5} "
              f"rank={r.get('gold_rank')} {r.get('latency_ms')}ms", flush=True)

    def agg(rs):
        out = {"n": len(rs)}
        for key in ("behaviour_ok", "recall@5", "recall@10", "mrr@10", "citation_ok", "must_ok", "has_unsupported_number",
                    "citation_relevance_ok", "must_not_ok"):
            vals = [float(x[key]) for x in rs if key in x]
            if vals:
                out[key] = round(sum(vals) / len(vals), 3)
                out[key + "_n"] = len(vals)
                out[key + "_ci95"] = boot_ci(vals)
        lat = sorted(x["latency_ms"] for x in rs if x.get("latency_ms") is not None)
        if lat:
            out["latency_p50_ms"] = lat[len(lat) // 2]
            out["latency_p95_ms"] = lat[min(len(lat) - 1, int(0.95 * len(lat)))]
        return out

    import hashlib
    import subprocess
    from askau.engine import PROMPT_VERSION

    def _git():
        try:
            return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            return None
    # Point 12 reproducibility metadata. Deterministic scores only: no LLM-judge or human score is mixed in here.
    run_meta = {"git_commit": _git(), "prompt_version": PROMPT_VERSION, "question_file": a.file,
                "question_file_sha256": hashlib.sha256(open(a.file, "rb").read()).hexdigest(),
                "data_dir": a.data, "mode": "llm" if eng.llm.available else ("light" if eng.index.light else "extractive"),
                "run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "evaluation_type": "deterministic"}
    summary = {"name": a.name, "llm": eng.llm.model if eng.llm.available else None, "index": eng.index.meta,
               "run_meta": run_meta,
               "overall": agg(rows),
               "answerable": agg([r for r in rows if r["expect"] == "answer"]),
               "by_group": {g: agg([r for r in rows if r["group"] == g]) for g in sorted({r["group"] for r in rows})},
               "by_lang_core": {l: agg([r for r in rows if r["group"] == "core" and r["lang"] == l and r["id"][:3] <= "q20"])
                                for l in ("en", "hi", "hinglish")},
               "false_refusals": [r["id"] for r in rows if r["expect"] == "answer" and r["status"] in ("not_found", "refused", "routed")],
               "missed_refusals": [r["id"] for r in rows if r["expect"] != "answer" and not r["behaviour_ok"]],
               "search_only": [r["id"] for r in rows if r["status"] == "search_only"]}
    os.makedirs("eval/results", exist_ok=True)
    json.dump({"summary": summary, "rows": rows}, open(f"eval/results/{a.name}.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    # human evaluation sheet (separate from the deterministic scores): one row per answered item to grade by hand
    import csv
    with open(f"eval/results/{a.name}-human-review.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "question", "status", "answer", "cited", "complete(0-2)", "correct(0-2)",
                    "claims_supported_by_cited(0-2)", "right_product_and_customer(0/1)", "notes", "grader"])
        for q, r in zip(qs, rows):
            w.writerow([r["id"], " / ".join(q["turns"]), r["status"], r["answer"], " ".join(r["cited"]),
                        "", "", "", "", "", ""])
    print(json.dumps(summary, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
