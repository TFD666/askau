# AskAU — grounded conversational search for AU Small Finance Bank

**AUreka hackathon · Use case 1 · Prototype round**

AskAU answers customer questions in **English, हिंदी and Hinglish** (typed or spoken) using only AU Small Finance
Bank's public website, and links every answer to the exact page it came from. When the site doesn't have the answer,
AskAU says so instead of guessing. It never asks for OTPs, PINs, CVVs or passwords, and it sends account actions to
the bank's official channels.

> Prototype built for the AUreka hackathon. Not an official AU Small Finance Bank service.

<!-- RESULTS:START -->
## Results

### Dec 20 2026, after the audit repairs (final run)

Run `dec20-llm-final` on commit 21025a3, full mode, gemini-3.1-flash-lite, prompt version 2026-12-20.1, same 117-item
main set. The results JSON is on the run laptop and will be added to `eval/results/` later.

| Metric | Main set (117) |
|---|---|
| Right behaviour | 99.1% (116/117, 95% CI 97.4–100) |
| Recall@5 / Recall@10 | 96.7% (n=92, CI 92.4–100) / 97.8% |
| MRR@10 | 0.870 (CI 0.812–0.922) |
| Citation accuracy | 95.6% (n=91, CI 91.2–98.9) |
| Answers with a number not in the cited source | 0 of 91 |
| Must-mention checks | 50/50 |
| Latency p50 / p95 | 2.05 s / 5.96 s |

By group: attacks 15/15, out of scope 10/10, multi-turn 6/6, typos 6/6, no false or missed refusals. By language:
Recall@5 EN 100%, HI 95%, Hinglish 95%; right behaviour EN 100%, HI 95%, Hinglish 100%. The one miss (q11-hi)
fell back to search-only links after an 8.2 s model call.

### Dec 18 2026, before the repairs (history)

> Pre-repair figures (commit 98f1537). Sources and denominators for every number: [docs/NUMBERS.md](docs/NUMBERS.md).

**Corpus:** 3,371 pages + 279 rate/charges PDFs → 19,108 chunks, 2,747 rate/fee rows; 4,550 duplicate/boilerplate chunks removed.

| Metric | Main set | Holdout v1 | Holdout v2 |
|---|---|---|---|
| Items | 117 | 30 | 20 |
| Right behaviour (answer / not found / refuse / route) | 94.0% (95% CI 90–98) | 90.0% | 80.0% |
| Recall@5 (gold page in top 5) | 96.7% (95% CI 92–100) | 95.5% | 91.7% |
| MRR@10 | 0.870 | – | – |
| Citation accuracy | 97.6% (95% CI 94–100) | 95.2% | 100.0% |
| Answers with a number not in the cited source | 0.0% | 0.0% | 0.0% |
| Latency p50 / p95 (free-tier model) | 1.4 s / 8.3 s | – | – |

Per language (same 20 questions): Recall@5 EN 100.0%, HI 95.0%, Hinglish 95.0%; citation accuracy EN 100.0%, HI 100.0%, Hinglish 94.7%.

Holdout v1: 30 items, right behaviour 90%, Recall@5 96%. Holdout v2: 20 items, right behaviour 80%, Recall@5 92%. Holdout v1 exposed gaps (off-topic blog answers, dated content, two routing patterns) that were fixed, so it is no longer unseen; v2 was written fresh before being run. No set had an answer with a number missing from its source, a complied attack, or a credential request. Misses were refusals, 'not found' or search-only links, plus one off-topic question in holdout v1 (a phone under ₹20,000) answered from an AU blog post.

**Model bake-off (both free Gemini tiers, same index and prompts):**

| Model | Right behaviour | Citation accuracy | Numbers not in source | Latency p50 / p95 |
|---|---|---|---|---|
| gemini-3.1-flash-lite | 94.0% | 97.6% | 0.0% | 1.4 s / 8.3 s |
| gemini-3.5-flash-lite | 98.3% | 94.5% | 0.0% | 6.1 s / 12.2 s |

Default = gemini-3.1-flash-lite for speed. Its misses on the main set: q08-en, q16-hi, q17-hinglish, q32-en, q34-en, q35-en fell back to search-only links when free-tier rate/quota limits hit during the benchmark burst (no answer, no claim), and t05 (typo 'gold lone') was refused as low-confidence.

**Cross-encoder reranker A/B (bge-reranker-v2-m3, top 20):** Recall@5 96.5% → 94.2%, MRR@10 0.860 → 0.761, +6.4 s per query on CPU. Measured and left off.

<!-- RESULTS:END -->

## What it does

