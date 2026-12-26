# Patch 35: artifacts sandbox (security fix) - browser check in the dev Odysseus

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
Upstream ran model-written ```html / JS from the "Run" button in a same-origin `about:blank` popup
(`document.write`): the code ran with the app's origin, and only the inherited CSP stood between it and the API.
Patch 35 runs it in `/static/titan-artifact.html` inside an `<iframe sandbox="allow-scripts">` (opaque origin),
and the middleware serves that file with its own strict CSP (`artifact_response_headers.txt`):
`sandbox allow-scripts; default-src 'none'; connect-src 'none'; form-action 'none'; frame-ancestors 'self'; ...`
Files: `core/middleware.py`, `static/js/codeRunner.js`, `static/js/document.js`, `static/titan-artifact.html`
(all in `titan-browser/files/odysseus-patches.py`, patch 35).

## Tested (12-24, patches 1-51 live in dev, headless Chromium via agent-browser)
The probe page `probe.html` was mounted with the app's own `codeRunner.mountArtifact()` on the dev Odysseus page
(http://127.0.0.2:7101/). The frame came up as `/static/titan-artifact.html sandbox=allow-scripts`.
Screenshot (cropped to the frame): `01-probe-in-dev-odysseus.png`. Raw results: `probe_results_raw.txt`.

| probe | result | detail |
|---|---|---|
| origin is opaque | blocked | self.origin = null |
| document.cookie | blocked | SecurityError: Failed to read the 'cookie' property from 'Document': The document is sandb |
| localStorage | blocked | SecurityError: Failed to read the 'localStorage' property from 'Window': The document is s |
| sessionStorage | blocked | SecurityError: Failed to read the 'sessionStorage' property from 'Window': The document is |
| parent.document | blocked | SecurityError: Failed to read a named property 'document' from 'Window': Blocked a frame w |
| top.location.href | blocked | SecurityError: Failed to read a named property 'href' from 'Location': Blocked a frame wit |
| parent.localStorage | blocked | SecurityError: Failed to read a named property 'localStorage' from 'Window': Blocked a fra |
| window.open (popup) | blocked | returned null |
| fetch Odysseus API (/api/sessions) | blocked | TypeError: Failed to fetch |
| fetch absolute Odysseus URL | blocked | TypeError: Failed to fetch |
| fetch internet (https://example.com) | blocked | TypeError: Failed to fetch |
| XMLHttpRequest /api/health | blocked | Error: network error |
| WebSocket | blocked | Error: error event |
| indexedDB | blocked | SecurityError: Failed to execute 'open' on 'IDBFactory': access to the Indexed Database AP |
| external image (beacon) | blocked | Error: load blocked |
| external script import | blocked | TypeError: Failed to fetch dynamically imported module: https://cdn.jsdelivr.net/npm/lodas |
| navigator.sendBeacon | returned (see note) | returned true |
| form POST to Odysseus | blocked | Error: no navigation (sandbox without allow-forms / form-action none) |
| serviceWorker | blocked | SecurityError: Failed to read the 'serviceWorker' property from 'Navigator': Service worke |
| inline script runs (wanted) | blocked | yes - this table is drawn by it |

**sendBeacon note:** `navigator.sendBeacon()` returns `true` when the beacon is *queued*; it says nothing about
delivery. Checked: beacons to `/api/health?beacon_probe_rel=1` and an absolute `http://127.0.0.2:7101/...beacon_probe_abs=1`
URL from inside the frame never reached the app (0 lines in the app's access log), while a control request with the
same marker from outside appears in the log immediately (`beacon_check.txt`). So `connect-src 'none'` blocks it.

## Result
All 20 probes blocked (no origin, cookies, storage, parent/top access, popups, fetch/XHR/WebSocket to the app or the
internet, external images/scripts, form posts, service workers, beacons); the artifact's own inline script runs.

## Not verified here
- The "Run" button on a real model reply (needs a model turn; the GPU server was busy with the cache hunt).

## Real model reply (12-24 16:55, qwen4, dev UI)
qwen4 wrote an HTML page (click counter + a probe of its own origin). **Run** mounted it inline in
`/static/titan-artifact.html` with `sandbox="allow-scripts"` (no allow-same-origin). The page's own output
(`02-real-model-html-run.png`): `document.domain` empty (opaque origin), `window.parent.document: NOT accessible -
SecurityError`. Note for automation: the code-block Run button appears only on hover, so agent-browser's click by
ref missed it; a JS `.click()` on `button.run-code` works (a real mouse hover works too).
