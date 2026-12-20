"""Hybrid index: BM25 (own, inverted) + bge-m3 dense vectors, fused with Reciprocal Rank Fusion.

Build:  python -m askau.retrieval.index build --data data
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import time
from collections import Counter, defaultdict

import numpy as np

from .text import glossary_expand, tokenize

EMBED_MODEL = os.environ.get("ASKAU_EMBED_MODEL", "BAAI/bge-m3")
# Slight prior so product/rates/charges/FAQ pages outrank blog chatter at equal relevance.
CATEGORY_PRIOR = {"rates": 1.15, "charges": 1.15, "product": 1.1, "faq": 1.1, "pdf": 1.05,
                  "policy": 1.0, "blog": 0.9, "archive": 0.6}
RRF_K = 60


def embed_text(c: dict) -> str:
    head = c["title"] + (f" > {c['section']}" if c.get("section") else "")
    return f"{head}\n{c['text']}"


class Embedder:
    _model = None

    def __init__(self, model_name: str = EMBED_MODEL):
        self.model_name = model_name

    def model(self):
        if Embedder._model is None:
            from sentence_transformers import SentenceTransformer
            import torch
            torch.set_num_threads(max(1, (os.cpu_count() or 2)))
            Embedder._model = SentenceTransformer(self.model_name, device="cpu")
            Embedder._model.max_seq_length = 512
        return Embedder._model

    def encode(self, texts: list[str], batch_size: int = 16, show=False) -> np.ndarray:
        return self.model().encode(texts, batch_size=batch_size, normalize_embeddings=True,
                                   show_progress_bar=show, convert_to_numpy=True).astype(np.float32)


class BM25:
    def __init__(self, k1: float = 1.2, b: float = 0.75):
        self.k1, self.b = k1, b

    def fit(self, docs: list[list[str]]):
        self.N = len(docs)
        self.dl = np.array([len(d) for d in docs], dtype=np.float32)
        self.avgdl = float(self.dl.mean()) if self.N else 1.0
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, d in enumerate(docs):
            for t, tf in Counter(d).items():
                self.postings[t].append((i, tf))
        self.idf = {t: math.log(1 + (self.N - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.postings.items()}
        self.vocab_df = {t: len(p) for t, p in self.postings.items()}
        return self

    def scores(self, q: list[str]) -> np.ndarray:
        s = np.zeros(self.N, dtype=np.float32)
        for t in set(q):
            if t not in self.postings:
                continue
            idf = self.idf[t]
            for i, tf in self.postings[t]:
                s[i] += idf * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * self.dl[i] / self.avgdl))
        return s


class HybridIndex:
    def __init__(self, data_dir: str, light: bool | None = None):
        """light=True (ASKAU_LIGHT=1): lexical-only retrieval, no embedding model or vectors in memory.
        For weak machines; retrieval quality is lower than hybrid mode (documented in README)."""
        if light is None:
            light = os.environ.get("ASKAU_LIGHT", "0").lower() in ("1", "true", "yes")
        self.light = light
        self.data_dir = data_dir
        idx = os.path.join(data_dir, "index")
        self.chunks = [json.loads(l) for l in open(os.path.join(data_dir, "chunks.jsonl"), encoding="utf-8")]
        # BM25 is rebuilt at load (a few seconds) rather than unpickled: no pickle files to trust.
        self.bm25 = BM25().fit([tokenize(embed_text(c)) for c in self.chunks])
        self.emb = None
        if not light:
            if not os.path.exists(os.path.join(idx, "embeddings.npy")):
                raise RuntimeError(f"{data_dir} has no embeddings (built in light mode); start with ASKAU_LIGHT=1 "
                                   "or run a sync in full mode")
            e = np.load(os.path.join(idx, "embeddings.npy"), mmap_mode="r")  # memory-mapped: shared page cache
            self.emb = e if e.dtype == np.float32 else e.astype(np.float32)
            assert len(self.emb) == len(self.chunks), "index and chunks out of sync; rebuild"
        self.prior = np.array([CATEGORY_PRIOR.get(c["category"], 1.0) for c in self.chunks], dtype=np.float32)
        self.embedder = Embedder()
        self._vocab = None
        self.meta = json.load(open(os.path.join(idx, "meta.json")))

    # --- typo correction for lexical search (dense search is already typo-tolerant) ---
    def correct(self, toks: list[str]) -> list[str]:
        from rapidfuzz import process, fuzz
        if self._vocab is None:
            self._vocab = [t for t, df in self.bm25.vocab_df.items() if df >= 3 and t.isascii() and len(t) > 3]
        out = []
        for t in toks:
            if t in self.bm25.postings or not t.isascii() or len(t) < 4 or t.isdigit():
                out.append(t)
                continue
            m = process.extractOne(t, self._vocab, scorer=fuzz.ratio, score_cutoff=80)
            out.append(m[0] if m else t)
        return out

    def search(self, queries: list[str], k: int = 8, pool: int = 50, dense_vecs: np.ndarray | None = None,
               filters: dict | None = None) -> list[dict]:
        """queries: original first, then expansions. Returns chunks with fused scores and per-signal ranks."""
        fused = defaultdict(float)
        signals = defaultdict(dict)
        if dense_vecs is None and not self.light:
            dense_vecs = self.embedder.encode(queries, batch_size=len(queries))
        mask = None
        if filters:
            mask = np.array([all(c.get(fk) in fv for fk, fv in filters.items()) for c in self.chunks])
        for qi, q in enumerate(queries):
            weight = 1.0 if qi == 0 else 0.8
            # lexical
            toks = self.correct(tokenize(glossary_expand(q)))
            bm = self.bm25.scores(toks) * self.prior
            # dense
            dn = None if self.light else (self.emb @ dense_vecs[qi]) * self.prior
            if mask is not None:
                bm = np.where(mask, bm, -1e9)
                dn = None if dn is None else np.where(mask, dn, -1e9)
            for name, arr in (("bm25", bm), ("dense", dn)):
                if arr is None:
                    continue
                top = np.argpartition(-arr, min(pool, len(arr) - 1))[:pool]
                top = top[np.argsort(-arr[top])]
                for rank, i in enumerate(top):
                    if name == "bm25" and arr[i] <= 0:
                        break
                    fused[int(i)] += weight / (RRF_K + rank + 1)
                    key = f"{name}_rank"
                    if key not in signals[int(i)] or rank < signals[int(i)][key]:
                        signals[int(i)][key] = rank
                        signals[int(i)][f"{name}_score"] = float(arr[i])
        ranked = sorted(fused.items(), key=lambda x: -x[1])
        out, per_url = [], Counter()
        for i, s in ranked:
            c = self.chunks[i]
            if per_url[c["url"]] >= 3:  # diversity: at most 3 chunks per page
                continue
            per_url[c["url"]] += 1
            if self.light:
                # lexical confidence proxy: share of the query's content words present in the chunk
                qt = set(tokenize(glossary_expand(queries[0])))
                ct = set(tokenize(embed_text(c)))
                cos = len(qt & ct) / (len(qt) or 1)
            else:
                cos = float(max(self.emb[i] @ dense_vecs[j] for j in range(len(queries))))
            out.append({**c, "score": s, "dense_cos": cos, **signals[i]})
            if len(out) >= k:
                break
        return out


def build_index(data_dir: str, batch_size: int = 16):
    idx = os.path.join(data_dir, "index")
    os.makedirs(idx, exist_ok=True)
    chunks = [json.loads(l) for l in open(os.path.join(data_dir, "chunks.jsonl"), encoding="utf-8")]
    t0 = time.time()
    bm = BM25().fit([tokenize(embed_text(c)) for c in chunks])
    print(f"bm25 check: {len(chunks)} chunks tokenised in {time.time()-t0:.1f}s", flush=True)

    # embedding cache keyed by hash(model + text): re-runs only embed new/changed chunks
    cache_path = os.path.join(data_dir, "embed_cache.npz")
    cache = {}
    if os.path.exists(cache_path):
        z = np.load(cache_path)
        cache = dict(zip(z["keys"].tolist(), z["vecs"]))
    keys = [hashlib.sha1((EMBED_MODEL + "\n" + embed_text(c)).encode()).hexdigest() for c in chunks]
    todo = [i for i, k in enumerate(keys) if k not in cache]
    print(f"embedding {len(todo)} new chunks (cached {len(chunks)-len(todo)})", flush=True)
    emb = Embedder()
    step = 512
    for s in range(0, len(todo), step):
        part = todo[s:s + step]
        vecs = emb.encode([embed_text(chunks[i]) for i in part], batch_size=batch_size)
        for i, v in zip(part, vecs):
            cache[keys[i]] = v.astype(np.float16)
        np.savez(cache_path, keys=np.array(list(cache.keys())), vecs=np.stack(list(cache.values())))
        el = time.time() - t0
        print(f"  {s+len(part)}/{len(todo)} embedded, {el/60:.1f} min elapsed", flush=True)
    mat = np.stack([cache[k] for k in keys]).astype(np.float16)
    np.save(os.path.join(idx, "embeddings.npy"), mat)
    json.dump({"embed_model": EMBED_MODEL, "chunks": len(chunks), "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "bm25": {"k1": bm.k1, "b": bm.b}, "rrf_k": RRF_K, "category_prior": CATEGORY_PRIOR},
              open(os.path.join(idx, "meta.json"), "w"), indent=2)
    print(f"index done in {(time.time()-t0)/60:.1f} min", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build"])
    ap.add_argument("--data", default="data")
    ap.add_argument("--batch", type=int, default=16)
    a = ap.parse_args()
    build_index(a.data, a.batch)
