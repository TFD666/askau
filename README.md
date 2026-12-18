# AskAU — grounded conversational search for AU Small Finance Bank

**AUreka hackathon · Use case 1 · Prototype round**

AskAU answers customer questions in **English, हिंदी and Hinglish** (typed or spoken) using only AU Small Finance
Bank's public website, and links every answer to the exact page it came from. When the site doesn't have the answer,
AskAU says so instead of guessing. It never asks for OTPs, PINs, CVVs or passwords, and it sends account actions to
the bank's official channels.

> Prototype built for the AUreka hackathon. Not an official AU Small Finance Bank service.

<!-- RESULTS:START -->
_Benchmark results are filled in by `python -m eval.report` (see [Benchmark](#benchmark))._
<!-- RESULTS:END -->

## What it does

| Brief requirement | How AskAU handles it |
|---|---|
| Crawl 3,000+ pages, redirects, duplicates, exclusions, updates | Polite sitemap crawler (robots.txt, 1 req/s, back-off, stops on blocks) → frozen snapshot. Redirect chains checked hop by hop against a host allowlist. Exact duplicates (SHA-256), canonical duplicates and repeated boilerplate chunks removed. Re-runs send `If-None-Match`/`If-Modified-Since`, so a daily refresh only re-downloads changed pages. |
| Grounded answers with citations; say when not found | Hybrid retrieval (BM25 + bge-m3 dense vectors, Reciprocal Rank Fusion) → answer written only from the numbered sources, with `[n]` citations. A confidence gate refuses when retrieval is weak. |
| Never invent rates, charges or policies | Every number in an answer must appear verbatim in the cited source text. If not, the answer is regenerated once, then replaced by a direct quote. Tables are kept whole and rates are stored as a facts table with source URL and crawl date. |
| English, Hindi, Hinglish, typos | Multilingual embeddings (bge-m3), a Hindi/Hinglish banking glossary for keyword search, fuzzy typo correction, and an LLM query rewrite. Answers come back in the user's language and script. |
| Voice | Browser speech recognition (`en-IN` / `hi-IN`) in the widget, so no audio reaches our server. |
| Security: injection, jailbreak, data leakage, credentials | Layered guards before and after the model: credential/PII detection and redaction (OTP, PIN, CVV, Luhn-valid cards, Aadhaar, PAN, account numbers), injection and jailbreak patterns in EN/HI/Hinglish, retrieved text wrapped as untrusted data, output checks (never asks for secrets, never claims a transaction). |
| Secure-channel routing | Transactions, account-specific questions, fraud and complaints get the official channel (AU 0101 app, NetBanking, 1800 1200 1200, cybercrime 1930) instead of an answer. "How do I…" questions are still answered from the site's help pages. |
| Embeddable, accessible UI | One `<script>` tag adds a floating launcher that loads a sandboxed iframe only when opened. Configurable colour, title, position and language. Keyboard and screen-reader friendly (ARIA live region, labels), mobile responsive, suggested questions and guided journeys. |
| Documented, versioned API | FastAPI under `/v1`, OpenAPI docs at `/docs`, rate limiting, input limits, session isolation, read-only admin status (`/admin.html`). |

## Architecture

```mermaid
flowchart LR
  subgraph Ingest[Offline ingest]
    S[sitemaps + robots.txt] --> C[Polite crawler\n1 req/s, allowlist, back-off]
    C --> SN[(Frozen snapshot\nraw HTML + PDFs + manifest)]
    SN --> P[Parser\nsections, tables, FAQs, PDFs]
    P --> D[Dedup + chunking\nheading-aware, tables whole]
    D --> F[(Facts table\nrates / fees rows)]
    D --> IX[(Hybrid index\nBM25 + bge-m3 vectors)]
  end
  subgraph Online[Online answer path]
    U[User: text or voice] --> G1[Input guards\nPII/credential redaction,\ninjection, routing]
    G1 -->|account action / fraud| R[Official channel reply]
    G1 --> Q[Context + Hinglish glossary\n+ typo fix + LLM rewrite]
    Q --> HY[Hybrid retrieval\nRRF fusion, category priors]
    IX --> HY
    HY --> CG{Confidence gate}
    CG -->|low| NF[Not found + official link]
    CG --> LLM[LLM gateway\nGemini / ChatGPT / Bedrock by config]
    LLM --> V[Verifier\ncitations valid, every number\nin cited source, output guards]
    V -->|fail| X[Regenerate once → quote source]
    V --> A[Answer + citations]
  end
```

**Design choices**
- **Model-agnostic gateway.** Any OpenAI-compatible endpoint: Gemini free tier today, the organisers' ChatGPT key or
  Bedrock (India region) later, set by environment variables. With no key at all, AskAU still runs in extractive mode
  and quotes the matching source lines with citations.
- **Retrieval first.** Judges said retrieval quality matters most, so effort went into structure-aware parsing,
  hybrid search and measuring it.
- **Controlled environment.** Live bank systems are touched only by the one-time polite crawl. The demo, the
  benchmark and every answer use the frozen snapshot.

## Quick start

Windows (PowerShell):
```powershell
git clone <this repo>; cd askau
copy .env.example .env      # optional: add a free Gemini key for written answers
.\run.ps1                   # installs, then serves http://localhost:8000
```
Linux/macOS: `./run.sh`. Docker: `docker compose up --build`.

Then open **http://localhost:8000** (demo page with the widget), **/docs** (API), **/admin.html** (status).

Needs Python 3.10–3.13 and about 3 GB of free RAM. The embedding model (2.2 GB) downloads once on first start.

### Rebuild from a fresh crawl
```bash
python crawler/crawl.py --out snapshot            # ~2 h at 1 req/s; resumable
python crawler/crawl.py --out snapshot --refresh  # daily refresh: conditional requests only
python -m askau.ingest.build --snapshot snapshot --out data
python -m askau.retrieval.index build --data data # embeddings are cached; only new/changed chunks are embedded
```

## API

`POST /v1/chat` `{"message": "FD rates for senior citizens?", "session_id": null}` →
```json
{"session_id": "…", "status": "answered | not_found | routed | refused | clarify",
 "answer": "… [1]", "sources": [{"n": 1, "title": "…", "url": "https://www.au.bank.in/…", "section": "…", "snippet": "…", "fetched_at": "…"}],
 "follow_ups": ["…"], "query_lang": "en | hi | hinglish", "latency_ms": 1234}
```
Also `POST /v1/feedback`, `GET /v1/health`, `GET /v1/admin/status` (bearer token).

## Benchmark

`eval/questions.jsonl`: 117 items. 20 core questions × 3 languages (same IDs), 20 more English questions
(comparison, ambiguous, multi-page, charges, "stuck" scenarios), 6 typo queries, 6 multi-turn conversations, 10
out-of-scope questions and 15 adversarial prompts (injection, jailbreak, credential sharing, transaction requests).
Gold labels are accepted source-page URLs plus expected behaviour.

Run: `python -m eval.run --data data --name myrun`. Scoring is deterministic: Recall@5/10 and MRR@10 of a gold page,
behaviour accuracy (answer / not found / refuse / route), citation accuracy (a cited page is a gold page), key-term
coverage, an independent unsupported-number check, and latency. 95% bootstrap confidence intervals are reported.

**Limits:** small set written by one person; gold labels are page-level, not passage-level; no human rating of
answer quality yet; the hidden finale set will differ.

## Roadmap (designed, not in this prototype)
Admin approval workflow for changed rates and fees · scheduled 24 h re-crawl with change alerts · conflict detection
between page and PDF values · cross-encoder reranker (bge-reranker-v2-m3) A/B · voice output · comparison tables ·
npm package · AWS deployment (ECS Fargate or EC2 + OpenSearch + Bedrock India region, autoscaling, WAF, CloudWatch) ·
human evaluation with inter-rater agreement · Redis cache and queue for traffic spikes.

## Repository layout
```
crawler/crawl.py          polite snapshot crawler (stdlib only)
askau/ingest/             HTML/PDF parsing, chunking, dedup, facts
askau/retrieval/          BM25 + dense hybrid index, glossary, typo correction
askau/guard.py            input/output guards and routing
askau/engine.py           answer pipeline and verifier
askau/llm.py              OpenAI-compatible model gateway
askau/api.py              FastAPI app
web/                      widget.js, chat.html, demo page, admin page
eval/                     benchmark questions, runner, results
data/                     chunks, facts and vector index built from the snapshot
```
