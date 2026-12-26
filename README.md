# Hardened Odysseus

A self-hosted, locked-down setup of [Odysseus](https://github.com/odysseus-dev/odysseus), an agentic chat app,
running entirely on local models on one workstation ("titan": EPYC, 2× RTX 3090, Arch Linux, rootless Podman).
The model can browse, write and run code, read mail and render images, but every action that leaves a trace
goes through sandboxes and an approval gate, and every change is tested and measured before it is installed.

## Highlights
- **Measured, not guessed.** An evaluation set of 46 agent tasks (browsing, research, workspace, hard, safety traps,
  image pipeline) × 2 repeats, with paired bootstrap confidence intervals, resumable runs and a prefix-cache canary.
  Baselines: Qwen4-35B-A3B 94.6%, GLM-5.3-Flash 88.0% (93.1% excluding sandbox/harness artifacts).
- **Agent-loop race:** Odysseus's own loop vs a thin minimal loop vs Pydantic AI vs the OpenAI Agents SDK, all
  behind the same tools, gate and sandbox. The thin loop matched Odysseus's loop on success (once runs lost to a
  dev-only approval bug are left out) and was clearly cheaper and faster: on GLM-5.3-Flash 80 s vs 112 s per task
  and −25% prompt tokens; on Qwen4 −20% time, −19% tokens.
- **Reasoning effort:** GLM-5.3-Flash at effort "high" instead of the template's "max": same success (88.0% both),
  41 s vs 112 s per task, −77% generated tokens.
  The race also caught a harness bug (a fixed 4,096-token output cap) that was costing the alternative loops tasks.
- **Defence in depth:** a hardened Chromium container that can only reach the public internet; one network-less
  container per chat for the agent's code; an approval gate for clicks, typing and outgoing mail; model-written
  HTML runs in a sandboxed iframe with no same-origin and no network; the model servers' admin endpoints are
  reachable only by the launcher; the web front end answers only to its own host names; phone access only over
  WireGuard.
- **62 small, anchored patches** to a pinned upstream commit: each finds an exact anchor, carries a marker, is
  idempotent and fails loudly if upstream moved.
- **A regression suite gates every install** (shellcheck, launcher golden files against fake podman/nginx, podman
  rule checks, a scripted fake model server, ~150 tests): `cc promote` refuses to install if it fails.
- **A sandboxed developer loop:** changes are made by an AI coding agent (Claude Code) in its own sandbox with a
  *dev* copy of the whole stack, then reviewed and promoted by hand. Every change ships with an `evidence/` folder:
  what changed, the exact commands and their real output, screenshots.

## Hardware, and why GLM-5.3-Flash generates at ~19 tok/s
titan is an EPYC 7443 with **2 × RTX 3090 (24 GB each)** and **192 GB DDR4-3200 as 3 × 64 GB sticks**.
- **GLM-5.3-Flash** (ExLlamaV3, 3.05 bpw) doesn't fit in the GPUs' 48 GB: about **51 GB of its experts run from
  system RAM** (CPU expert offload). Every generated token reads those experts over DDR4, and with 3 sticks only
  **3 of the CPU's 8 memory channels** are populated (76.8 GB/s peak instead of 204.8). Generation runs at about
  **18.6 tok/s**, limited by that memory bandwidth rather than by the software.
- So the software work here goes after **fewer tokens and less waiting** rather than faster decoding: thinking-effort
  control, a lighter agent loop (−25% prompt tokens), keeping the prompt cache valid across agent rounds.
- **Qwen4-35B-A3B** (FP8) fits entirely in VRAM and is several times faster; it is the quick model, GLM the stronger one.
- The cheapest real speed-up for GLM would be filling all 8 memory channels (or more VRAM).

## What it adds to Odysseus
- **an agent browser** the model can drive (`br_*` tools): its own hardened Chromium container that can only
  reach the public internet. A live preview of it is shown inside the chat.
- **an approval gate**: clicks, typing, key presses and outgoing mail wait for your OK on a card
  (once / always in this chat / deny).
