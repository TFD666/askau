"""A/B: hybrid retrieval alone vs + cross-encoder rerank (bge-reranker-v2-m3). Retrieval metrics only.
python -m eval.rerank_ab --data data"""
import argparse, json, time
from askau.retrieval.index import HybridIndex, embed_text
from askau.retrieval.text import glossary_expand

def gold(u, g): return any(x.lower() in u.lower() for x in g)

ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data"); ap.add_argument("--pool", type=int, default=20)
a = ap.parse_args()
ix = HybridIndex(a.data)
from sentence_transformers import CrossEncoder
ce = CrossEncoder("BAAI/bge-reranker-v2-m3", device="cpu", max_length=384)
qs = [json.loads(l) for l in open("eval/questions.jsonl", encoding="utf-8")]
qs = [q for q in qs if q["expect"] == "answer" and len(q["turns"]) == 1]
res = {"base": [], "rerank": []}; lat = []
for q in qs:
    text = q["turns"][0]
    hits = ix.search([text], k=a.pool)
    t = time.perf_counter()
    scores = ce.predict([(text, embed_text(h)[:1500]) for h in hits], batch_size=8)
    lat.append(time.perf_counter() - t)
    rer = [h for _, h in sorted(zip(scores, hits), key=lambda x: -x[0])]
    for name, lst in (("base", hits), ("rerank", rer)):
        ranks = [k for k, h in enumerate(lst[:10], 1) if gold(h["url"], q["gold_urls"])]
        res[name].append((q["lang"], ranks[0] if ranks else None))
out = {}
for name, rows in res.items():
    for lang in ("all", "en", "hi", "hinglish"):
        rr = [r for l, r in rows if lang == "all" or l == lang]
        out[f"{name}_{lang}"] = {"n": len(rr), "recall@5": round(sum(1 for r in rr if r and r <= 5) / len(rr), 3),
                                 "mrr@10": round(sum(1 / r for r in rr if r) / len(rr), 3)}
lat.sort(); out["rerank_latency_p50_s"] = round(lat[len(lat)//2], 2); out["rerank_latency_p95_s"] = round(lat[int(.95*len(lat))], 2)
json.dump(out, open("eval/results/rerank_ab.json", "w"), indent=1); print(json.dumps(out, indent=1))