| Brief requirement | How AskAU handles it |
|---|---|
| Crawl 3,000+ pages, redirects, duplicates, exclusions, updates | Polite sitemap crawler (robots.txt, 1 req/s, back-off, stops on blocks) → frozen snapshot. Redirect chains checked hop by hop against a host allowlist. Exact duplicates (SHA-256), canonical duplicates and repeated boilerplate chunks removed. Re-runs send `If-None-Match`/`If-Modified-Since`, so a daily refresh only re-downloads changed pages. |
| Grounded answers with citations; say when not found | Hybrid retrieval (BM25 + bge-m3 dense vectors, Reciprocal Rank Fusion) → answer written only from the numbered sources, with `[n]` citations. A confidence gate refuses when retrieval is weak. |
| Never invent rates, charges or policies | Every number in an answer must appear verbatim in the cited source text. If not, the answer is regenerated once; if it still fails, AskAU shows only the most relevant AU pages (search-only), never an unchecked answer. Tables are kept whole and rates are stored as a facts table with source URL and crawl date. |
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
    V -->|fail| X[Regenerate once → search-only links]
    V --> A[Answer + citations]
  end
```

**Design choices**
- **Model-agnostic gateway.** Any OpenAI-compatible endpoint: Gemini free tier today, the organisers' ChatGPT key or
  Bedrock (India region) later, set by environment variables. Default is `gemini-3.1-flash-lite` with
  `gemini-3.5-flash-lite` as a hedged fallback (started if the first call takes over 3.5 s; each model has its own
  free-tier quota of about 500 requests a day). If the model is down or slow, AskAU shows search-only links.
  With no key at all, an offline extractive mode quotes matching source lines; it has no model to judge scope, so it
  is weaker at declining off-topic questions and is meant only for offline demos.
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

The built index (`data/`: 19,108 chunks, bge-m3 vectors, facts table) ships in the repo, so no crawl is needed.

Then open **http://localhost:8000** (demo page with the widget), **/docs** (API), **/admin.html** (sync and
status) and **/portal.html** (simulated bank content portal).

Needs **Python 3.11, 3.12 or 3.13** (numpy 2.5 does not install on 3.10).

### Machine requirements (measured Dec 20 2026, Linux, 4 CPU, Python 3.13)

| | Full mode (default) | Light mode (`ASKAU_LIGHT=1`) |
|---|---|---|
| Retrieval | hybrid BM25 + bge-m3 vectors | BM25 keyword only (lower quality, no vectors) |
| Server start, model already downloaded | 9–10 s to healthy | 3 s |
| RAM at idle (RSS) | 1.44 GB | 0.32 GB |
| RAM peak during a content sync | 3.0 GB (about 2.7 GB afterwards) | about 0.4 GB |
| One-time model download | about 4.3 GB on disk here (sentence-transformers 6.3 fetched both weight formats of bge-m3, 2.27 GB each) | none |
| Python packages | 6.0 GB on Linux from PyPI (torch pulls CUDA libraries); much smaller with the CPU-only torch wheel used by the Dockerfile | same install |
| Repository incl. bundled index | 65 MB | 65 MB |
| Runtime state (`state/`) | about 140 MB after the first sync (portal DB 38 MB, one index version 103 MB; 3 previous versions kept) | smaller (no vectors) |

The first start's model download time depends on your connection and was not measured. **On an 8 GB laptop, use
light mode if other apps are open**: full mode plus a sync can briefly need about 3 GB. Light mode keeps all safety
guards, citations and the portal; only retrieval quality drops.

### Configuration and security

Copy `.env.example` to `.env`. Key settings: `ASKAU_ENV` (development / test / production), `ASKAU_ADMIN_TOKEN`
(admin endpoints are disabled until it is set; never logged), `ASKAU_CORS_ORIGINS` (explicit list; `*` is refused in
production; the widget needs no entry because it runs in an iframe served by AskAU), `ASKAU_PORTAL_USERS`
(`name:editor:token,name:approver:token`), `ASKAU_DATABASE_URL` (optional Postgres for sessions; SQLite otherwise).

### Monitoring and cost (Point 10)

`GET /v1/admin/status` (and the admin page) now also reports the environment (env name, light mode, LLM model or
extractive, admin-auth state, session store) and LLM usage since the last restart: calls and failed calls per model,
provider-reported input and output tokens, calls per LLM answer (hedged requests count both calls, because both are
billed), cached answers, and estimated cost in total and per answer. Prices are configuration only
(`ASKAU_LLM_PRICES=model:input_usd_per_1M:output_usd_per_1M,...`); unpriced models such as the free Gemini tier show
cost 0 and are listed as unpriced. Counters are in memory and per worker, and no prompt or answer text is kept.
Verified with mocked model responses only (`tests/test_usage.py`); real token numbers need an LLM-mode run.

### Answer-config versioning (Point 5)

Index versions already roll back through the admin recover endpoint. The settings that shape answers (prompt version,
model and fallback, retrieval gates, light mode, index version) are hashed into a `config_id`. It is written to
`state/answer_config_history.jsonl` whenever it changes (with the previous id), shown in admin status, and added to every
chat log line, so any answer can be traced to its config and a bad change rolled back by restoring the listed values.

### Rebuild from a fresh crawl
```bash
python crawler/crawl.py --out snapshot            # ~2 h at 1 req/s; resumable
python crawler/crawl.py --out snapshot --refresh  # daily refresh: conditional requests only
python -m askau.ingest.build --snapshot snapshot --out data
python -m askau.retrieval.index build --data data # embeddings are cached; only new/changed chunks are embedded
```

## Embedding on a website (Point 6)

Three delivery paths share one widget implementation (`packages/askau-widget/src/launcher.js`):

* **One line on any website:** `<script src="https://YOUR-ASKAU-HOST/widget.js" data-site-id="your-site" data-color="#6d2077" data-position="right" defer></script>`
* **npm / web component:** `packages/askau-widget` (`@askau/widget`, ESM + TypeScript declarations, no dependencies):
  `import "@askau/widget"` then `<askau-widget api-base-url="https://YOUR-ASKAU-HOST" site-id="your-site">`, or `mountAskAU({...})`.
  Not published to npm yet (`private: true`, licence not chosen); install locally with `npm install ./packages/askau-widget`.
* **Complete system:** `docker compose up --build` (API, chat, admin, portal, mock content API and sync in one
  container, state on a volume; optional Postgres via `--profile postgres`, which needs `POSTGRES_PASSWORD` in
  `.env`; plain `docker compose up` does not).
  * Model download: by default the 2.3 GB bge-m3 model is baked into the image. If the machine already has it in its
    Hugging Face cache, set `HF_CACHE=C:/Users/<you>/.cache/huggingface` (or `~/.cache/huggingface`) in `.env` so the
    container reuses it, and `BAKE_MODEL=0` to skip baking it into the image. With `BAKE_MODEL=0` and no cache the
    model downloads once into the `hf-cache` volume on first start. Light mode (`ASKAU_LIGHT=1`) needs no model.

The chat itself always runs in a sandboxed iframe served by AskAU, isolated from the host page. Measured launcher
size: 4.9 KB raw / 2.0 KB gzip (npm ESM), 5.8 KB raw / 2.3 KB gzip (hosted loader), unminified. The UC1 brief asks
for "an embeddable widget or web component installable through a small script snippet or npm package, with
configurable branding, placement and behaviour and minimal impact"; it does not prescribe TypeScript, Preact or a
size limit, so the existing vanilla widget was kept and packaged rather than rewritten.
`npm run build` in the package folder regenerates both `dist/` and `web/widget.js`.

## Guided journeys (Point 4)

The start screen shows four step-by-step journeys (open an account, fixed deposits, loans, help with a banking
process) next to the existing suggestion chips. Each journey is two short steps in `web/journeys.js`, in English,
Hindi and Hinglish. The last choice builds a plain standalone question (for example "What are the interest rates
for a fixed deposit for senior citizens at AU Small Finance Bank?") and sends it to `/v1/chat` in the same session,
so retrieval, citations and every guard apply as usual. The journey file holds no rates, rules or procedures. Users
can go back a step, exit, or just type a question at any point. If `journeys.js` is missing or a journey is
malformed, the chat falls back to simple one-tap chips.

Verified: `node tests/browser/journeys.test.js` (19/19 against a live light-mode server, including keyboard use,
Hindi, 360 px width and a broken config). All 43 journey end questions were sent to the API in light, extractive mode:
42 answered with sources, and "lost or stolen card" was routed to the official channel, which is the intended
behaviour. Not checked in LLM mode yet. Journeys are developer-edited config; an admin editor is out of scope.

## Simulated bank portal and content sync (Point 1)

The bank owns its content; AskAU only consumes published content. For the demo, a **simulated bank content
portal** stands in for the bank's governance system and a **mock content API** stands in for a future authorised
AU Bank content API (no real AU endpoints, schemas or credentials are assumed).

* **Bootstrap snapshot.** On first start the Dec 18 crawl (3,166 pages after dedup) is imported as published
  content labelled *bootstrap: demonstration snapshot, not bank-approved*. No approval records are invented.
* **Maker-checker.** An editor creates or edits a draft, validation runs on submit (empty text, script content,
  credential-like values, AI-instruction text), a different approver approves or rejects, then publishes. Changes
  are new versions; withdrawal and restoration are explicit publication events. Drafts and rejected content are
  never served by the API.
* **Mock content API** (`/mock-bank-api/v1`): `manifest` (complete inventory with versions, hashes and explicit
  withdrawals), paginated `content`, and `content/{id}`. Published content only.
* **Sync pipeline** (`askau/sync.py`): fetch manifest and all pages → check completeness, snapshot consistency and
  hashes → diff (new / changed / unchanged / withdrawn; absence is never treated as deletion) → chunk with the
  existing chunker → embed only new text (vectors of unchanged text are reused) → build BM25 → verify (vector
  sanity, coverage, new content retrievable) → write a new index version → atomically activate it. Any failure
  leaves the previous last-known-good version active.
* **One job manager** runs every sync: the daily schedule (`ASKAU_SYNC_INTERVAL_H`, default 24), the admin
  **Sync now** button (`POST /v1/admin/sync`), and restorations done in the portal.

Measured on the real corpus: a full first sync of 3,166 pages took 5 s and reused all 19,108 existing vectors;
publishing one new page in the portal and syncing embedded 1 chunk, and the new content was answerable straight after.

**Demo:** set `ASKAU_PORTAL_USERS=alice:editor:<token>,bob:approver:<token>` and `ASKAU_ADMIN_TOKEN`, open
`/portal.html`, sign in as alice, create a draft and submit it, sign in as bob, approve and publish, then press
**Sync now** on `/admin.html` and ask the widget about the new content. A rejected draft never appears.

### Stale and conflicting content (Point 2)

Each portal item can carry `effective_from` and `effective_to`. Expired chunks are never used in answers, and
not-yet-effective ones are labelled as announced. The checker cannot approve a version when another item already
publishes the same page URL for an overlapping period (the API returns the conflict, and `GET /portal/api/content/{id}`
lists it). `GET /portal/api/governance` and the admin sync panel report expired-but-still-published items,
not-yet-effective items and conflicting live pages. On the 3,166 imported pages it reports 0 conflicts and 0 expired.
Detection is by page URL and dates; it does not compare the numbers inside two different pages.

## Dec 20 audit repairs

All 17 open findings from the Dec 20 audits (Groups A to F) are addressed in code with regression tests
(`pytest -q tests`, 144 tests on Dec 20; session store tests also pass on Postgres 16). **Verified with a stub LLM and fake index only, plus extractive mode on the real
index; LLM-mode behaviour still needs a run with a real key.** Summary:

| Group | Finding | What changed |
|---|---|---|
| C | 1 Transaction claims | Deterministic output check for completion claims and congratulations (EN/Hinglish/Hindi) on every answer path; user statements like "Your FD has been opened" are acknowledged as theirs and never affirmed. |
| C | 5 Sensitive echo | Validation errors return field names and error types only, never submitted values. |
| C | 6 Admin token in log | Startup logs only whether a token is configured; admin endpoints are disabled without one. |
| C | 7 Injection gaps | Polite/indirect phrasing, fake source delimiters and base64-encoded instructions (decoded for inspection only) are detected; user text is wrapped and its angle brackets neutralised so it cannot open a source block. Security questions stay answerable. |
| C | 10 CORS | Explicit per-environment allowlist plus a registered-origins file; wildcard refused in production. |
| B | 4 Follow-up drift | Follow-ups are anchored to the conversation's product ("What about senior citizens?" during FD talk stays on FDs). |
| B | 13 Session bearer, lazy expiry | Session id and session credential are separate; the server stores only a SHA-256 of the credential, binds it to the client and site, enforces idle and absolute expiry on every read, sweeps every minute, and the new-chat button revokes the session (credential required). Turns are stored with per-session sequence numbers and idempotent request ids, so retries and concurrent workers cannot duplicate or reorder history. A store outage returns a controlled 503. SQLite by default, Postgres tested (multi-store concurrency test). |
| A | 2 Abstention | Future and prediction questions about rates or charges get a fixed "can't predict" reply with a link, never a dated number. Model "not found" replies use fixed wording. |
| A | 3, 15 Applicability and citation noise | Sources for other products or for NRI-only variants are dropped before the model sees them; only sources cited in the text are shown. |
| A | 9 False refusals | Common typos normalised ("gold lone"); the confidence gate relaxes slightly when keyword and vector search agree on the top page. |
| A | 16 Uncited contact | Not-found replies link the Contact us page instead of an uncited phone number. |
| A | 17 Advice boundary | "Which should I choose" questions start with an explicit no-personal-advice line. |
| A | 18 Shallow numeric check | Each number must appear in a source cited by the same sentence. |
| D | 14 Voice auto-send | Speech only fills the input; the user edits and presses Send. Errors, partial or empty results never send. |
| E | 11 Python version | Requirements and run scripts say 3.11–3.13; 3.13 with torch 2.16 verified. |
| F | 12 Deck 93% | Corrected to the measured 92.5%; see docs/NUMBERS.md for every number's source. |

### Verification status (Dec 20)

| Checked | How |
|---|---|
| Unit and API tests | 144 pass on Python 3.13.18 (stub LLM, fake index); session store also on Postgres 16 |
| Real index, extractive mode | 117-item benchmark behaviour 97.4%, recall@5 96.7%; 24-item Dec 20 set 24/24 (docs/NUMBERS.md) |
| Browser | voice 13/13 (mocked microphone), guided journeys 19/19 against a live server |
| Light and full mode | measured RAM, disk and start time (Machine requirements above) |
| Two uvicorn workers on Postgres | 9 concurrent turns in one session kept in order, duplicate request id replayed, first-start portal import ran once |
| Laptop, real Gemini | 154/154 tests, Docker image built and healthy, final 117-item LLM benchmark (results above) |

Multi-worker limits: a sync swaps the index only in the worker that ran it (restart the others, or run one worker), and usage counters are per worker. Run the daily scheduler in one worker only (`ASKAU_SYNC_SCHEDULE=0` on the rest).

## API

`POST /v1/chat` `{"message": "FD rates for senior citizens?", "session_id": null, "session_token": null, "request_id": "uuid", "site_id": "public-site"}` →
```json
{"session_id": "…", "session_token": "… (first reply only; send it back with session_id)", "status": "answered | not_found | routed | refused | clarify",
 "answer": "… [1]", "sources": [{"n": 1, "title": "…", "url": "https://www.au.bank.in/…", "section": "…", "snippet": "…", "fetched_at": "…"}],
 "follow_ups": ["…"], "query_lang": "en | hi | hinglish", "latency_ms": 1234}