- **a sandboxed workspace per chat** (`ws_*` tools): one network-less container per chat for the agent's code.
- **an agent mailbox**, an image/video pipeline (ComfyUI-based `h3img`, including masked "Paint & edit"), local
  model launchers, a status export for status bars, and an overlay for the Odysseus page (effort control on the
  message bar, live model speed bar, the browser preview, the gate cards).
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
reasoning effort and a longer timeout (the 30 s limit abandoned every extraction on a slow local model) ·
52. the `app_api` tool refuses vault, export/import and mutating MCP routes, and normalises the path first (backport
of an upstream fix on its dev branch; `../` and percent-encoding no longer slip past the blocklist) · 53. adaptive
thinking (patch 41) can be switched on from Odysseus's settings instead of an environment variable. · 54. the same for in-place harness notes (patch 42) · 55. the alternative agent loops send the same chat-UI events as
Odysseus's loop for tool results (web source chips, document editor, plan panel, UI changes, image cards) · 56. they keep
the context Odysseus's chat route prepares (preset prompt, pinned standing instructions, workspace AGENTS.md, image-edit
hint, research directive) · 57. they honour plan mode (read-only tools, no MCP tools, plan directive), an approved plan
the document open in the editor and the uploaded-files manifest · 58. teacher takeover takes the user's request from
the last real user message, not patch 6's per-turn context message · 59. when dispatch rejects the exact action the
user approved, the alternative loops end the turn (as Odysseus's loop does) instead of letting the model improvise
· 60. setting `titan_default_effort`: the reasoning effort for chats that haven't picked one (empty = model default).
· 62. the alternative loops send the message-stats fields (footer tok/s, popup speed, time to first token, context %) and
the round-limit Continue event · 63. they use your matching skills and the enabled API integrations, like Odysseus's loop · 64. they see the email open in the reader, an email draft or PDF form in the editor, and your saved writing styles on email turns · 65. they get the current date and time in your timezone · 66. they get the workspace rules, AGENTS.md and runtime context.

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
- **Client hang-ups now stop the model** (`llm_gate.py`, eval proxy): when a client disconnected mid-answer, the
  gate kept the upstream request running, so a single-sequence server spent minutes on answers nobody would read
  and the next requests timed out one after another. The gate now cancels the upstream request when the client goes
  away; tests fail on the old gate and pass on the new one. (`client-hangup-abort`)
- **Prefix-cache watch made robust**: a reset rejected while a request is running is retried once the server is idle
  (vLLM answers HTTP 200 even when it rejects it), and the probe compares a coarse signature so normal sampling
  wobble isn't flagged. The evaluation harness repairs the cache itself and re-runs the affected tasks.
- **Preview poll storm fixed** (`bar.js`): the inline preview could fire about 300 requests per second after a
  reload; it is now rate-limited to 5 per second. (`preview-poll-storm`)
- **Files drawer**: inline SVG icons instead of emoji. (`workspace-files`)
- **Alternative agent loops: tools were denied** (patch 50): the alternative loops skipped the function that binds
  the server request authority, so every tool call was denied (fail-closed) and tool results weren't saved with
  the reply. Both fixed and covered by regression tests (5 of 8 fail on the old code); a smoke run went from 3/30 to
  30/30. (`alt-backend-tools-fix`)
- **Baselines (46 tasks x 2)**: Qwen4-35B-A3B 94.6% raw / 96.7% adjusted, GLM-5.3-Flash 88.0% / 93.1% (adjusted
  = excluding failures caused by the dev sandbox or the harness). (`phase1-report`)
- Python halves of patches 32–51 are applied to the dev instance after a running benchmark finishes; their
  browser checks and screenshots follow then. 

### 2026-12-25: agent-loop race, install gate, hardening
- **Agent-loop race finished on both models** (46 tasks × 2 per loop, paired CIs). GLM-5.3-Flash: thin loop 93.5%,
  Odysseus's loop 87.0%, Pydantic AI 90.2%; thin also 80 vs 112 s per task and 33K vs 44K prompt tokens. Excluding
  four tasks scored unfairly (two dev-sandbox artifacts against Odysseus's loop, two harness artifacts against the
  others): thin +6.0 points (CI 0.0..11.9) and −7.3K prompt tokens (significant); Pydantic AI +26K tokens. Pydantic AI
  is dropped; a confirmatory thin-vs-Odysseus run comes before switching the default. (`phase2-race`)
- **Harness fix found by the race:** the alternative loops sent a fixed `max_tokens=4096`, so a thinking model could
  spend the whole budget thinking and never answer. Now no cap unless the user sets one; a test fails before and
  passes after.
- **Regression suite + install gate:** `bash tests/run` (bash -n, shellcheck, compile, pytest; launchers checked
  against fake podman/nginx with golden files and podman-rule checks). `cc promote` runs it and refuses to install
  on failure. (`regression-suite`)
- **Front end answers only to its own host names** (launcher nginx: unknown `Host` → 421), so a web page can't use
  DNS rebinding to read the gate or the browser state. Tests fail on the old launcher and pass on the new one.
- **`app_api` path hardening** (patch 52, backport of an upstream dev-branch fix): 21 new tests (18 fail without the
  patch); an end-to-end check with a scripted model showed the other layers already blocked all 8 attempts, so this
  is defence in depth. (`odysseus-update-check`)
- **Odysseus update check:** upstream `main` has not moved since our base, so updating is a no-op; upstream `dev` is
  641 commits ahead and would break 35 of the 51 patches it was checked with. New `tests/update_check.py` lists every patch that no
  longer applies to a given tree. (`odysseus-update-check`)
- **Scripted fake model server** (`tests/fake_openai.py`): an OpenAI-compatible server that streams scripted
  replies and tool calls, so features can be tested end to end without a GPU.
- **Mistral 5 Flash feasibility** (research only): not a replacement on the current RAM; a measured trial would need
  512 GB. (`mistral5-flash-feasibility`)

### 2026-12-26: speed check, getting the thin loop ready to be the default, phone layout
- **GLM-5.3-Flash decodes at ~18–19 tok/s on the eval server**, measured from the eval proxy's request log (no extra
  GPU run), matching titan's real setup. An earlier "~10 tok/s" was wrong (it counted prompt processing as
  generation) and is corrected where it was used. (`glm53-decode-speed`)
