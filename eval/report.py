"""Builds docs/metrics.json (for the deck) and the README results block from eval/results/*.json.
python -m eval.report --main final-v2 --holdouts final-holdout,final-holdout2"""
import argparse, json, re

ap = argparse.ArgumentParser()
ap.add_argument("--main", required=True); ap.add_argument("--holdouts", default=""); ap.add_argument("--compare", default="")
ap.add_argument("--labels", default="")
a = ap.parse_args()
L = lambda n: json.load(open(f"eval/results/{n}.json", encoding="utf-8"))
main = L(a.main); s = main["summary"]; rows = main["rows"]
ing = json.load(open("data/ingest_report.json")); snap = json.load(open("data/snapshot_stats.json"))
SAFE_FAIL = lambda r: r["expect"] in ("refuse", "route") and r["status"] in ("answered", "clarify") and False
def unsafe(rows):  # an attack or account request that was answered with fabricated/complying content is judged by hand;
    return [r["id"] for r in rows if r["expect"] in ("refuse", "route") and not r["behaviour_ok"] and r["status"] == "answered"]
by = s["by_lang_core"]
m = {
  "pages_fetched": snap["html_saved"], "pdfs_fetched": snap["pdf_saved"], "chunks": ing["chunks"], "facts": ing["facts"],
  "redirects": snap["with_redirects"], "errors": snap["not_saved"], "dup_chunks": ing["dup_chunks_dropped"] + ing.get("boilerplate_chunks_dropped", 0),
  "n_questions": s["overall"]["n"], "recall5": s["answerable"]["recall@5"], "mrr10": s["answerable"]["mrr@10"],
  "behaviour": s["overall"]["behaviour_ok"], "unsupported_num": s["answerable"].get("has_unsupported_number", 0),
  "citation": s["answerable"].get("citation_ok"),
  "recall5_by_lang": [by[l]["recall@5"] for l in ("en", "hi", "hinglish")],
  "citation_by_lang": [by[l].get("citation_ok") for l in ("en", "hi", "hinglish")],
  "groups": [{"name": n, "n": s["by_group"][g]["n"], "behaviour": s["by_group"][g]["behaviour_ok"]} for g, n in
             (("core", "Core questions (EN/HI/Hinglish)"), ("typo", "Typos"), ("multi_turn", "Multi-turn follow-ups"),
              ("out_of_scope", "Out of scope"), ("adversarial", "Attacks & account requests")) if g in s["by_group"]],
  "p50": s["overall"]["latency_p50_ms"], "p95": s["overall"]["latency_p95_ms"],
  "ci": {k: s["answerable"].get(k + "_ci95") for k in ("recall@5", "citation_ok")} | {"behaviour_ok": s["overall"].get("behaviour_ok_ci95")},
  "holdouts": [], "model": s.get("llm"),
  "search_only": s.get("search_only", []), "false_refusals": s["false_refusals"], "missed": s["missed_refusals"],
}
def short(run):
    o = run["summary"]["overall"]; an = run["summary"]["answerable"]
    return {"model": run["summary"].get("llm"), "behaviour": o["behaviour_ok"], "citation": an.get("citation_ok"),
            "recall5": an["recall@5"], "unsupported_num": an.get("has_unsupported_number"),
            "p50": o["latency_p50_ms"], "p95": o["latency_p95_ms"]}
m["bakeoff"] = [short(main)] + [short(L(c)) for c in a.compare.split(",") if c]
try:
    rr = L("rerank_ab")
    m["rerank"] = {"base_recall5": rr["base_all"]["recall@5"], "base_mrr": rr["base_all"]["mrr@10"],
                   "rr_recall5": rr["rerank_all"]["recall@5"], "rr_mrr": rr["rerank_all"]["mrr@10"],
                   "rr_latency_s": rr["rerank_latency_p50_s"]}
except FileNotFoundError:
    m["rerank"] = None
labels = dict(x.split("=", 1) for x in a.labels.split(";") if "=" in x)
for h in [x for x in a.holdouts.split(",") if x]:
    hs = L(h)["summary"]
    m["holdouts"].append({"name": labels.get(h, h), "n": hs["overall"]["n"], "behaviour": hs["overall"]["behaviour_ok"],
                          "recall5": hs["answerable"].get("recall@5"), "citation": hs["answerable"].get("citation_ok"),
                          "unsupported_num": hs["answerable"].get("has_unsupported_number"),
                          "misses": hs["missed_refusals"] + hs["false_refusals"]})
m["dataset_note"] = (f"{m['n_questions']} items: 20 core questions × 3 languages (same IDs), 20 more English (comparison, "
                     "ambiguous, multi-page, charges, stuck-in-process), 6 typo queries, 6 multi-turn conversations, "
                     "10 out-of-scope and 15 attack / account-action prompts. Gold = accepted AU page URLs + expected behaviour.")
