// Builds the npm dist and the hosted one-line loader (web/widget.js) from the same source, and reports sizes.
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "src/launcher.js"), "utf8");
mkdirSync(join(here, "dist"), { recursive: true });
writeFileSync(join(here, "dist/askau-widget.esm.js"), src);
// Hosted loader: same code as an IIFE that reads data-* attributes from its own <script> tag.
const body = src.replace(/^export (function|class) /gm, "$1 ").replace(/^export function /gm, "function ");
const loader = `/*! AskAU one-line loader. <script src="https://YOUR-ASKAU-HOST/widget.js" data-site-id="your-site" data-color="#6d2077"
 *  data-position="right" data-title="AskAU" data-lang="en" defer></script>  (built from packages/askau-widget/src/launcher.js) */
(function () {
  "use strict";
  var s = document.currentScript;
  if (!s || window.__askau) return;
  window.__askau = true;
${body}
  function start() {
    try {
      mountAskAU({ apiBaseUrl: s.getAttribute("data-api") || new URL(s.src).origin, siteId: s.getAttribute("data-site-id") || "",
        color: s.getAttribute("data-color") || undefined, position: s.getAttribute("data-position") || undefined,
        title: s.getAttribute("data-title") || undefined, lang: s.getAttribute("data-lang") || undefined });
    } catch (e) { if (window.console) console.warn(String(e && e.message || e)); }
  }
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", start) : start();
})();
`;
writeFileSync(join(here, "../../web/widget.js"), loader);
const size = (b) => `${b.length} B raw, ${gzipSync(b).length} B gzip`;
console.log("dist/askau-widget.esm.js:", size(Buffer.from(src)));
console.log("web/widget.js (hosted loader):", size(Buffer.from(loader)));
