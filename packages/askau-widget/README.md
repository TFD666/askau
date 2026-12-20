# @askau/widget

Framework-agnostic launcher for AskAU. It adds a launcher button and opens the AskAU chat in an isolated iframe
served by **your** AskAU server. It contains no backend code, model, index or credentials, and has no dependencies.

```bash
npm install @askau/widget     # not published yet: install from this folder with  npm install ./packages/askau-widget
```

**Web component (primary):**
```js
import "@askau/widget";
const w = document.createElement("askau-widget");
w.setAttribute("api-base-url", "https://your-askau-host");
w.setAttribute("site-id", "your-site");      // optional, informational only
document.body.appendChild(w);                 // removing the element removes the launcher and iframe
```
Attributes: `api-base-url` (required), `site-id`, `color` (hex), `position` (`left`|`right`), `title`, `lang` (`en`|`hi`|`hinglish`).
Methods: `open()`, `close()`.

**Function:**
```js
import { mountAskAU } from "@askau/widget";
const askau = mountAskAU({ apiBaseUrl: "https://your-askau-host", color: "#6d2077", position: "left" });
askau.open(); askau.destroy();
```

**One-line website embed** (same code, served by AskAU): `<script src="https://your-askau-host/widget.js" data-site-id="your-site" defer></script>`

The iframe origin is your AskAU server, so the chat needs no CORS entry; the API's CORS allowlist only matters for
sites calling the API directly. `site-id` is never treated as authorisation. Licence: not yet chosen (UNLICENSED,
`private: true` until the owner decides and publishes).

Sizes (unminified, measured by `npm run build`): see the build output; the launcher is separate from the chat app.