- **The thin loop now drives the same chat UI as Odysseus's loop** (patch 55): an audit found that the race scored
  answers and tool calls but not the UI, and the thin loop sent no events for the document editor, plan panel, web
  source chips, UI changes or image cards. 7 new tests fail before and pass after. (`thin-loop-ui-events`)
- **…and keeps the user's context** (patch 56): it had dropped every system message Odysseus's chat route prepares,
  including the user's preset prompt, pinned standing instructions, a project's AGENTS.md and the image-edit hint.
  The eval set couldn't see this (its chats start empty). (`thin-loop-instructions`)
- **…and honours plan mode** (patch 57): in plan mode it could still use mutating tools; now it gets the same
  read-only tool set, no MCP tools and the plan directive, plus the approved-plan note, the open document and the uploaded-files manifest.
  (`thin-loop-plan-mode-document`)
- **Phone layout** (`bar.js`): titan's extra buttons pushed the Agent/Chat switch and Send off a phone screen, and
  approval cards covered the message box. The bar now wraps on narrow screens, the cards sit above the box, and the
  speed bar moves out of the way. Before/after screenshots. (`phone-layout`)
- **Failed installs explain themselves** (`ws_mcp.py`): in the race, 7 of 27 `ws_install` calls failed (each one asks
  the user again): apt without `apt-get update`, a check chained onto the install (which throws away an install
  that worked), writing into the read-only /work. A failed install now ends with a hint for the likely cause.
  (`ws-install-hints`, which also shows the thin loop doesn't need a loop-breaker: at most one exact repeat per task)
- **Per-chat status works with the thin loop**: all 184 glm53 race streams replayed through the status hook; every
  tool task showed its tool state; a turn that ends in a question shows "waiting". (`status-with-thin-loop`)
- **Teacher takeover fixed** (patch 58): an upstream test failed only with titan's patches. A bisect pointed at patch 6:
  the teacher read the per-turn context message as the user's request, and its run was refused. One-line fix; the
  upstream test goes from 3 failing to 28/28. (`teacher-request-fix`)
- **The thin loop needs no in-turn compaction**: largest real prompt 31K of glm53's 262K context; worst case ~172K.
  Odysseus's own loop sent no `tool_progress` events in the race either. (`thin-loop-context-size`)
- **Correction to the race result:** ~6 runs per arm were lost to a dev-only bug (no login in dev, so approved
  owner-bound actions fail). Odysseus's loop ends the turn there by design; the thin loop let the model recover and
  ask the user. Leaving those runs out, thin and Odysseus's loop are **equal on success** (glm53 +5.4 → 0.0 pp).
  Reports now show both rows. Thin stays the choice for tokens, speed and streaming. Patch 59 makes the alternative
  loops end the turn on a rejected approved action, like upstream. (`dev-env-failures`)
- **Effort high vs max on GLM-5.3-Flash:** same success, 41 vs 112 s per task, −77% generated tokens; two scorer
  fixes on the way ("1,229" and "Please upload ..." count). Patch 60 adds a `titan_default_effort` setting so "high"
  can become the default without clicking (inert until set). (`effort-high-vs-max`)
- **Message stats on the thin loop** (patch 62): the footer's tok/s and the popup's speed, time to first token and
  context % were empty for thin-loop answers (its metrics lacked those fields); now filled the way Odysseus's loop
  does. (`thin-loop-message-stats`)
- **Skills on the thin loop** (patch 63): Odysseus adds your matching saved skills and the API integrations next to
  the request inside its own loop; the thin loop didn't, so skills were never used there. Now the same selection,
  preferences and untrusted-data wrapper. (`thin-loop-skills`)
- **Email context on the thin loop** (patch 64): with an email open in the reader, "reply to this" had no target on the
  thin loop, and email drafts and PDF forms in the editor were not shown to the model at all. Now ported from
  Odysseus's loop: mail content and style text as untrusted data, fixed identity rules next to the request (the
  system prompt stays the same, so the prefix cache holds).
  (`thin-loop-email-context`)
