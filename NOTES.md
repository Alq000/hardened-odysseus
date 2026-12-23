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
- agent-browser: use http://10.89.77.20:7101 (http://dev:7101 gives ERR_SSL_PROTOCOL_ERROR in it). `shot` failed too.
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
