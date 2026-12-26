# Notes

## 2026-12-23 — Inline agent-browser panel (IN PROGRESS, nothing changed yet)
Task: move the agent-browser preview (bar.js section 4: floating button bottom-left + floating panel) into the chat
as an inline panel; screenshots in /work/evidence/2026-12-23-inline-browser-panel/.
Findings:
- Frames: nginx /__overlay/browser/{frame,state} -> view.sock in br_server.py. /state = {url,tabs,seq}, NO chat id.
  br_server.py is baked into the browser image -> not live in dev; so do it all in bar.js, no Odysseus patch.
- Odysseus tool nodes: #chat-history > .agent-thread > .agent-thread-node > .agent-thread-header
  (.agent-thread-tool text = raw tool name for MCP tools, e.g. mcp__<server>__br_open) + .agent-thread-content
  (display:none unless node.open). Re-rendered via innerHTML on tool_output -> re-place with a MutationObserver.
- Odysseus has a native .private-browser-preview card (03-agent-chat.css ~1770) with delegated fold/header
  handlers in chat.js ~8185. Reuse the classes. Do NOT set data-browser-url (its frame click opens the agent's
  URL in the user's own browser).
Plan: one persistent panel placed as a sibling AFTER .agent-thread-content of the newest br_* node in the current
chat (visible even when the node is collapsed); a "Browser" pill in .chat-input-right shows it at the end of
#chat-history when the chat has no br_* call; poll frames only while attached+unfolded+visible; img without the
native 1.1 scale; a bit taller max-height.
Testing:
- agent-browser: use /work/tools/ab (wrapper: --host-resolver-rules MAP 127.0.0.2 -> 10.89.77.20) with origin http://127.0.0.2:7101 . NOT http://dev:7101 (.dev is HSTS-preloaded -> forced HTTPS) and NOT http://10.89.77.20:7101 (host check -> 403 on all static files, app never boots). `shot` fails for the same reasons.
- dev app CANNOT reach the sandbox (10.89.77.10:8000 timed out), so the stub model must run in the GPU workbench
  (gpu:8000 = 127.0.0.1:8092/v1 for Odysseus). Stub: evidence/.../tools/stub_model.py (scripted br_open -> br_scroll
  -> answer). Also register MCP server 'browser' = http://127.0.0.1:8098/mcp in dev (none registered yet).
- History-render path testable without a model: POST /api/session + /api/session/{sid}/inject_messages with
  metadata.tool_events.

### 2026-12-23 (later) — DONE: inline agent-browser panel
- bar.js section 4 rewritten; evidence + full write-up: /work/evidence/2026-12-23-inline-browser-panel/README.md
- E2E test setup that works: stub model (evidence/.../tools/stub_model.py) in the GPU workbench (h3img) via
  `devctl gpu-bg stub python3 /work/.../stub_model.py 8000` (NO dash options: devctl/jq bug); dev endpoint
  "stub (cc test)" = http://127.0.0.1:8092/v1; dev MCP server "browser" = http://127.0.0.1:8098/mcp (id 4d841633).
- agent-browser on the user's origin: AGENT_BROWSER_ARGS="--host-resolver-rules=MAP 127.0.0.2 10.89.77.20",
  AGENT_BROWSER_PROXY_BYPASS=127.0.0.2,... then open http://127.0.0.2:7101 (wrapper was /tmp/ab).
  http://dev:7101 = HTTPS-forced in Chromium (.dev HSTS); 10.89.77.20 origin = 403 on module JS.
- Open idea: br_server /state could include the active tab's chat id so the card only shows this chat's frames.

### 2026-12-23 — GitHub repo
- The public tree is built by a local export script (/work/repo-tools, not committed) into /work/repo and pushed to
  the user's private GitHub repo: two commits (as-installed import, then the inline browser panel).
- Not published: glm53 and a dev-sandbox helper. The published `install` skips glm53 when it's missing.

## 2026-12-24 — Agent quality/efficiency project, PHASE 1 (measure)
Goal and phases: best agent on Odysseus for our models (glm53, qwen4), decided by measurement. Report at each phase.
- Eval set: /work/evals (tasks/tasks.toml, 46 tasks; harness/run.py drives the dev Odysseus API like the UI,
  harness/proxy.py logs every model call in the GPU workbench, report.py, profile.py). One command: ./serve.sh M; ./run.sh M.
- Dev setup for evals: endpoint "eval vLLM (proxy)" = http://127.0.0.1:8092/v1 (workbench :8000 = proxy -> vLLM :8001);
  MCP servers browser (4d841633) + workspace (1019bff9). Mail isn't available in dev (no config) -> no mail tasks.
- devctl gpu-exec/gpu-bg: no arguments starting with '-' (jq bug) -> wrap commands in a script under /work.
- qwen4 in the workbench: vLLM auto max-model-len = 88,704 (user's notes say ~146K on titan; not investigated yet).
- First findings (qwen4): ~14K prompt tokens per call, ~70% of it tool schemas (37 tools); Odysseus's `think:false`
  is ignored by vLLM (qwen4 thinks at its default); prior reasoning isn't sent back although the card says
  preserve_thinking.
- Prefix cache (qwen4, measured): CORRECTED - the "0 hits on the first call" was a smoke-run artifact. In the
  baseline the first call of a chat gets 10,560 hits; all hits are multiples of 2,112 tokens (the hybrid model's
  cache block), so up to 2,111 tokens are recomputed per call even with a perfect prefix. Controlled test
  (same system+tools, different tails): 10,560 hits on each request. Within a task 81/89 calls keep the prefix;
  6 breaks are the TOOL LIST changing mid-task (a tool added/removed before web_search), 2 are injected
  self-check text; ~88.6K tokens recomputed in total. The date/time line sits in the latest user message
  (refreshed each turn), so it doesn't break the shared system+tools prefix.
- Ceiling: the first-round tasks nearly all pass on qwen4 -> added 5 lookup-only research tasks + 8 hard tasks.

## 2026-12-24 — Mail: Gmail + Outlook/Microsoft 365 accounts (patch 30)
- Gmail already works upstream with an App Password (2-Step Verification required); nothing changed there.
- New: "Connect with Microsoft" (patch 30 in odysseus-patches.py): OAuth2 code + PKCE (verifier in an encrypted
  HttpOnly cookie bound to the signed state nonce), XOAUTH2 for IMAP/SMTP, rotated refresh tokens kept, identity
  must match the configured mailbox. Needs an Entra app registration -> MS_OAUTH_CLIENT_ID in
  ~/.config/odysseus/mail-oauth.env (launcher: chmod 600, MS_OAUTH_*/GOOGLE_OAUTH_* keys only, --env-file).
- Tested with mocks (13 new tests, 496 mail tests pass; 2 pre-existing playwright failures). NOT tested against
  real Microsoft (no network/app id from the sandbox). University tenants may need admin consent.
- Evidence: /work/evidence/2026-12-24-mail-microsoft-oauth/
- Correction: odysseus-patches.py does have patch 29 (search-query gluing off); an earlier note said only 22.
- Eval runner bug fixed: Odysseus caches an endpoint's model list, so after switching models the runner sent the
  old model name (every task 404 in 0.4 s). run.py now refreshes the list and uses what the server serves.

## 2026-12-24 — QUEUED (needs the GPUs to itself, run only after the glm53 baseline): elastic model residency
User task: idle model frees VRAM+RAM (files stay in page cache), fast wake. Measure cold/warm start phases,
vLLM sleep L1/L2 + wake + reload_weights with real settings, wake with 0/20/50% of files evicted (fadvise
DONTNEED), VRAM left asleep; RAM ceiling setting (container memory limit); auto-sleep after N idle min +
auto-wake (check streaming + approval gate); dev endpoints reachable only by the launcher (test proving it).
Prep findings (read-only):
- Both models are reached through ONE socat socket (glm53.sock -> :8000) used by Odysseus (bridge :8091) and
  cc-llm. VLLM_SERVER_DEV_MODE would expose /sleep, /wake_up, /collective_rpc... to all of them ->
  plan: replace that socat with a small path-allowlist proxy (also the natural place for the idle timer and
  hold-request-while-waking), plus a separate launcher-only control socket.
- glm53 image vLLM 0.1.dev20073 has entrypoints/serve/dev/sleep. Open questions to measure: glm53 keeps its
  experts in ~110 GiB pinned host memory (UVA CPU offload) - sleep may not release that; EXL3 + reload_weights
  may be unsupported. qwen4 pins a ~20.5 GB n-gram table per GPU worker.
- GPU stats log (since 2026-12-24 01:16): /work/gpu-logs/gpustats.csv, every 5 s per GPU (1/min before 01:2x) (power, clocks, temp,
  throttle reasons). Started with `devctl gpu-bg gpustats sh /work/evals/servers/gpustats.sh`; it runs inside the
  workbench, so restart it after every gpu-start. Power limit is stock 350 W; thermal slowdown seen on both GPUs
  under glm53 (GPU1 83-87 C, GPU0 SM clock down to 1680 MHz in one sample).

## 2026-12-24 — Feature work while the glm53 baseline runs (nothing touching the dev server's Python)
- Themes (patch 31, static JS only): 30 fps cap, pause hidden/unfocused 3 s, cached CSS reads, refresh-rate
  independent speed. Applied to dev; NOT yet measured in a browser (waits for the benchmark: browser load = CPU).
- Feature A (Python in chat), part 1 done in titan-browser (not live in dev; needs promote):
  ws_pykernel.py (new, installed next to ws_mcp.py) = notebook-style kernel inside each chat's container:
  state kept between ws_run_python calls (fresh=true resets), last value shown (DataFrame -> structured table,
  never HTML), matplotlib figures saved to /work/outputs/ and returned as PNG image content. Timeout/crash kills
  the kernel and says the state was reset. ws_mcp reads figures only as regular non-symlink PNGs inside the chat's
  own folder (O_NOFOLLOW + /proc/self/fd check). Also fixed inside(): "/work/x" no longer becomes /work/work/x.
  Tests: titan-browser/tests/test_ws_python.py (10 pass) with tests/fake_podman.py (no containers here).
  Limits: state lives until the container's 15-min idle stop; output of child processes (os.system) isn't
  captured; ws-base Python packages now pinned with hashes (ws-base-requirements.txt, install ok in a clean venv); the python:3.14-slim base image is still a tag, not a digest (needs the digest from titan).
- Feature A part 2 (needs Odysseus backend -> after the benchmark): all figures inline + persistent (store as
  generated images, not data: URLs), tables rendered from "[table]" blocks with textContent, download links for
  /work/outputs files via an owner-checked Odysseus route.

## 2026-12-24 (cont.) — more work during the glm53 baseline (all staged or titan-only; nothing reloads the dev server)
- Status export (titan-browser): odysseus_status.py writes $XDG_RUNTIME_DIR/odysseus/status.json (atomic, only on
  change) + status.sock (push stream). Covers the model slot (state, tok/s, KV, prefix hits), Odysseus health, the
  agent browser (which br_* tool runs), the gate's pending approvals, h3img job stage (render i/n), GPUs via NVML,
  RAM. Schema doc + polybar example. 0.23% of one core, 25 MB. Per-chat states need Odysseus patch 32 (queued).
  Evidence: evidence/2026-12-24-status-export.
- Patch 33 (staged): all images of a tool result shown (Python figures open, numbered, with download links).
- Patch 34 + ws_show_file (staged): the model can open a workspace PDF/text file in the side panel; the marker is
  bound to the chat's own workspace and re-checked in Odysseus. Evidence: evidence/2026-12-24-show-file.
- Patch 35 (staged): artifacts. Model HTML/JS runs in static/titan-artifact.html inside sandbox="allow-scripts"
  (opaque origin) with its own CSP (connect-src 'none', no CDNs, no forms). SECURITY: upstream's Run on ```html
  opened model HTML in a same-origin about:blank popup; patch 35 replaces it. Probe page for the browser test:
  evidence/2026-12-24-artifacts/probe.html.
- Feature D launcher part: phone access over WireGuard only (second nginx server on the WG address, allow-listed
  peers, deny all, login required also for titan's /__overlay/* endpoints via auth_request), phone-help and
  phone-check commands. Evidence: evidence/2026-12-24-phone-wireguard.
- Residency part 1: llm_gate.py = path-allowlist proxy for the model socket (dev endpoints blocked, one request per
  connection - no smuggling), launcher-only control socket, auto-sleep/wake-on-request. 23 tests. Measurement kit
  in evals/residency (needs the GPUs alone). Startup split from existing logs: about half is engine init/warmup.
- Native budget forcing found: the images' vLLM supports `thinking_token_budget` (needs --reasoning-config).
- Answer-style task (new): answer-fit set (40 everyday questions, rubric, length-controlled judge, rating sheet),
  adaptive-thinking classifier (staged, deterministic, ~26 us), style prompt draft.
- Efficiency data: tool results are small (browser pages ~5K chars), 0 malformed tool calls; the big cost is tool
  schemas (~9.5K tokens per call; titan's own media tool descriptions ~3.5K of that).
- Eval reports now include GPU power/clock/throttle per task and warn when two runs ran under different conditions.
- Mistake noted: running the launcher script for its help text executed its setup (empty dirs in the sandbox
  home, removed). Launcher parts are now tested by extracting functions with sed.
