// Point 4 acceptance tests: guided journeys on the chat start screen.
// Runs against a live AskAU server (answers come from the real /v1/chat; extractive mode if no LLM key).
// Run: ASKAU_URL=http://localhost:8000 node tests/browser/journeys.test.js
const { chromium } = require("playwright");
const BASE = process.env.ASKAU_URL || "http://localhost:8000";

(async () => {
  const browser = await chromium.launch();
  const results = [];
  const ok = (name, cond) => results.push([name, !!cond]);
  async function page(opts = {}) {
    const ctx = await browser.newContext(opts.viewport ? { viewport: opts.viewport } : {});
    const p = await ctx.newPage();
    p.__posts = [];
    p.on("request", r => { if (r.url().includes("/v1/chat") && r.method() === "POST") p.__posts.push(JSON.parse(r.postData())); });
    if (opts.noConfig) await p.route("**/journeys.js", r => r.fulfill({ status: 404, body: "" }));
    if (opts.badConfig) await p.route("**/journeys.js", r => r.fulfill({ contentType: "application/javascript",
      body: "window.ASKAU_JOURNEYS={journeys:[{id:'x',title:{en:'Broken'},steps:[{id:'a',prompt:{en:'?'},options:[{label:{en:'dead end'},next:'nope'}]}]}]};" }));
    await p.goto(BASE + "/chat.html" + (opts.qs || ""));
    await p.waitForSelector("#q");
    return p;
  }
  const answer = async p => { await p.waitForSelector(".msg.bot .badge", { timeout: 30000 }); return p; };

  // 1 all journeys visible
  let p = await page();
  const cards = await p.$$eval(".jcard", n => n.map(x => x.dataset.journey));
  ok("1 four journeys on start screen", JSON.stringify(cards) === JSON.stringify(["open-account", "fixed-deposits", "loans", "banking-help"]));
  ok("9 suggestion chips still shown", (await p.$$(".chips .chip")).length >= 4);

  // 2-6 start, options, back, terminal question, reaches /v1/chat; keyboard only
  await p.focus('.jcard[data-journey="fixed-deposits"]'); await p.keyboard.press("Enter");
  let opts = await p.$$eval(".journey .chip", n => n.map(x => x.textContent));
  ok("2,3 FD journey starts with step-1 options", JSON.stringify(opts) === JSON.stringify(["Regular customer", "Senior citizen", "NRI"]));
  ok("8a focus moves to first option", await p.evaluate(() => document.activeElement.textContent === "Regular customer"));
  await p.click(".journey .chip:text-is(\"Senior citizen\")");
  opts = await p.$$eval(".journey .chip", n => n.map(x => x.textContent));
  ok("3 step-2 options", opts.includes("Interest rates") && opts.includes("Premature withdrawal"));
  await p.click(".jnav >> text=Back");
  opts = await p.$$eval(".journey .chip", n => n.map(x => x.textContent));
  ok("4 back returns to step 1", opts[0] === "Regular customer");
  await p.click(".journey .chip:text-is(\"Senior citizen\")"); await p.click(".journey .chip:text-is(\"Interest rates\")");
  await answer(p);
  ok("5,6 standalone question sent to /v1/chat", p.__posts.length === 1 &&
     p.__posts[0].message === "What are the interest rates for a fixed deposit for senior citizens at AU Small Finance Bank?" && !!p.__posts[0].request_id);
  const status = await p.$eval(".msg.bot .badge", n => n.textContent);
  const nsrc = (await p.$$(".sources details")).length;
  ok("7 normal answer with sources", nsrc > 0);
  ok("journey panel closed after submit", (await p.$$(".journey")).length === 0);

  // 10 follow-up chips still work + session reused
  const fu = await p.$$(".chips .chip");
  if (fu.length) { await fu[fu.length - 1].click(); await p.waitForTimeout(300); await p.waitForFunction(() => !document.querySelector(".typing"), null, { timeout: 30000 }); }
  ok("10 follow-up / session reused", p.__posts.length < 2 || (p.__posts[1].session_id && p.__posts[1].session_id.length > 0));

  // 8 exit mid-journey and free typing at any point
  p = await page();
  await p.click('.jcard[data-journey="loans"]'); await p.click(".journey .chip:text-is(\"Home loan\")");
  await p.click(".jnav >> text=Exit guided help");
  ok("8 exit closes journey and says so", (await p.$$(".journey")).length === 0 && (await p.textContent("#log")).includes("Guided help closed"));
  await p.click('.jcard[data-journey="open-account"]');
  await p.fill("#q", "Does AU offer locker facility?"); await p.press("#q", "Enter");
  await answer(p);
  ok("8 typing during a journey exits it and sends typed text", (await p.$$(".journey")).length === 0 && p.__posts[0].message === "Does AU offer locker facility?");

  // terminal option on step 1 + nested step
  p = await page();
  await p.click('.jcard[data-journey="banking-help"]'); await p.click(".journey .chip:text-is(\"Cards\")"); await p.click(".journey .chip:text-is(\"Card fees and charges\")");
  await answer(p);
  ok("nested step builds its question", p.__posts[0].message === "What are the fees and charges for AU debit and credit cards?");

  // 11 language respected (Hindi + Hinglish)
  p = await page({ qs: "?lang=hi" });
  const hiTitle = await p.$eval('.jcard[data-journey="loans"] b', n => n.textContent);
  await p.click('.jcard[data-journey="loans"]'); await p.click(".journey .chip:text-is(\"होम लोन\")"); await p.click(".journey .chip:text-is(\"ज़रूरी दस्तावेज़\")");
  await answer(p);
  ok("11 Hindi journey text and Hindi question", hiTitle.includes("लोन को समझें") && p.__posts[0].message === "AU Small Finance Bank से होम लोन के लिए कौन से दस्तावेज़ चाहिए?");
  p = await page();
  await p.selectOption("#lang", "hinglish");
  ok("11 language switch relabels journeys", (await p.$eval('.jcard[data-journey="open-account"] b', n => n.textContent)).includes("Bank account kholna"));

  // 12 mobile 360px: no horizontal overflow
  p = await page({ viewport: { width: 360, height: 740 } });
  await p.click('.jcard[data-journey="open-account"]');
  ok("12 360px no horizontal scroll", await p.evaluate(() => document.documentElement.scrollWidth <= 360 && document.getElementById("log").scrollWidth <= document.getElementById("log").clientWidth));
  await p.screenshot({ path: process.env.SHOT || "/tmp/journey-360.png" });

  // 13 missing or invalid config: chat still works with simple chips
  p = await page({ noConfig: true });
  ok("13 missing journeys.js falls back to chips", (await p.$$(".jcard")).length === 0 && (await p.$$(".chips .chip")).length >= 5);
  p = await page({ badConfig: true });
  ok("13 invalid journey is skipped", (await p.$$(".jcard")).length === 0 && (await p.$$(".chips .chip")).length >= 5);
  await p.fill("#q", "FD interest rates"); await p.press("#q", "Enter"); await answer(p);
  ok("13 chat still answers", p.__posts.length === 1);

  await browser.close();
  results.forEach(([n, c]) => console.log((c ? "PASS " : "FAIL ") + n));
  const passed = results.filter(r => r[1]).length;
  console.log(`${passed}/${results.length} passed (answers from the live server; status of FD answer: ${status})`);
  process.exit(passed === results.length ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