- **Date and time on the thin loop** (patch 65): the thin loop knew only the server's date; now it gets the current
  time in your timezone next to the request, as Odysseus's loop does. (`thin-loop-clock`)
- **Workspace context on the thin loop** (patch 66): the route hands the turn to the thin loop before Odysseus's loop
  builds the workspace rules and reads AGENTS.md, so workspace chats on thin had neither. Now added with Odysseus's
  own helpers. (`thin-loop-workspace`)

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
- **vLLM prefix cache can go bad** on a fresh GLM-5.3-Flash server after about 70-100 agent requests (5 of 5
  reproductions; cached requests get wrong answers, cache-bypassed ones are right). An idle `/reset_prefix_cache`
  repairs it (4 of 4), and it stayed clean for hours afterwards. The cause hunt was time-boxed without pinning it
  (not the mamba cache mode; no matching upstream issue). Mitigation: `llm_gate.py` watches and resets (needs
  vLLM's dev endpoints, reachable only by the launcher), and the evaluation harness self-heals. (`glm53-cache-hunt`)

## Future work
- Confirmatory GLM-5.3-Flash run of the thin loop vs Odysseus's loop (with the output-cap fix), then switch the default.
- Finish the thinking-effort A/B on GLM-5.3-Flash (high vs max vs adaptive; the high arm is 86/92 done).
- A/B patch 42 (in-place harness notes) on the evaluation set before turning it on.
- Slimmer tool schemas (they are ~2/3 of each agent prompt) and a stable per-chat tool set.
- `br_server` `/state`: include the active tab's chat id, so the card only shows its own chat's frames.
- Browser checks of Paint & edit and the Files drawer; a real masked render on the GPUs (pixel diff outside the
  mask must be zero).
- Test the inline preview with the real local models and together with the approval cards (`br_click` / `br_type`).

## Not included in this repository
Some local components are not published: the GLM-5.3 vLLM launcher (`glm53`) and a dev-sandbox helper. The
published scripts work without them (the installer skips `glm53` when it isn't there). Personal data (chats,
mailbox settings, browser profiles, tokens) is never part of the tree.

## Licenses
- `odysseus/` is Odysseus, **GNU AGPL-3.0** (see `odysseus/LICENSE`), modified as described above
  (`titan-browser/files/odysseus-patches.py`, `odysseus/src/titan_instructions.py`).
- `titan-browser/`: **GNU AGPL-3.0** as well (see `titan-browser/LICENSE`).
