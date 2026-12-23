# Agent-browser preview: floating overlay → inline panel in the chat (2026-12-23)

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
Only **`titan-browser/files/bar.js`**, section 3 ("Live preview of the agent's browser"). No Odysseus patch, no change to
br_server.py / nginx / the launcher. The diff is this commit in the repo history.

Before (`shots/00-before-old-floating-button.png`): an "Agent browser" button fixed bottom-left that opened a
floating, draggable panel over the page.

After:
- An **"Agent browser" card inside the chat**, directly under the agent's **newest browser tool call**
  (`br_open`, `br_scroll`, `br_click`, ...) of the chat you have open. It moves down to each new browser call as the
  agent works. It uses Odysseus's own preview-card style (`.private-browser-preview`), so it looks native.
- Header: live dot (red while frames are changing), the URL of the shown tab (text only), fold `×` / `+`.
  Clicking the header folds/unfolds it; the choice is remembered (localStorage `titanBrFolded`).
- **"Browser" button on the message bar** (next to Auto / Effort; "● Browser" while the agent is browsing).
  In a chat without browser calls it shows/hides the card at the end of the chat; otherwise it unfolds the card
  and scrolls to it.
- Frames are fetched (same `/__overlay/browser/frame` as before) only while the card is on the page, unfolded and
  the tab is visible.
- Security: still view-only. The URL is never made clickable and the frame click does nothing (Odysseus's native
  card opens `data-browser-url` in your browser on click; the titan card doesn't set it, on purpose).

How a tool call is recognised: the tool name Odysseus shows for MCP tools, `mcp__<server-id>__br_*`
(regex `(?:^|__)br_[a-z_]+$` on `.agent-thread-tool`).

## How it was tested: a real end-to-end agent turn in the dev Odysseus
- `tools/stub_model.py`: a scripted OpenAI-compatible "model" (TEST ONLY), run in the GPU workbench (h3img image)
  on gpu:8000 = `http://127.0.0.1:8092/v1` for the dev Odysseus. For each user message it calls `br_open <first URL
  in the message>`, then `br_scroll`, then answers. Everything else is real: the dev Odysseus agent loop, the
  real `browser` MCP server (http://127.0.0.1:8098/mcp → br_server in dev-browser), real Chromium, real
  screencast frames from the page.
- Setup commands + output: `setup_dev.txt` (endpoint "stub (cc test)" added, MCP server `browser` connected with
  10 tools). Stub request log: `stub_model_log.txt`.
- Driven through the UI with agent-browser at http://127.0.0.2:7101 (your origin; see notes below): new chat →
  Agent → "Open https://www.iana.org/help/example-domains in your browser and scroll down." → Enter.

## Results (all PASS)
| check | evidence |
|---|---|
| card appears under `br_open` while it is running | `live_run_states.txt` i=2, `shots/01-live-start-under-br_open.png` |
| card moves under `br_scroll` when that call starts | `live_run_states.txt` i=3 |
| real frames + URL, red live dot, "● Browser" while frames change | i=4–5, `shots/02-live-frames-red-dot.png` |
| settles (grey dot) after the turn | i=6–14, `shots/03-done.png` |
| reload: card rebuilt under the tool call from history | `behaviour_checks.txt` #1, `shots/04-after-reload.png` |
| fold / unfold; fold remembered after reload; no frames fetched while folded | #2–4, `shots/05-folded.png` |
| clicking the frame opens nothing (tab count 1 → 1) | #5 |
| old floating button / fixed panel gone | `oldFloatingButton:false, fixedPanels:0` in #1–5 |
| new chat without browser calls: no card; "Browser" shows it at the end of the chat, again hides it | #6–8, `shots/06-browser-button-in-chat-without-calls.png` |
| back in the test chat: card under the tool call again | #9 |
| phone width (420 px): fits, no horizontal scroll | `shots/07-narrow-420px.png` |

## Known limits / not verified
- **Which chat a frame belongs to:** the preview shows whatever tab the agent's browser shows last (br_server's
  `/state` has no chat id; it's baked into the browser image, so not changeable in dev). Seen in the test: for
  ~1 s at the start of a new chat's first `br_open`, the card still showed the previous chat's last frame
  (`live_run_states.txt` i=2–3, status `https://example.com/`). Same behaviour as the old floating panel. A fix would be a
  small br_server change (add the active tab's chat id to `/state`); that needs your review + an image rebuild.
- Not tested with the real GLM/Qwen model (stub only), nor with the approval gate cards (`br_click`/`br_type`), nor in
  Firefox. Only checked in Chromium (agent-browser).
- The earlier attempt to build a test chat through `/api/session/{id}/inject_messages` didn't work:
  Odysseus drops `tool_events` from client-supplied metadata on purpose (approval-forgery guard). That is good, so the
  test uses a real agent turn instead.

## Notes for testing it yourself
- Test chat: **http://127.0.0.2:7101/#26cbb4b7-4ae4-4ff3-b709-79eef4015ef9** ("Agent browser test").
- While the stub runs in the workbench, any message with a URL in **Agent** mode with the model
  "stub (cc test) · stub-browser-agent" makes the agent open it and scroll, so you can watch the card live.
  Stop it: `devctl gpu-exec sh /work/evidence/2026-12-23-inline-browser-panel/tools/stop_stub.sh`.
- Side findings:
  - `devctl gpu-exec/gpu-bg` break on arguments that start with `-` (e.g. `python3 -I`, `pkill -f`):
    `cc_devctl` (line 22) passes them as `jq ... --args "$@"` without a `--`, so jq still reads them as its own
    options (`jq: Unknown option -I`). Fix: `--args -- "$@"`. Not changed by me (runs as you; your call).
  - In Chromium the `dev` hostname is forced to HTTPS (`.dev` is an HSTS-preloaded TLD), and the IP origin
    10.89.77.20 is refused by the dev origin check. So agent-browser has to map 127.0.0.2 → 10.89.77.20
    (`--host-resolver-rules`).
  - The plain `shot` helper (http://dev:7101) fails for the same reason.
