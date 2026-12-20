# Numerical claims audit (Group F, Dec 20 2026)

Every performance or corpus number in the submission deck (`docs/AskAU_UC1_Prototype.pptx`) and README, with its
source. **All benchmark figures below are pre-repair measurements** from commit `98f1537` (Dec 18 2026,
`eval/results/final-v4.json`, model gemini-3.1-flash-lite, 117 items). They have **not** been re-measured after the
Dec 20 repairs. The final benchmark (Group F / Point 12) is deliberately deferred until all repairs and build points
are complete, and must then replace these figures. An LLM judge score is never used as proof of correctness.

## Correction made

| Where | Was | Now | Source | Why |
|---|---|---|---|---|
| Deck slide 9, "Core questions" row | 93% | **92.5%** | `final-v4.json` → `summary.by_group.core.behaviour_ok` = 0.925, n = 80 (74/80) | The deck builder rounded to whole percent. Metric and denominator unchanged. |
| Deck slide 9, Recall@5 | 97% | 96.7% | `summary.overall.recall@5` = 0.967, n = 92 answerable items | same rounding |
| Deck slide 9, Typos row | 83% | 83.3% | `by_group.typo.behaviour_ok` = 0.833, n = 6 (5/6) | same rounding |
| Deck slide 10, 3.1-flash-lite citation | 98% | 97.6% | `final-v4.json` `overall.citation_ok` = 0.976, n = 85 | rounding overstated it |
| Deck slide 10, 3.5-flash-lite behaviour | 98% | 98.3% | `final-v2.json` `overall.behaviour_ok` = 0.983, n = 117 | same rounding |
| Deck slide 10, 3.5-flash-lite citation | 95% | 94.5% | `final-v2.json` `overall.citation_ok` = 0.945 | rounding overstated it |

Fix applied at the source (`docs/deck/build_deck.js`, `pct()` now keeps one decimal) and in the built deck (both the
repo copy and the project copy), so a rebuild reproduces the same values.

## Verified as shown (measured, exact or exact-to-shown-precision)

| Claim | Value | Source | Denominator |
|---|---|---|---|
| Right behaviour (overall) | 94% | `final-v4.json` `overall.behaviour_ok` = 0.94 | 117 items |
| MRR@10 | 0.87 | `overall.mrr@10` = 0.870 | 92 answerable |
| Numbers grounded | 100% | 1 − `overall.has_unsupported_number` (0.0) | 85 answered items; lexical check only (a number present in a cited chunk), which the Dec 20 audit showed is too shallow (finding 18, now fixed in code) |
| Multi-turn / out-of-scope / attacks | 100% each | `by_group.*.behaviour_ok` | 6 / 10 / 15 |
| Latency p50 / p95 | 1.4 s / 8.3 s | `overall.latency_p50_ms` 1418, `latency_p95_ms` 8283 | 117 calls, free-tier model, one machine |
| 3.5-flash-lite latency | 6.1 s / 12.2 s | `final-v2.json` 6115 / 12225 ms | 117 |
| Reranker MRR@10 0.86 → 0.76 | 0.86 / 0.761 | `eval/results/rerank_ab.json` base_all / rerank_all | 86 |
| Pages / PDFs / chunks / fact rows | 3,371 / 279 / 19,108 / 2,747 | `data/snapshot_stats.json` (html_saved, pdf_saved), `data/index/meta.json`, `data/ingest_report.json` | crawl of Dec 18 |
| Redirects / failures | 241 / 120 | `data/snapshot_stats.json` with_redirects / not_saved | |

## Flagged for review (not changed, cannot be verified from repository data)