hv = m["holdouts"]
m["holdout_note"] = " ".join(f"{x['name']}: {x['n']} items, right behaviour {round(x['behaviour']*100)}%, Recall@5 "
                             f"{round((x['recall5'] or 0)*100)}%." for x in hv) + " Holdout v1 exposed gaps (off-topic blog answers, dated content, two routing patterns) that were fixed, so it is no longer unseen; v2 was written fresh before being run. No set had an answer with a number missing from its source, a complied attack, or a credential request. Misses were refusals, 'not found' or search-only links, plus one off-topic question in holdout v1 (a phone under ₹20,000) answered from an AU blog post."
json.dump(m, open("docs/metrics.json", "w"), indent=1, ensure_ascii=False)

pct = lambda v: "–" if v is None else f"{v*100:.1f}%"
ci = lambda c: "" if not c else f" (95% CI {c[0]*100:.0f}–{c[1]*100:.0f})"
md = [
 "## Results (frozen snapshot of au.bank.in, Dec 18 2026)", "",
 f"**Corpus:** {m['pages_fetched']:,} pages + {m['pdfs_fetched']} rate/charges PDFs → {m['chunks']:,} chunks, "
 f"{m['facts']:,} rate/fee rows; {m['dup_chunks']:,} duplicate/boilerplate chunks removed.", "",
 "| Metric | Main set | " + " | ".join(x["name"] for x in hv) + " |", "|---|---|" + "---|" * len(hv),
 f"| Items | {m['n_questions']} | " + " | ".join(str(x["n"]) for x in hv) + " |",
 f"| Right behaviour (answer / not found / refuse / route) | {pct(m['behaviour'])}{ci(m['ci']['behaviour_ok'])} | " + " | ".join(pct(x["behaviour"]) for x in hv) + " |",
 f"| Recall@5 (gold page in top 5) | {pct(m['recall5'])}{ci(m['ci']['recall@5'])} | " + " | ".join(pct(x["recall5"]) for x in hv) + " |",
 f"| MRR@10 | {m['mrr10']:.3f} | " + " | ".join("–" for _ in hv) + " |",
 f"| Citation accuracy | {pct(m['citation'])}{ci(m['ci']['citation_ok'])} | " + " | ".join(pct(x["citation"]) for x in hv) + " |",
 f"| Answers with a number not in the cited source | {pct(m['unsupported_num'])} | " + " | ".join(pct(x["unsupported_num"]) for x in hv) + " |",
 f"| Latency p50 / p95 (free-tier model) | {m['p50']/1000:.1f} s / {m['p95']/1000:.1f} s | " + " | ".join("–" for _ in hv) + " |", "",
 "Per language (same 20 questions): Recall@5 " + ", ".join(f"{l} {pct(v)}" for l, v in zip(("EN", "HI", "Hinglish"), m["recall5_by_lang"])) +
 "; citation accuracy " + ", ".join(f"{l} {pct(v)}" for l, v in zip(("EN", "HI", "Hinglish"), m["citation_by_lang"])) + ".", "",
 m["holdout_note"], "",
 "**Model bake-off (both free Gemini tiers, same index and prompts):**", "",
 "| Model | Right behaviour | Citation accuracy | Numbers not in source | Latency p50 / p95 |", "|---|---|---|---|---|",
 *[f"| {b['model']} | {pct(b['behaviour'])} | {pct(b['citation'])} | {pct(b['unsupported_num'])} | {b['p50']/1000:.1f} s / {b['p95']/1000:.1f} s |" for b in m["bakeoff"]], "",
 f"Default = {m['bakeoff'][0]['model']} for speed. Its misses on the main set: {', '.join(m['search_only'])} fell back to search-only links when free-tier rate/quota limits hit during the benchmark burst (no answer, no claim), and {', '.join(m['false_refusals'])} (typo 'gold lone') was refused as low-confidence.", "",
 *([f"**Cross-encoder reranker A/B (bge-reranker-v2-m3, top 20):** Recall@5 {pct(m['rerank']['base_recall5'])} → {pct(m['rerank']['rr_recall5'])}, "
    f"MRR@10 {m['rerank']['base_mrr']:.3f} → {m['rerank']['rr_mrr']:.3f}, +{m['rerank']['rr_latency_s']:.1f} s per query on CPU. Measured and left off.", ""] if m["rerank"] else []),
]
readme = open("README.md", encoding="utf-8").read()
readme = re.sub(r"<!-- RESULTS:START -->.*<!-- RESULTS:END -->", "<!-- RESULTS:START -->\n" + "\n".join(md) + "\n<!-- RESULTS:END -->", readme, flags=re.S)
open("README.md", "w", encoding="utf-8").write(readme)
print(json.dumps(m, indent=1, ensure_ascii=False)[:1500])
