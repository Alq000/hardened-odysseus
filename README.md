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
- **22 small, anchored patches to Odysseus itself**, applied to a pinned upstream commit before every image build.
- **`cc`**: a sandbox for Claude Code with its own *dev* Odysseus (same containers, empty data) where changes are
  made and tested before being reviewed and promoted onto the real instance.

## Layout

| path | what |
|---|---|
| `titan-browser/` | the package: `install` plus `files/`. Launchers (`odysseus`, `h3img`, `qwen4`, `cc`), the overlay (`bar.js`), the agent browser (`br_server.py`, `br_proxy.py`, `browser.Containerfile`), gate (`gate.py`), workspace runner (`ws_mcp.py`), mailbox (`mail_mcp.py`), image/video pipeline (`h3img*.py`, `h3vid*.py`, `titan_nodes/`), Claude Code sandbox (`cc*`), **`odysseus-patches.py`** (the patches to Odysseus) |
| `odysseus/` | snapshot of the **patched** Odysseus source: upstream commit `9d0d3720f4ca181d87bef94da826d730acc6d483` (2026-10-25) with `odysseus-patches.py` applied, plus `src/titan_instructions.py` (new). Upstream's git history is not included |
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
untrusted-content gate · 21. the fact-checker understands the workspace · 22. `ws_make_images` goes through titan's gate.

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

## Known problems
- **The preview can't tell chats apart.** The browser's preview socket reports the tab shown last, not which
  chat it belongs to. When a new chat starts browsing, the card can show the previous chat's page for about a
  second.
- **`devctl gpu-exec` / `gpu-bg` break on arguments starting with `-`.** `cc_devctl` builds the JSON with
  `jq ... --args "$@"` without `--`, so jq parses them as its own options.
- **Odysseus's fact-checker** still appends "External operation … not independently verified" after the agent
  browser's tools (patch 21 only covers the workspace tools).
- **Inside the sandbox, Chromium forces `http://dev:7101` to HTTPS** (`.dev` is an HSTS-preloaded TLD). Browser
  automation has to use the `127.0.0.2:7101` origin, mapped with `--host-resolver-rules`.

## Future work
- `br_server` `/state`: include the active tab's chat id, so the card only shows its own chat's frames.
- `cc_devctl`: `--args -- "$@"`.
- Extend patch 21 to the agent browser's read tools.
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
