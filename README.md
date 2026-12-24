# Modified Odysseus (titan)

A self-hosted, locked-down setup of [Odysseus](https://github.com/odysseus-dev/odysseus), an agentic chat app.
It runs on one workstation ("titan": EPYC, 2× RTX 3090, Arch Linux, rootless Podman). On top of upstream it adds:

- **an agent browser** the model can drive (`br_*` tools): its own hardened Chromium container that can only
  reach the public internet. A live preview of it is shown inside the chat.
- **an approval gate**: clicks, typing, key presses and outgoing mail wait for your OK on a card
  (once / always in this chat / deny).
- **a sandboxed workspace per chat** (`ws_*` tools): one network-less container per chat for the agent's code.
- **an agent mailbox**, an image/video pipeline (ComfyUI-based `h3img`), local model launchers, and an overlay
  for the Odysseus page (effort control on the message bar, live model speed bar, the browser preview, the gate cards).
- **51 small, anchored patches to Odysseus itself**, applied to a pinned upstream commit before every image build.
- **`cc`**: a sandbox for Claude Code with its own *dev* Odysseus (same containers, empty data) where changes are
  made and tested before being reviewed and promoted onto the real instance.

## Layout

| path | what |
|---|---|
| `titan-browser/` | the package: `install` plus `files/`. Launchers (`odysseus`, `h3img`, `qwen4`, `cc`), the overlay (`bar.js`), the agent browser (`br_server.py`, `br_proxy.py`, `browser.Containerfile`), gate (`gate.py`), workspace runner (`ws_mcp.py`), mailbox (`mail_mcp.py`), image/video pipeline (`h3img*.py`, `h3vid*.py`, `titan_nodes/`), Claude Code sandbox (`cc*`), **`odysseus-patches.py`** (the patches to Odysseus) |
| `odysseus/` | snapshot of the **patched** Odysseus source: upstream commit `9d0d3720f4ca181d87bef94da826d730acc6d483` (2026-10-25) with `odysseus-patches.py` applied, including the new `src/titan_*.py` modules and their tests. Upstream's git history is not included |
| `evidence/` | one folder per finished change: what was changed and tested, the commands and real output, screenshots |
| `NOTES.md` | running work notes (what was tried, what worked, open problems) |

To see exactly what titan changes in Odysseus, read `titan-browser/files/odysseus-patches.py` (each patch is
described at the top), or compare `odysseus/` against upstream at the commit above.

## Odysseus patches (summary; details in `odysseus-patches.py`)
1. CSP without cdn.jsdelivr.net · 2. chat id passed to the workspace tools · 3–4. per-chat reasoning effort for
GLM-5.x, also on streamed replies · 5. glm-5.3-flash recognised as a vision model · 6. per-turn context blocks
moved after the latest message (keeps the model's prompt cache valid) · 7. native tool calls for GLM-5.x ·
8. a fixed tool set per turn (`ODYSSEUS_FIXED_TOOLS`) · 9. recalled memories / documents placed late, memory
extraction waits for idle · 10–12. no 6/20-minute cut-offs, live thinking, 1 h per agent round ·
13. user "instructions" as a protected memory category · 14. the agent browser's and mailbox's tools wired in
(chat id, read-only tools need no approval, actions go through titan's gate) · 15. recover after an approved
action fails · 16. web access stays local (Odysseus's own browsers hidden, third-party reader services blocked,
403 → use the agent browser) · 17. screenshots only to endpoints that can see · 18. the agent browser comes
with web access · 19. nudge after a thinking-only round · 20. memories you wrote yourself don't arm the
untrusted-content gate · 21. the fact-checker understands the workspace · 22. `ws_make_images` goes through titan's gate ·
23. files a workspace command changed count as written · 24. document tools always available (each write still asks) ·
25. `ws_make_video` like `ws_make_images` · 26. finished pictures/videos appear in the chat that asked for them ·
27. titan's video tools; attached videos go to the chat's workspace instead of into the model request ·
28. Qwen4 treated as a Qwen model (native tools, vision, thinking switch, Low/High effort) · 29. web searches use the
model's own words · 30. Outlook / Microsoft 365 mail via OAuth2 + PKCE · 31. animated theme backgrounds capped at
30 fps and paused when hidden/unfocused · 32. per-chat state for titan's status export · 33. every figure of a Python
cell shown, with download links · 34. the model can open a workspace file (PDF, text) in the side panel ·
35. **artifacts**: model-written HTML/JS runs in a sandboxed iframe with its own CSP (no same-origin, no network);
upstream opened it in a same-origin popup · 36. a forced final answer gets its "tools are off" note at the end
(fixes an empty reply → HTTP 502) · 37. the fact-checker matches titan's `/work` paths and counts `python3 test_x.py`
as a test run · 38. titan's newer workspace tools are known tools (no needless approval prompts) · 39. Gmail via
OAuth uses STARTTLS on port 587 · 40. the message stats popup shows thinking time/tokens, tool time and prefill speed ·
41. adaptive thinking (opt-in): a quick per-message tier (none / short / full) caps thinking with vLLM's
`thinking_token_budget`, without changing the prompt (prefix cache kept) · 42. mid-turn harness notes stay where they
were added instead of being merged into the system prompt (opt-in) · 43. a request with images to a text-only model
server is retried once without them (the agent turn used to die with HTTP 400) · 44. the tools are sent in one fixed order
(name and key order) on every agent round, so the ~10K-token tool block stays in the prompt cache · 45. pictures painted
with "Paint & edit" go to the chat's workspace · 46. no "External operation … not independently verified" line after
the agent browser or mail reads (kept for sending mail) · 47. the chat's workspace files, read-only, for the Files drawer · 48. the system prompt keeps the same sections on every
round of a turn (document rules used to drop out of 14 of 152 follow-up calls) · 49. two missing entries in the
environment-variable reference · 50. `titan_agent_backend` setting: optional alternative agent loops (a thin
OpenAI-compatible loop, OpenAI Agents SDK, Pydantic AI) behind the same tools, approval gate and untrusted-output
guards, for a measured comparison; default stays Odysseus's own loop · 51. skill extraction on local models: low
reasoning effort and a longer timeout (the 30 s limit abandoned every extraction on a slow local model).

## Change log (work done in the dev sandbox)

### 2026-12-23: agent-browser preview moved into the chat
- **Before:** a floating, draggable "Agent browser" panel over the page (bottom-left button).
- **After:** an inline card under the agent's newest browser tool call (`br_open`, `br_scroll`, ...), styled like
  Odysseus's own preview card. It shows a live dot, the URL (text only) and fold/unfold (remembered). A "Browser"
  button on the message bar shows the card in chats without browser calls. View-only: the frame is never a link.
- Changed: `titan-browser/files/bar.js` only (see this commit's diff).
- Tested end to end in the dev Odysseus: a real agent turn with the real browser MCP server, real Chromium and
  real frames. A small scripted model stood in for the LLM (`evidence/2026-12-23-inline-browser-panel/tools/stub_model.py`).
  Results, screenshots, commands and logs: [`evidence/2026-12-23-inline-browser-panel/`](evidence/2026-12-23-inline-browser-panel/README.md).

### 2026-12-24: status export, artifacts, side-panel files, phone access, fixes found by evaluation
Each item has its own folder under `evidence/` (README, commands, real output; screenshots where a browser check
has been done).
- **Status export** for polybar/dashboards: `odysseus_status.py` (models, GPUs, the agent browser, the image/video
  pipeline's stage, per-chat state from patch 32) → `status.json` + a change stream; schema in
  `odysseus_status.schema.md`; example `odysseus-status-polybar`. (`status-export`)
- **Python figures** in chat (patch 33), **workspace files in the side panel** (`ws_show_file` + patch 34),
  **sandboxed artifacts** (patch 35, also a security fix). (`python-figures`, `show-file`, `artifacts`)
- **Phone access over WireGuard only** (launcher phone mode: second nginx server bound to the WireGuard address,
  peer allow-list, login required also for titan's own overlay endpoints; `odysseus phone-help` / `phone-check`).
  (`phone-wireguard`)
- **LLM gate** (`llm_gate.py`): a unix-socket proxy in front of the model servers that only passes the inference API;
  sleep/wake/admin endpoints are refused, and only the launcher's control socket can call them. (`residency-gate`)
- **Fixes found by running an evaluation set on the dev instance:** `br_scroll` returned the top of the page every
  time (now the visible part, and says when the page didn't move); a forced final answer could end as an empty
  reply/HTTP 502 (patch 36); answers about files the model had written got "The task is incomplete" (patch 37; 7 → 1
  of 12 affected runs on replay, the remaining one is correct); new `ws_edit_file` tool + patch 38; Gmail OAuth
  STARTTLS (patch 39); stats popup (patch 40); `devctl` arguments starting with `-`.
  (`br-scroll`, `forced-answer-502`, `finalizer-workspace-paths`, `ws-edit-file`, `gmail-starttls`, `stats-popup`,
  `devctl-dash-args`, `memory-approval`)
- **Opt-in experiments for answer speed:** adaptive thinking (patch 41) and in-place harness notes (patch 42;
  calls whose system prompt changed got 16% prompt-cache hits vs 86% for the rest). Both off by default until an
  A/B on the evaluation set. (`adaptive-thinking-hook`, `trailing-notes`)
- **Images to a text-only model** (patch 43): retried once without images, then remembered.
  (`text-only-images`)
- **Evaluation harness:** runs can be resumed after an interruption (`--resume`, `--redo`, `--redo-from`), and a
  prefix-cache canary (`--canary-every N`) replays one request with and without vLLM's prefix cache and stops the
  run if they disagree. One baseline run lost half its second repeat to a model server whose prefix cache returned
  wrong results; a restart fixed it. (`glm53-prefix-cache`)
- **Paint & edit** (patch 45 + titan's workspace server and image pipeline): paint the part of a picture to
  change, say what to do, and only that part is re-rendered (the edit is pasted back through the feathered mask).
  (`paint-and-edit`)
- **Files drawer** (patch 47 + a read-only mount): browse, open and download the chat's `/work`. (`workspace-files`)
- **Prompt cache**: one tool order for the whole turn (patch 44; the tool block was re-sent in a different order
  from the second round on). (`stable-tool-order`)
- **Less noise**: the "External operation … not independently verified" line was on 38 of 166 evaluation answers,
  37 of them correct; dropped for browser tools and mail reads (patch 46). (`no-external-op-notice`)
- **Security fix in titan's workspace server**: attached pictures and videos were moved into the workspace's
  `uploads` folder by path, so a symlink the agent created there could send them outside the workspace. The folder
  is now opened without following links and the move happens relative to it; a test fails before and passes after.
  (`paint-and-edit`)
- **Upstream test suite** run against the patched tree; titan-caused failures fixed (patch 49, memory helpers that
  assumed a field) or listed as intended behaviour changes. (`full-upstream-suite`)
- **Prefix-cache corruption hunt** (GLM-5.3-Flash on vLLM went bad twice under evaluation load): request timeline
  forensics (no foreign or overlapping requests before either onset), a resumable reproduction script with periodic
  cached-vs-uncached checks, and a mitigation in `llm_gate.py`: when idle it checks the cache every N minutes, tries a
  cache reset, then sleep/wake, and if still bad refuses chat requests with a "restart the model" error instead of
  serving wrong answers. Off by default (`LLM_GATE_CACHE_CHECK_MIN`). (`glm53-cache-hunt`)
- **Alternative agent loops for a measured race** (patch 50), all behind the same gate. (`harness-backends`)
- Python halves of patches 32–51 are applied to the dev instance after a running benchmark finishes; their
  browser checks and screenshots follow then. The `odysseus/` snapshot here is upstream + all 51 patches.

## Known problems
- **The preview can't tell chats apart.** The browser's preview socket reports the tab shown last, not which
  chat it belongs to. When a new chat starts browsing, the card can show the previous chat's page for about a
  second.
- **Inside the sandbox, Chromium forces `http://dev:7101` to HTTPS** (`.dev` is an HSTS-preloaded TLD). Browser
  automation has to use the `127.0.0.2:7101` origin, mapped with `--host-resolver-rules`.

- **No-login mode (`AUTH_ENABLED=false`) can't use memory/notes/document tools**: the owner is empty and the
  owned-resource layer refuses it (titan itself runs with login on; only the dev instance is affected).
- **Mid-turn system notes are merged into the top system prompt**, which also invalidates the prompt cache for
  the rest of the prompt (about 12% of agent calls in the evaluation). Patch 42 fixes it behind a switch; not yet
  measured on the evaluation set.
- **vLLM prefix cache can go bad** on a long-running server (seen twice with GLM-5.3-Flash: cached requests got
  wrong answers, cache-bypassed ones were right). The cause is not known; `/reset_prefix_cache` needs vLLM's dev
  endpoints, which stay off, so the fix is a restart. The harness canary detects it; `llm_gate.py` can watch for it.
  Cause hunt in progress (`glm53-cache-hunt`).

## Future work
- Race the agent loops of patch 50 on the evaluation set (paired, with confidence intervals) and keep the best.
- A/B patches 41 and 42 on the evaluation set (score, tokens, time) before turning them on.
- Slimmer tool schemas (they are ~2/3 of each agent prompt) and a stable per-chat tool set.
- `br_server` `/state`: include the active tab's chat id, so the card only shows its own chat's frames.
- Browser checks of Paint & edit and the Files drawer; a real masked render on the GPUs (pixel diff outside the
  mask must be zero).
- Test the inline preview with the real local models and together with the approval cards (`br_click` / `br_type`).
- Choose a license for `titan-browser/` (see below).

## Not included in this repository
Some local components are not published: the GLM-5.3 vLLM launcher (`glm53`) and a dev-sandbox helper. The
published scripts work without them (the installer skips `glm53` when it isn't there). Personal data (chats,
mailbox settings, browser profiles, tokens) is never part of the tree.

## Licenses
- `odysseus/` is Odysseus, **GNU AGPL-3.0** (see `odysseus/LICENSE`), modified as described above
  (`titan-browser/files/odysseus-patches.py`, `odysseus/src/titan_instructions.py`).
- `titan-browser/`: no license chosen yet (all rights reserved until one is added).
