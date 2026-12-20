/*! AskAU one-line loader. <script src="https://YOUR-ASKAU-HOST/widget.js" data-site-id="your-site" data-color="#6d2077"
 *  data-position="right" data-title="AskAU" data-lang="en" defer></script>  (built from packages/askau-widget/src/launcher.js) */
(function () {
  "use strict";
  var s = document.currentScript;
  if (!s || window.__askau) return;
  window.__askau = true;
/*! @askau/widget: AskAU launcher (framework-agnostic). The chat UI runs in an isolated iframe served by your AskAU
 * server; this file only creates the launcher button and the iframe. No credentials are used or accepted. */
const DEFAULTS = { color: "#6d2077", position: "right", title: "AskAU", lang: "en", siteId: "" };
const LANGS = ["en", "hi", "hinglish"];

function clean(opts) {
  const o = Object.assign({}, DEFAULTS, opts || {});
  if (!o.apiBaseUrl) throw new Error("AskAU: apiBaseUrl is required");
  let base;
  try { base = new URL(o.apiBaseUrl, typeof location !== "undefined" ? location.href : undefined); } catch (e) { throw new Error("AskAU: apiBaseUrl is not a valid URL"); }
  if (!/^https?:$/.test(base.protocol)) throw new Error("AskAU: apiBaseUrl must be http(s)");
  return {
    api: base.origin + base.pathname.replace(/\/$/, ""),
    color: /^#[0-9a-fA-F]{3,8}$/.test(o.color) ? o.color : DEFAULTS.color,
    position: o.position === "left" ? "left" : "right",
    title: String(o.title || DEFAULTS.title).slice(0, 40),
    lang: LANGS.indexOf(o.lang) >= 0 ? o.lang : "en",
    siteId: String(o.siteId || "").replace(/[^\w.-]/g, "").slice(0, 64),
    container: o.container || null,
  };
}

/** Mounts the AskAU launcher. Returns a handle with open(), close(), toggle() and destroy(). */
function mountAskAU(options) {
  const c = clean(options);
  const root = c.container || document.body;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.setAttribute("aria-label", "Open " + c.title + " assistant");
  btn.setAttribute("aria-expanded", "false");
  btn.textContent = "\uD83D\uDCAC " + c.title;
  btn.style.cssText = "all:initial;position:fixed;bottom:20px;" + c.position + ":20px;z-index:2147483000;background:" + c.color +
    ";color:#fff;border-radius:28px;padding:12px 18px;font:600 15px system-ui,sans-serif;box-shadow:0 6px 20px rgba(0,0,0,.25);cursor:pointer";
  let frame = null;
  const isOpen = () => !!frame && frame.style.display !== "none";
  function render() {
    btn.setAttribute("aria-expanded", String(isOpen()));
    btn.textContent = isOpen() ? "\u2715 Close" : "\uD83D\uDCAC " + c.title;
  }
  function open() {
    if (!frame) {
      frame = document.createElement("iframe");
      const qs = new URLSearchParams({ api: c.api, color: c.color, title: c.title, lang: c.lang });
      if (c.siteId) qs.set("site", c.siteId);
      frame.src = c.api + "/chat.html?" + qs.toString();
      frame.title = c.title + " chat";
      frame.setAttribute("allow", "microphone");
      frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-popups allow-forms");
      frame.style.cssText = "position:fixed;bottom:84px;" + c.position + ":20px;z-index:2147483000;width:380px;height:600px;" +
        "max-width:calc(100vw - 24px);max-height:calc(100vh - 110px);border:none;border-radius:16px;box-shadow:0 10px 40px rgba(0,0,0,.3);background:#fff";
      root.appendChild(frame);
    } else frame.style.display = "block";
    render();
  }
  function close() { if (frame) frame.style.display = "none"; render(); }
  function toggle() { isOpen() ? close() : open(); }
  function onKey(e) { if (e.key === "Escape" && isOpen()) close(); }
  btn.addEventListener("click", toggle);
  document.addEventListener("keydown", onKey);
  root.appendChild(btn);
  return {
    open, close, toggle,
    destroy() { document.removeEventListener("keydown", onKey); btn.remove(); if (frame) frame.remove(); frame = null; },
  };
}

/** <askau-widget api-base-url="https://your-askau-host" site-id="..." color="#6d2077" position="right"
 *               title="AskAU" lang="en"></askau-widget> */
class AskAUWidget extends (typeof HTMLElement !== "undefined" ? HTMLElement : class {}) {
  static get observedAttributes() { return ["api-base-url", "site-id", "color", "position", "title", "lang"]; }
  connectedCallback() { this._mount(); }
  disconnectedCallback() { if (this._h) this._h.destroy(); this._h = null; }
  attributeChangedCallback() { if (this._h) { this._h.destroy(); this._h = null; this._mount(); } }
  _mount() {
    if (this._h || !this.isConnected) return;
    try {
      this._h = mountAskAU({ apiBaseUrl: this.getAttribute("api-base-url"), siteId: this.getAttribute("site-id"),
        color: this.getAttribute("color") || undefined, position: this.getAttribute("position") || undefined,
        title: this.getAttribute("title") || undefined, lang: this.getAttribute("lang") || undefined });
    } catch (e) { if (typeof console !== "undefined") console.warn(String(e && e.message || e)); }
  }
  open() { this._h && this._h.open(); }
  close() { this._h && this._h.close(); }
}

function defineAskAUWidget(tag = "askau-widget") {
  if (typeof customElements !== "undefined" && !customElements.get(tag)) customElements.define(tag, AskAUWidget);
}
defineAskAUWidget();

  function start() {
    try {
      mountAskAU({ apiBaseUrl: s.getAttribute("data-api") || new URL(s.src).origin, siteId: s.getAttribute("data-site-id") || "",
        color: s.getAttribute("data-color") || undefined, position: s.getAttribute("data-position") || undefined,
        title: s.getAttribute("data-title") || undefined, lang: s.getAttribute("data-lang") || undefined });
    } catch (e) { if (window.console) console.warn(String(e && e.message || e)); }
  }
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", start) : start();
})();