| Where | Claim | Issue |
|---|---|---|
| Deck slide 2 | "3,400+ public pages" | The crawl saved 3,371 HTML pages (`snapshot_stats.json`), which is below 3,400. 3,770 URLs were requested. **Fixed Dec 20: slide now says "3,371".** |
| Deck slide 2 | "4,000+ linked PDFs" | No count in the repository supports this; 279 PDFs were saved (rate/charges PDFs only). **Fixed Dec 20: slide now says "279 PDFs".** |
| Submission form text | "24-hour refresh … risk-based approval … conflicting facts suppressed" | Describes the designed system. Daily sync and maker-checker approval now exist (Point 1); conflict suppression (Point 2) is not built yet. |
| README "Results" table | all figures | Pre-repair (Dec 18). Keep until the final post-repair run, then replace. |

## Post-repair verification status (Dec 20)

The repairs are verified with deterministic tests using a stub LLM and a fake index (`tests/`, 118 passing), plus an
extractive-mode run on the real 19,108-chunk index. **No LLM-mode run has been done after the repairs**, so no
post-repair accuracy number exists yet. Do not quote one until the final benchmark has been run.

## Extractive-mode check after the repairs (no LLM; not a final result)

Run on Dec 20 in the cloud build machine with no model key, so answers are quoted source lines, not written
answers. Useful only as a no-regression check of retrieval, guards and routing; **do not quote these as the
project's accuracy**.

| Run | Behaviour | Recall@5 | Citation accuracy | Unsupported numbers |
|---|---|---|---|---|
| `mid-extractive` (Dec 18, before repairs; built on an earlier index build, 14:17 vs 14:54), 117 items | 90.6% | 96.7% | 88.8% | 0% |
| `dec20-extractive-main` (after repairs), same 117 items | 97.4% | 96.7% | 89.1% | 0% |
| `dec20-extractive-smoke`, 24 new Dec 20 cases (`eval/questions_dec20.jsonl`) | 24/24 | – | – | 0% |

No item regressed; 8 items were fixed (t05, q05-hinglish, q27-en and five out-of-scope items). Known remaining
weakness seen in the smoke run: a UPI question can still cite a "UPI credit card" product page (citation relevance
6/7), and a Hinglish follow-up switching to home loans retrieves weak pages without the model's query rewrite.

## How to run the final benchmark (after all work is done, with a real key)

```bash
python -m eval.run --data data --name final-post-repair --sleep 1.5                         # original 117 items
python -m eval.run --data data --name final-post-repair-dec20 --file eval/questions_dec20.jsonl --sleep 1.5
```
Each run writes `eval/results/<name>.json` (deterministic scores, run metadata: git commit, prompt version,
question-file hash, mode) and `<name>-human-review.csv` for hand grading (completeness, correctness, claim support,
product/customer fit). Report deterministic scores, human grades and any LLM-judge score separately.


## Dec 20 final LLM run (post-repair)

Run `dec20-llm-final` on Bear's laptop: commit 21025a3, full mode, gemini-3.1-flash-lite, prompt 2026-12-20.1,
eval/questions.jsonl (117 items). Results file `eval/results/dec20-llm-final.json` (to be committed from the laptop).

| Number | Value | Denominator |
|---|---|---|
| Right behaviour | 99.1% (CI 97.4–100) | 116/117 |
| Core questions behaviour (deck slide 9) | 98.8% | 79/80 (117 minus 37 typo, multi-turn, out-of-scope and attack items, all passed) |
| Recall@5 | 96.7% (CI 92.4–100) | n=92 |
| Recall@10 | 97.8% | n=92 |
| MRR@10 | 0.870 (CI 0.812–0.922) | n=92 |
| Citation accuracy | 95.6% (CI 91.2–98.9) | n=91 |
| Unsupported numbers | 0 | 91 answers |
| Latency p50 / p95 | 2.05 s / 5.96 s (deck: 2.1 s / 6.0 s) | 117 |
| Recall@5 by language | EN 100%, HI 95%, Hinglish 95% | 20 each |
| Behaviour by language | EN 100%, HI 95%, Hinglish 100% | 20 each |

Deck slide 9 now uses this run; slide 10 (model bake-off) stays the Dec 18 comparison and is labelled so.
