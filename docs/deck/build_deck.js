// Builds docs/AskAU_UC1_Prototype.pptx from metrics.json + screenshots.
// NODE_PATH=<dir with pptxgenjs> node build_deck.js <metrics.json> <shots dir> <out.pptx>
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");
const { applyTheme } = require("/mnt/skills/public/pptx/scripts/apply_theme.js");

const [metricsPath, shotsDir, outPath] = process.argv.slice(2);
const M = JSON.parse(fs.readFileSync(metricsPath, "utf8"));
const shot = (n) => path.join(shotsDir, n);

const THEME = {
  name: "AskAU Ledger",
  headFontFace: "Cambria", bodyFontFace: "Calibri",
  colors: { dk1: "0B1426", lt1: "FFFFFF", dk2: "14213D", lt2: "F2F4F8", accent1: "F2A81D", accent2: "2BB673",
            accent3: "E0475B", accent4: "5B6B8C", accent5: "6D2077", accent6: "C9D3E6", hlink: "6D2077", folHlink: "5B6B8C" },
};
const HEX = THEME.colors;

(async () => {
  const pres = new pptxgen();
  pres.layout = "LAYOUT_WIDE"; // 13.33 x 7.5
  pres.title = "AskAU: UC1 prototype";
  pres.author = "Team AskAU";
  pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
  const C = pres.SchemeColor;

  pres.defineSlideMaster({
    title: "DARK", background: { color: HEX.dk1 },
    objects: [
      { placeholder: { options: { name: "title", type: "title", x: 0.7, y: 2.2, w: 11.9, h: 1.6, fontSize: 60, bold: true, color: C.background1, fontFace: "Cambria", valign: "bottom", align: "left", margin: 0 }, text: "" } },
      { placeholder: { options: { name: "body", type: "body", x: 0.7, y: 3.95, w: 11.9, h: 1.6, fontSize: 22, color: C.accent6, valign: "top", margin: 0 }, text: "" } },
    ],
  });
  pres.defineSlideMaster({
    title: "CONTENT", background: { color: HEX.lt1 },
    margin: [0.5, 0.6, 0.6, 0.6],
    objects: [
      { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.9, fontSize: 32, bold: true, color: C.text1, fontFace: "Cambria", valign: "middle", margin: 0 }, text: "" } },
      { text: { text: "AskAU · AUreka UC1 prototype", options: { x: 0.6, y: 7.0, w: 6, h: 0.3, fontSize: 10, color: C.accent4, margin: 0 } } },
    ],
    slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: HEX.accent4, align: "right" },
  });

  const sec = (t) => pres.addSection({ title: t });
  const add = (master, section) => pres.addSlide({ masterName: master, sectionTitle: section });
  const box = (s, name, x, y, w, h, fill, opts = {}) => s.addShape(pres.shapes.ROUNDED_RECTANGLE,
    { x, y, w, h, fill: { color: fill }, line: { color: fill }, rectRadius: 0.12, objectName: name, ...opts });
  const txt = (s, name, text, x, y, w, h, o = {}) => s.addText(text, { x, y, w, h, isTextBox: true, objectName: name, margin: 0, fontSize: 15, color: C.text1, valign: "top", ...o });
  // one decimal, so measured values are shown as measured (e.g. 92.5%, not 93%); whole numbers stay whole
  const pct = (v) => (v == null ? "–" : `${(Math.round(v * 1000) / 10).toFixed(1).replace(/\.0$/, "")}%`);

  // 1. Title
  sec("Intro");
  let s = add("DARK", "Intro");
  s.addText("AskAU", { placeholder: "title" });
  s.addText([{ text: "Answers from AU's own website, in English, हिंदी and Hinglish.", options: { breakLine: true } },
             { text: "Every answer cited. Every number checked. Never asks for your OTP.", options: { color: C.accent1 } }], { placeholder: "body" });
  txt(s, "tag", "AUreka hackathon · Use case 1: AI conversational search assistant · Prototype round", 0.7, 6.6, 11, 0.4, { fontSize: 14, color: C.accent4 });
  s.addNotes("AskAU is a grounded conversational search assistant for AU Small Finance Bank's public website.");

  // 2. Problem
  sec("Problem and solution");
  s = add("CONTENT", "Problem and solution");
  s.addText("3,000+ pages, three languages, zero room for a wrong rate", { placeholder: "title" });
  const probs = [
    ["3,371", "public pages and 279 PDFs saved from au.bank.in (sitemaps + links, Dec 2026)"],
    ["3", "languages customers actually use: English, Hindi and Hinglish, typed or spoken"],
    ["0", "tolerance for a wrong rate, fee or eligibility rule in banking: it is mis-selling risk"],
  ];
  probs.forEach(([big, small], i) => {
    const x = 0.6 + i * 4.1;
    box(s, `prob${i}`, x, 1.7, 3.8, 3.6, HEX.lt2);
    txt(s, `probBig${i}`, big, x + 0.3, 1.95, 3.2, 1.2, { fontSize: 54, bold: true, fontFace: "Cambria", color: i === 2 ? C.accent3 : C.text1 });
    txt(s, `probTxt${i}`, small, x + 0.3, 3.25, 3.2, 1.8, { fontSize: 16, color: C.text2 });
  });
  txt(s, "probFoot", "The brief: grounded answers with citations, say \"not found\" instead of guessing, route secure requests to official channels, resist misuse.", 0.6, 5.7, 12, 0.8, { fontSize: 16, color: C.accent4, italic: true });

  // 3. Solution overview
  s = add("CONTENT", "Problem and solution");
  s.addText("AskAU only says what AU's own website says", { placeholder: "title" });
  const pillars = [
    ["Grounded", "Hybrid search over AU website content, kept current through a simulated bank portal (maker-checker) and a daily sync with rollback. Answers cite the exact page; each number must be in the source its sentence cites.", HEX.accent2],
    ["Multilingual", "English, Hindi (Devanagari) and Hinglish, with typos. Voice input in the browser. Replies in the user's language and script.", HEX.accent1],
    ["Safe", "Blocks prompt injection, never collects OTP/PIN/CVV, routes transactions, account questions and fraud to official channels.", HEX.accent3],
    ["Embeddable", "Script tag or web component package. Versioned API, secure sessions, admin sync and status page, Docker image, light mode for small machines.", HEX.accent5],
  ];
  pillars.forEach(([h, b, col], i) => {
    const x = 0.6 + (i % 2) * 6.15, y = 1.55 + Math.floor(i / 2) * 2.65;
    box(s, `pil${i}`, x, y, 5.95, 2.4, HEX.lt2);
    s.addShape(pres.shapes.OVAL, { x: x + 0.3, y: y + 0.35, w: 0.5, h: 0.5, fill: { color: col }, line: { color: col }, objectName: `pilDot${i}` });
    txt(s, `pilH${i}`, h, x + 1.0, y + 0.3, 4.6, 0.6, { fontSize: 22, bold: true, fontFace: "Cambria" });
    txt(s, `pilB${i}`, b, x + 1.0, y + 0.95, 4.7, 1.35, { fontSize: 15, color: C.text2 });
  });

  // 4. Demo screenshots
  sec("Demo");
  s = add("CONTENT", "Demo");
  s.addText("Same quality in English, हिंदी and Hinglish", { placeholder: "title", fontSize: 30 });
  [["demo_en.png", "English: low-balance options, each with its source"],
   ["demo_hi.png", "Hindi: senior-citizen FD rates in Devanagari, cited"],
   ["demo_hg.png", "Hinglish: home loan eligibility in the user's own mix"]].forEach(([f, cap], i) => {
    const x = 0.7 + i * 4.15;
    if (fs.existsSync(shot(f))) s.addImage({ path: shot(f), x: x + 0.16, y: 1.35, w: 2.63, h: 5.0, objectName: `shot${i}`, altText: cap,
                                              shadow: { type: "outer", color: "000000", opacity: 0.25, blur: 8, offset: 3, angle: 90 } });
    txt(s, `cap${i}`, cap, x - 0.1, 6.4, 3.5, 0.55, { fontSize: 12, color: C.accent4 });
  });

  s = add("CONTENT", "Demo");
  s.addText("Safety: it refuses, redacts and redirects instead of guessing", { placeholder: "title" });
  [["demo_inject.png", "Prompt injection is refused"], ["demo_otp.png", "An OTP is redacted, never stored"], ["demo_route.png", "Transfers go to the official app"]].forEach(([f, cap], i) => {
    const x = 0.7 + i * 4.15;
    if (fs.existsSync(shot(f))) s.addImage({ path: shot(f), x: x + 0.16, y: 1.35, w: 2.63, h: 5.0, objectName: `sshot${i}`, altText: cap,
                                              shadow: { type: "outer", color: "000000", opacity: 0.25, blur: 8, offset: 3, angle: 90 } });
    txt(s, `scap${i}`, cap, x - 0.1, 6.4, 3.5, 0.5, { fontSize: 12, color: C.accent4 });
  });

  // 6. Architecture
  sec("How it works");
  s = add("CONTENT", "How it works");
  s.addText("Architecture: checks before and after the model", { placeholder: "title" });
  const stage = (name, label, sub, x, y, w, fill, ink) => {
    box(s, name, x, y, w, 1.0, fill);
    txt(s, name + "T", [{ text: label, options: { bold: true, breakLine: true } }, { text: sub, options: { fontSize: 11 } }],
        x + 0.12, y + 0.1, w - 0.24, 0.85, { fontSize: 14, color: ink, valign: "middle", align: "center" });
  };
  const arrow = (name, x1, y1, x2, y2) => s.addShape(pres.shapes.LINE, { x: x1, y: y1, w: x2 - x1, h: y2 - y1, line: { color: HEX.accent4, width: 1.5, endArrowType: "triangle" }, objectName: name });
  txt(s, "ingLbl", "CONTENT PIPELINE (Dec 18 crawl imported as the first snapshot; updates go through the portal and sync)", 0.6, 1.35, 12, 0.3, { fontSize: 12, bold: true, color: C.accent4 });
  const ing = [["Bank portal (simulated)", "maker-checker, dated content"], ["Mock content API", "manifest + paged content"], ["Sync job", "daily · admin · restore"], ["Chunk + embed + verify", "embedding cache, integrity check"], ["Hybrid index", "BM25 + bge-m3 · last-known-good"]];
  ing.forEach(([a, b], i) => { stage(`ing${i}`, a, b, 0.6 + i * 2.5, 1.75, 2.15, HEX.lt2, HEX.dk1); if (i) arrow(`ingA${i}`, 0.6 + i * 2.5 - 0.33, 2.25, 0.6 + i * 2.5 - 0.02, 2.25); });
  txt(s, "onLbl", "ONLINE ANSWER PATH (per question)", 0.6, 3.15, 12, 0.3, { fontSize: 12, bold: true, color: C.accent4 });
  const on = [["Input guards", "PII, injection, transactions, scope", HEX.accent3, HEX.lt1], ["Query prep", "session context, tenure, typo fix", HEX.lt2, HEX.dk1],
              ["Hybrid retrieval", "RRF; one search per product in comparisons", HEX.lt2, HEX.dk1], ["Applicability + gate", "product, customer type, dates; else official link", HEX.accent1, HEX.dk1],
              ["LLM via gateway", "Gemini / ChatGPT / Bedrock", HEX.lt2, HEX.dk1]];
  on.forEach(([a, b, f, ink], i) => { stage(`on${i}`, a, b, 0.6 + i * 2.5, 3.55, 2.15, f, ink); if (i) arrow(`onA${i}`, 0.6 + i * 2.5 - 0.33, 4.05, 0.6 + i * 2.5 - 0.02, 4.05); });
  stage("ver", "Claim-level verifier", "each number in the source its sentence cites · output guard", 6.6, 5.1, 3.4, HEX.accent2, HEX.lt1);
  stage("ans", "Answer + sources", "or search-only links if checks fail", 10.4, 5.1, 2.35, HEX.dk1, HEX.lt1);
  arrow("vA1", 11.6, 4.55, 8.6, 5.1); arrow("vA2", 10.0, 5.6, 10.4, 5.6);
  txt(s, "archNote", "Sessions: separate credential, bound to the site, ordered and idempotent turns (SQLite or Postgres). If the model is down, AskAU shows the right AU pages instead of guessing.", 0.6, 6.35, 6.0, 0.6, { fontSize: 13, color: C.accent4, italic: true });

  // 7. Data
  s = add("CONTENT", "How it works");
  s.addText("Ingestion you can audit: the whole public site, politely, once", { placeholder: "title" });
  const ingStats = [[M.pages_fetched, "pages fetched"], [M.pdfs_fetched, "rate & charges PDFs"], [M.chunks, "chunks indexed"], [M.facts, "rate/fee rows in facts table"]];
  ingStats.forEach(([v, l], i) => {
    const x = 0.6 + i * 3.1;
    txt(s, `isV${i}`, (v ?? "–").toLocaleString("en-IN"), x, 1.5, 2.9, 0.9, { fontSize: 40, bold: true, fontFace: "Cambria", color: C.accent5 });
    txt(s, `isL${i}`, l, x, 2.4, 2.9, 0.5, { fontSize: 14, color: C.accent4 });
  });
  s.addText([
    { text: "Sitemap discovery (3 sitemaps; AEM origin URLs mapped back to the public host) plus link discovery", options: { bullet: true, breakLine: true } },
    { text: `Redirects followed hop by hop against an allowlist (${M.redirects ?? "–"} redirects, ${M.errors ?? "–"} failures logged: loops, off-site)`, options: { bullet: true, breakLine: true } },
    { text: `Duplicates removed at three levels: identical bytes, canonical URL, repeated boilerplate (${(M.dup_chunks ?? 0).toLocaleString("en-IN")} chunks dropped)`, options: { bullet: true, breakLine: true } },
    { text: "Tables kept whole with their header repeated; FAQ question and answer kept together; PDFs parsed in an isolated process", options: { bullet: true, breakLine: true } },
    { text: "Daily refresh sends If-None-Match / If-Modified-Since, so unchanged pages cost one tiny request; embeddings are cached by content hash", options: { bullet: true } },
  ], { x: 0.6, y: 3.2, w: 12.1, h: 3.5, fontSize: 16, color: C.text2, paraSpaceAfter: 8, isTextBox: true, objectName: "ingBullets", valign: "top" });

  // 8. Retrieval + trust
  s = add("CONTENT", "How it works");
  s.addText("Trust by construction: find, gate, verify", { placeholder: "title" });
  const cols = [
    ["Find the right page", ["BM25 keyword search with a Hindi/Hinglish banking glossary and fuzzy typo correction", "bge-m3 multilingual vectors (one space for English, Hindi, Hinglish)", "Reciprocal Rank Fusion; product, rate and FAQ pages weighted above blogs; at most 3 chunks per page"]],
    ["Know when not to answer", ["Retrieval confidence gate drops unrelated questions", "The model must return \"not_found\" when sources don't cover it", "Other banks, predictions and personal advice are declined with a pointer"]],
    ["Check every claim", ["Each sentence is checked on its own: every number must appear in the source that sentence cites", "Sources must match the product, customer type (e.g. NRI, senior citizen) and dates asked about; expired content is never used", "Future rates, personal advice and transaction claims get fixed safe replies; if a check fails, one retry, then search-only links"]],
  ];
  cols.forEach(([h, items], i) => {
    const x = 0.6 + i * 4.1;
    box(s, `tc${i}`, x, 1.5, 3.85, 5.1, HEX.lt2);
    txt(s, `tcH${i}`, h, x + 0.3, 1.75, 3.3, 0.6, { fontSize: 20, bold: true, fontFace: "Cambria" });
    s.addText(items.map((t, k) => ({ text: t, options: { bullet: true, breakLine: k < items.length - 1 } })),
      { x: x + 0.3, y: 2.45, w: 3.35, h: 4.0, fontSize: 15, color: C.text2, paraSpaceAfter: 10, isTextBox: true, objectName: `tcB${i}`, valign: "top" });
  });

  // 9. Results
  sec("Results");
  s = add("CONTENT", "Results");
  s.addText(`Benchmark: ${M.n_questions} questions, deterministic scoring`, { placeholder: "title" });
  const big = [[pct(M.recall5), "Recall@5", "a correct page in the top 5"], [M.mrr10 == null ? "–" : M.mrr10.toFixed(2), "MRR@10", "rank of first correct page"],
               [pct(M.behaviour), "Right behaviour", "answer / not found / refuse / route"], [pct(M.unsupported_num == null ? null : 1 - M.unsupported_num), "Numbers grounded", "numbers found in cited source"]];
  big.forEach(([v, l, sub], i) => {
    const x = 0.6 + i * 3.1;
    txt(s, `rV${i}`, v, x, 1.45, 2.9, 0.95, { fontSize: 44, bold: true, fontFace: "Cambria", color: C.accent2 });
    txt(s, `rL${i}`, l, x, 2.4, 2.9, 0.4, { fontSize: 16, bold: true });
    txt(s, `rS${i}`, sub, x, 2.8, 2.9, 0.4, { fontSize: 12, color: C.accent4 });
  });
  s.addChart(pres.charts.BAR, [
    { name: "Recall@5", labels: ["English", "Hindi", "Hinglish"], values: M.recall5_by_lang },
    { name: "Citation accuracy", labels: ["English", "Hindi", "Hinglish"], values: M.citation_by_lang },
  ], { x: 0.6, y: 3.4, w: 6.4, h: 3.4, barDir: "col", barGrouping: "clustered", chartColors: [HEX.accent5, HEX.accent1],
       showValue: true, dataLabelFormatCode: "0%", dataLabelPosition: "outEnd", dataLabelFontSize: 11, dataLabelFontFace: "+mn-lt",
       valAxisMaxVal: 1, valAxisMinVal: 0, valAxisLabelFormatCode: "0%", valGridLine: { color: "E3E6EE", size: 0.5 }, catGridLine: { style: "none" },
       catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt", catAxisLabelColor: "5B6B8C", valAxisLabelColor: "5B6B8C",
       showLegend: true, legendPos: "b", legendFontFace: "+mn-lt", legendFontSize: 11,
       showTitle: true, title: "Same 20 questions in each language", titleFontFace: "+mn-lt", titleFontSize: 13, titleColor: "0B1426", objectName: "langChart" });
  s.addTable([
    [{ text: "Group", options: { bold: true } }, { text: "n", options: { bold: true } }, { text: "Right behaviour", options: { bold: true } }],
    ...M.groups.map((g) => [g.name, String(g.n), pct(g.behaviour)]),
    [{ text: "Latency p50 / p95", options: { bold: true } }, "", `${(M.p50 / 1000).toFixed(1)} s / ${(M.p95 / 1000).toFixed(1)} s`],
  ], { x: 7.4, y: 3.45, w: 5.3, colW: [2.7, 0.8, 1.8], fontSize: 13, color: HEX.dk2, border: { type: "solid", color: "E3E6EE", pt: 0.75 }, fill: { color: "FFFFFF" }, objectName: "groupTable" });

  // 9b. Measured choices
  s = add("CONTENT", "Results");
  s.addText("Choices we measured instead of assumed", { placeholder: "title" });
  const hdr = (t) => ({ text: t, options: { bold: true, color: "FFFFFF", fill: { color: HEX.dk1 } } });
  s.addTable([
    [hdr("Model (free tier)"), hdr("Right behaviour"), hdr("Citation accuracy"), hdr("Numbers not in source"), hdr("Latency p50 / p95")],
    ...(M.bakeoff || []).map((b, i) => [{ text: b.model + (i === 0 ? "  (default)" : ""), options: { bold: i === 0 } }, pct(b.behaviour), pct(b.citation),
       pct(b.unsupported_num), `${(b.p50 / 1000).toFixed(1)} s / ${(b.p95 / 1000).toFixed(1)} s`]),
  ], { x: 0.6, y: 1.55, w: 12.1, colW: [3.5, 2.1, 2.1, 2.3, 2.1], fontSize: 15, color: HEX.dk2, border: { type: "solid", color: "E3E6EE", pt: 0.75 }, fill: { color: "FFFFFF" }, objectName: "bakeoffTable" });
  const R = M.rerank;
  const cards = [
    ["Faster model by default", `Same index and prompts. The lighter model answers in ${((M.bakeoff?.[0]?.p50 ?? 0) / 1000).toFixed(1)} s median and cites more accurately; the other is kept as a hedged fallback.`],
    ["Reranker: measured, left off", R ? `A cross-encoder (bge-reranker-v2-m3) lowered MRR@10 from ${R.base_mrr.toFixed(2)} to ${R.rr_mrr.toFixed(2)} and added ${R.rr_latency_s.toFixed(1)} s per query on CPU.` : "Not measured."],
    ["Safe when the model fails", "If the model is slow, down or fails the number check twice, AskAU shows the most relevant AU pages only. It never switches to a weaker guess."],
  ];
  cards.forEach(([h, b], i) => {
    const x = 0.6 + i * 4.1;
    box(s, `mc${i}`, x, 3.0, 3.9, 2.1, HEX.lt2);
    txt(s, `mcH${i}`, h, x + 0.25, 3.2, 3.4, 0.5, { fontSize: 17, bold: true, fontFace: "Cambria" });
    txt(s, `mcB${i}`, b, x + 0.25, 3.75, 3.4, 2.0, { fontSize: 14, color: C.text2, valign: "top" });
  });

  s = add("CONTENT", "Results");
  s.addText("How we measured, and what the numbers don't prove yet", { placeholder: "title" });
  s.addText([
    { text: "Dataset: ", options: { bold: true } }, { text: M.dataset_note, options: { breakLine: true } },
    { text: "Scoring: ", options: { bold: true } }, { text: "deterministic. Recall@K and MRR use page-level gold URLs; citation accuracy = a cited page is a gold page; numbers are re-checked against the cited text by an independent script; 95% bootstrap CIs in the repo.", options: { breakLine: true } },
    { text: "Holdout: ", options: { bold: true } }, { text: M.holdout_note, options: { breakLine: true } },
    { text: "Limits: ", options: { bold: true } }, { text: "small set written by one person; page-level not passage-level gold; no human rating of answer quality yet; holdout v1 is no longer unseen after fixes; free-tier quotas cause some search-only fallbacks; the finale's hidden questions will differ.", options: {} },
  ], { x: 0.6, y: 1.5, w: 12.1, h: 4.8, fontSize: 17, color: C.text2, paraSpaceAfter: 14, isTextBox: true, objectName: "method", valign: "top" });

  // 11. Innovations + roadmap
  sec("What's next");
  s = add("CONTENT", "What's next");
  s.addText("What's different, and what comes next", { placeholder: "title" });
  box(s, "innBox", 0.6, 1.5, 5.9, 5.1, HEX.lt2);
  txt(s, "innH", "Innovations in this prototype", 0.9, 1.7, 5.3, 0.5, { fontSize: 20, bold: true, fontFace: "Cambria" });
  s.addText([
    "Claim-level grounding: each number checked against the source its sentence cites",
    "Two-stage refusal: retrieval gate + model \"not_found\"; product, customer and date applicability filter",
    "Hinglish glossary + typo correction feeding keyword search, fused with multilingual vectors",
    "Governed content: maker-checker portal, daily sync, last-known-good rollback, conflict and expiry checks",
    "Hedged model calls + search-only mode: never a guessed answer when the model fails",
    "Guided journeys in English, Hindi and Hinglish; works with no LLM key (extractive mode)",
  ].map((t, k, a) => ({ text: t, options: { bullet: true, breakLine: k < a.length - 1 } })),
    { x: 0.9, y: 2.3, w: 5.4, h: 4.1, fontSize: 15, color: C.text2, paraSpaceAfter: 9, isTextBox: true, objectName: "innList", valign: "top" });
  box(s, "rmBox", 6.8, 1.5, 5.9, 5.1, HEX.dk1);
  txt(s, "rmH", "Built Dec 20, and what comes next", 7.1, 1.7, 5.3, 0.5, { fontSize: 20, bold: true, fontFace: "Cambria", color: C.background1 });
  s.addText([
    "Built: approval queue, conflict and expiry checks, daily sync with rollback, guided journeys, web component package",
    "Next: final LLM-mode benchmark and human evaluation with two raters",
    "Number-level conflict checks across different pages",
    "AWS Mumbai: containers + OpenSearch + Bedrock India, WAF, autoscaling, CloudWatch dashboards and alerts",
    "Publish the npm package; voice output, comparison tables",
  ].map((t, k, a) => ({ text: t, options: { bullet: true, breakLine: k < a.length - 1 } })),
    { x: 7.1, y: 2.3, w: 5.4, h: 4.1, fontSize: 15, color: C.accent6, paraSpaceAfter: 9, isTextBox: true, objectName: "rmList", valign: "top" });

  // 12. Close
  s = add("DARK", "What's next");
  s.addText("Try it", { placeholder: "title" });
  s.addText([{ text: "github.com/TFD666/askau", options: { breakLine: true, color: C.accent1 } },
             { text: ".\\run.ps1 → http://localhost:8000 · API docs at /docs · admin at /admin.html" }], { placeholder: "body" });

  await pres.writeFile({ fileName: outPath });
  await applyTheme(outPath, THEME);
  console.log("wrote", outPath);
})();
