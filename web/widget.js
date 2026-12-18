/*! AskAU embeddable widget. Usage:
 * <script src="https://YOUR-HOST/widget.js" data-api="https://YOUR-HOST" data-color="#6d2077"
 *         data-position="right" data-title="AskAU" data-lang="en" defer></script>
 * Loads nothing until opened (no impact on page load), runs inside a sandboxed iframe.
 */
(function () {
  "use strict";
  var s = document.currentScript;
  if (!s || window.__askau) return;
  window.__askau = true;
  var api = (s.getAttribute("data-api") || new URL(s.src).origin).replace(/\/$/, "");
  var color = s.getAttribute("data-color") || "#6d2077";
  if (!/^#[0-9a-fA-F]{3,8}$/.test(color)) color = "#6d2077";
  var side = s.getAttribute("data-position") === "left" ? "left" : "right";
  var title = (s.getAttribute("data-title") || "AskAU").slice(0, 40);
  var lang = s.getAttribute("data-lang") || "en";

  var btn = document.createElement("button");
  btn.type = "button";
  btn.setAttribute("aria-label", "Open " + title + " assistant");
  btn.setAttribute("aria-expanded", "false");
  btn.textContent = "💬 " + title;
  btn.style.cssText = "position:fixed;bottom:20px;" + side + ":20px;z-index:2147483000;background:" + color +
    ";color:#fff;border:none;border-radius:28px;padding:12px 18px;font:600 15px system-ui,sans-serif;" +
    "box-shadow:0 6px 20px rgba(0,0,0,.25);cursor:pointer";

  var frame = null;
  function open() {
    if (!frame) {
      frame = document.createElement("iframe");
      var qs = "api=" + encodeURIComponent(api) + "&color=" + encodeURIComponent(color) +
               "&title=" + encodeURIComponent(title) + "&lang=" + encodeURIComponent(lang);
      frame.src = api + "/chat.html?" + qs;
      frame.title = title + " chat";
      frame.setAttribute("allow", "microphone");
      frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-popups allow-forms");
      frame.style.cssText = "position:fixed;bottom:84px;" + side + ":20px;z-index:2147483000;width:380px;height:600px;" +
        "max-width:calc(100vw - 24px);max-height:calc(100vh - 110px);border:none;border-radius:16px;" +
        "box-shadow:0 10px 40px rgba(0,0,0,.3);background:#fff";
      document.body.appendChild(frame);
    } else {
      frame.style.display = frame.style.display === "none" ? "block" : "none";
    }
    var openNow = frame.style.display !== "none";
    btn.setAttribute("aria-expanded", String(openNow));
    btn.textContent = openNow ? "✕ Close" : "💬 " + title;
  }
  btn.addEventListener("click", open);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && frame && frame.style.display !== "none") open(); });
  (document.readyState === "loading") ? document.addEventListener("DOMContentLoaded", function () { document.body.appendChild(btn); })
                                      : document.body.appendChild(btn);
})();
