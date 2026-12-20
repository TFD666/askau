// Group D acceptance tests: voice input fills the composer and never sends by itself.
// Uses a controlled SpeechRecognition mock (no microphone). These are MOCKED results, not real-device tests.
// Run: ASKAU_URL=http://localhost:8000 node tests/browser/voice.test.js
const { chromium } = require("playwright");
const URL = (process.env.ASKAU_URL || "http://localhost:8000") + "/chat.html";

const MOCK = `
  window.__recs = [];
  class FakeSR {
    constructor() { window.__recs.push(this); this.started = false; }
    start() { if (window.__deny) { setTimeout(() => { this.onerror && this.onerror({ error: "not-allowed" }); this.onend && this.onend(); }, 0); return; } this.started = true; }
    stop() { setTimeout(() => this.onend && this.onend(), 0); }
    emit(parts) { // parts: [[text, isFinal], ...]
      const results = parts.map(([t, f]) => Object.assign([{ transcript: t }], { isFinal: f }));
      this.onresult && this.onresult({ results });
    }
  }
  if (!window.__noSR) window.SpeechRecognition = FakeSR;
`;

(async () => {
  const browser = await chromium.launch();
  const results = [];
  async function page(opts = {}) {
    const ctx = await browser.newContext();
    const p = await ctx.newPage();
    if (opts.noSR) await p.addInitScript("window.__noSR = true; Object.defineProperty(window, \"webkitSpeechRecognition\", { value: undefined, configurable: true }); Object.defineProperty(window, \"SpeechRecognition\", { value: undefined, configurable: true, writable: true });");
    if (opts.deny) await p.addInitScript("window.__deny = true;");
    await p.addInitScript(MOCK);
    p.__posts = [];
    p.on("request", r => { if (r.url().includes("/v1/chat") && r.method() === "POST") p.__posts.push(JSON.parse(r.postData()).message); });
    await p.goto(URL);
    await p.waitForSelector("#q");
    return p;
  }
  const rec = p => p.evaluateHandle(() => window.__recs[window.__recs.length - 1]);
  const ok = (name, cond) => { results.push([name, !!cond]); };
  const settle = p => p.waitForTimeout(400);

  // 1, 2, 3: recognition fills, can be edited, explicit Send submits once
  let p = await page();
  await p.click("#mic");
  let r = await rec(p);
  await r.evaluate(x => x.emit([["what is the fd rate", true]]));
  await r.evaluate(x => x.stop()); await settle(p);
  ok("1 recognition populates input without sending", (await p.inputValue("#q")) === "what is the fd rate" && p.__posts.length === 0);
  await p.fill("#q", "what is the FD rate for senior citizens");
  ok("2 recognised text can be edited", (await p.inputValue("#q")).endsWith("senior citizens"));
  await p.click("button[type=submit]"); await p.waitForTimeout(1500);
  ok("3 explicit Send submits the edited text once", p.__posts.length === 1 && p.__posts[0] === "what is the FD rate for senior citizens");

  // 4 empty recognition
  p = await page(); await p.click("#mic"); r = await rec(p);
  await r.evaluate(x => x.emit([["", true]])); await r.evaluate(x => x.stop()); await settle(p);
  ok("4 empty recognition does not submit", p.__posts.length === 0 && (await p.inputValue("#q")) === "");

  // 5 partial (interim only) is kept for review (browsers often end before marking it final) and not submitted
  p = await page(); await p.fill("#q", "typed before"); await p.click("#mic"); r = await rec(p);
  await r.evaluate(x => x.emit([["home loan eli", false]])); await r.evaluate(x => x.stop()); await settle(p);
  ok("5 partial recognition is kept for review and does not submit", p.__posts.length === 0 && (await p.inputValue("#q")) === "home loan eli");

  // 6 recognition error keeps what was heard, explains, and does not submit
  p = await page(); await p.click("#mic"); r = await rec(p);
  await r.evaluate(x => { x.emit([["block my card", false]]); x.onerror({ error: "network" }); x.onend(); }); await settle(p);
  ok("6 recognition error does not submit", p.__posts.length === 0 && (await p.inputValue("#q")) === "block my card"
     && /stopped early/i.test(await p.textContent("#voice-note")));

  // 7 interrupted (user stops mid-utterance after a final segment + a partial)
  p = await page(); await p.click("#mic"); r = await rec(p);
  await r.evaluate(x => x.emit([["gold loan", true], [" interest ra", false]]));
  await p.click("#mic"); await settle(p);
  ok("7 interrupted recognition does not submit", p.__posts.length === 0 && (await p.inputValue("#q")) === "gold loan interest ra");

  // 13 regression (laptop test Dec 20): several words across results stay in the box after listening ends
  p = await page(); await p.click("#mic"); r = await rec(p);
  const continuous = await r.evaluate(x => x.continuous === true);
  await r.evaluate(x => { x.emit([["what is", false]]); x.emit([["what is", true], [" the fd rate", false]]);
                          x.emit([["what is", true], [" the fd rate for seniors", false]]); x.stop(); });
  await settle(p);
  ok("13 multi-word speech stays in the box and does not submit", continuous && p.__posts.length === 0
     && (await p.inputValue("#q")) === "what is the fd rate for seniors");

  // 14 regression (laptop test Dec 20): sending while still listening; late results/onend do not refill the box
  p = await page(); await p.click("#mic"); r = await rec(p);
  await r.evaluate(x => x.emit([["fd rates", false]]));
  await p.click("button[type=submit]"); await p.waitForTimeout(300);
  await r.evaluate(x => { x.emit([["fd rates", true]]); x.onend && x.onend(); }); await p.waitForTimeout(1500);
  ok("14 sent voice text is not put back in the box", p.__posts.length === 1 && (await p.inputValue("#q")) === "");

  // 8 repeated result events do not create duplicate messages
  p = await page(); await p.click("#mic"); r = await rec(p);
  await r.evaluate(x => { for (let i = 0; i < 5; i++) x.emit([["savings account", true]]); x.stop(); x.onend && x.onend(); });
  await settle(p);
  ok("8 repeated recognition events produce no messages", p.__posts.length === 0);
  await p.click("button[type=submit]"); await p.waitForTimeout(1500);
  ok("8b one Send after repeats sends exactly one message", p.__posts.length === 1);

  // 9 permission denied leaves text chat usable
  p = await page({ deny: true }); await p.click("#mic"); await settle(p);
  const note = await p.textContent("#voice-note");
  await p.fill("#q", "fd rates"); await p.click("button[type=submit]"); await p.waitForTimeout(1500);
  ok("9 permission denial explains and text chat still works", /not allowed/i.test(note) && p.__posts.length === 1);

  // 10 unsupported browser
  p = await page({ noSR: true });
  const disabled = await p.$eval("#mic", b => b.disabled);
  await p.fill("#q", "fd rates"); await p.click("button[type=submit]"); await p.waitForTimeout(1500);
  ok("10 unsupported browser: mic disabled, text chat works", disabled && p.__posts.length === 1);

  // 11, 12 manual typing; session and ordering
  p = await page();
  await p.fill("#q", "What is AU fixed deposit?"); await p.press("#q", "Enter"); await p.waitForTimeout(2500);
  await p.fill("#q", "What about senior citizens?"); await p.press("#q", "Enter"); await p.waitForTimeout(2500);
  const users = await p.$$eval(".msg.user", ns => ns.map(n => n.textContent));
  ok("11 manual typing and sending still work", p.__posts.length === 2);
  ok("12 conversation order preserved", users.join("|") === "What is AU fixed deposit?|What about senior citizens?");

  await browser.close();
  let fail = 0;
  for (const [n, v] of results) { console.log((v ? "PASS " : "FAIL ") + n); if (!v) fail++; }
  console.log(`${results.length - fail}/${results.length} passed (mocked SpeechRecognition; not real-microphone verification)`);
  process.exit(fail ? 1 : 0);
})();