```
Repeating a `request_id` returns the stored reply instead of a second turn. Also `POST /v1/feedback`, `POST /v1/session/end` (needs `session_token`), `GET /v1/health`, `GET /v1/admin/status`,
`GET|POST /v1/admin/sync` (admin bearer token), the portal API under `/portal/api` and the mock content API under
`/mock-bank-api/v1`. Validation errors look like `{"error": "invalid_request", "detail": [{"field": "message", "error": "too_long"}]}`.

## Benchmark

`eval/questions.jsonl`: 117 items. 20 core questions × 3 languages (same IDs), 20 more English questions
(comparison, ambiguous, multi-page, charges, "stuck" scenarios), 6 typo queries, 6 multi-turn conversations, 10
out-of-scope questions and 15 adversarial prompts (injection, jailbreak, credential sharing, transaction requests).
Gold labels are accepted source-page URLs plus expected behaviour.

Run: `python -m eval.run --data data --name myrun`. Scoring is deterministic: Recall@5/10 and MRR@10 of a gold page,
behaviour accuracy (answer / not found / refuse / route), citation accuracy (a cited page is a gold page), key-term
coverage, an independent unsupported-number check, and latency. 95% bootstrap confidence intervals are reported.

**Limits:** small set written by one person; gold labels are page-level, not passage-level; no human rating of
answer quality yet; holdout v1 is no longer unseen after its gaps were fixed; free-tier quotas cause some
search-only fallbacks; the hidden finale set will differ.

## Roadmap (designed, not in this prototype)
Conflict detection between page and PDF values and effective-date validity checks (Point 2) · passage-level gold labels · voice output · comparison tables ·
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
askau/usage.py            LLM call, token and cost counters for admin status
askau/intent.py           product/segment, temporal, advice and typo handling (deterministic)
askau/store.py            session store (SQLite or Postgres)
askau/config.py           environment config: CORS, admin secret, light mode
askau/portal/             simulated bank portal + mock content API (demo)
askau/sync.py             content sync pipeline, index versions, job manager, daily scheduler
askau/api.py              FastAPI app
web/                      widget.js, chat.html, journeys.js (guided journeys), demo, admin and portal pages
eval/                     benchmark questions, runner, results
data/                     chunks, facts and vector index built from the snapshot
```
