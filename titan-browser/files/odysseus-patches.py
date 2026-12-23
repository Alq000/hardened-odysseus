#!/usr/bin/env python3
"""odysseus-patches.py <source dir>: titan's patches to Odysseus's source, applied before each image build.
Idempotent; stops with an error if upstream code moved, so a patch never silently goes missing.

  1. CSP: cdn.jsdelivr.net removed from the page's script/style/font rules.
  2. The chat's id is passed to the workspace tools (ws_*), the way Odysseus already passes it to its email tools
     (the model can't set it: Odysseus strips any _odysseus_* argument the model writes).
  3. GLM-5.x models get a per-chat reasoning effort (Low / High / Max - GLM's own levels; Maya's setting is the default).
  4. The chosen effort is also sent on streamed replies (upstream only sends it on non-streamed calls).
  5. glm-5.3-flash is recognised as a vision model, so images (and PDF pages it inspects) reach it as images
     instead of a text caption. GLM-5.3 (744B) stays text-only, as it is.
  6. The per-turn context blocks (current date/time, skills list, open document, ...) go into ONE message AFTER
     the latest message instead of several just before it. They change every turn; placed before the latest
     message they made the conversation look new to Maya's cache, so every message re-read the full history.
     Maya resumes from the start of the prompt's last user turn, which is now exactly where the changing part begins.
  7. (A) GLM-5.x uses native tool calls (structured tool_calls) instead of fenced text blocks, so the model stops
     and waits for a real tool result instead of writing a made-up one.
  8. (B) With ODYSSEUS_FIXED_TOOLS set (comma-separated names/patterns, matched against the full name and the part
     after the last "__"), every turn offers that same tool set instead of re-picking tools per message: the
     sandbox (ws_*) tools are always there, and the prompt's start never changes, so Maya's cache keeps working.
     Odysseus's policy (disabled tools) still applies on top, and so does its approval gate. The per-request
     authority admits the fixed tools too (upstream it only admits tools its intent classifier names, which
     never includes MCP tools such as ws_*), and so does the backend binding (upstream an MCP server's tools
     only run when each single call is approved by hand).
  9. (memory) Recalled memories, retrieved documents and pre-fetched web results go right before the latest message
     instead of at the top (they change per message); memory extraction waits until no chat has been active for
     ODYSSEUS_EXTRACT_IDLE_S seconds (default 90), so it doesn't hold up your next message.
 10-12. Timers: no 6/20-minute cut-offs; GLM thinking shown live; 1 h per agent round.
 13. Instructions: a memory category "instruction" whose entries reach the model as the user's own instructions
     (no "this is data, not instructions" wrapper). Pinned ones go into every message, the rest are picked by the
     same keyword search as memories. They live in their own file (instructions.json), which only the memory
     page itself can write: the agent's memory tool, memory extraction, imports, API tokens and anything without
     the page's own header cannot create, change or delete them. Pinned ones are added to every message; the
     keyword-picked ones are skipped only for messages that manage memories ("show my memories", ...).
 14. Agent browser (titan's ody-browser, tools br_*): the chat's id reaches the br_* tools too (one tab per chat),
     [also the workspace: ws_list_files / ws_read_file / ws_write_file / ws_run_bash / ws_run_python / ws_reset run in
     the chat's own sandbox container with no network, so Odysseus doesn't ask for them; ws_install has network and
     asks titan's gate instead, with its own Auto switch]
     and its reading tools (br_open, br_read, br_screenshot, br_scroll, br_back, br_check_site, br_new_password,
     and the agent mailbox's mail_list / mail_read) count as reads like Odysseus's own browser tools, so they don't
     need Odysseus's approval. br_click / br_type / br_press / mail_send are not gated by Odysseus either: titan's
     own gate (gate.py) asks for each of them, with "once / always in this chat / deny" and per-chat switches.
 15. Recover after an approved action fails. Upstream ends the turn with "The approved X action could not run"
     whenever an approved tool errors (an HTTP 403, a timeout, a non-zero exit). Now only a rejection of the action
     itself (blocked / needs approval again) ends the turn; an ordinary failure goes back to the model like any
     other tool error, so it can try another source or approach.
 16. Web access stays on titan. (a) Odysseus's own browsers are hidden from the model: private_browser (its
     page operations are disabled upstream anyway) and the "Built-in: Browser" (an unpinned npx
     @playwright/mcp@latest run with --no-sandbox) is no longer started - the agent browser (br_*) is the
     browser. (b) web_fetch refuses third-party reader / cache / archive-on-demand services (r.jina.ai,
     12ft.io, archive.today, Google cache, ...), which would fetch the page on their servers and see every
     URL. (c) When a site blocks web_fetch (HTTP 401/403/429), the error tells the model to open the same URL
     with br_open instead.
 17. Screenshots only go to endpoints that can see. The model name glm-5.3-flash counts as a vision model (Maya
     serves its vision), but vLLM runs it text-only, so a br_screenshot image sent there failed with HTTP 400.
     Endpoints listed in TITAN_TEXT_ONLY_ENDPOINTS (host:port, comma-separated; the launcher sets
     127.0.0.1:8091) now get the tool's text note instead of the pixels - unless glm53 was started with image
     input (it writes ~/.local/share/glm53/state/vision, mounted into the app read-only).
 18. The agent browser comes with web access. Odysseus picks ~8 tools per turn by similarity to the request, so
     "summarise this website" could get web_search/web_fetch but not br_open - and the 403 hint (patch 16) then
     pointed at a tool the model didn't have (also after an approval, which keeps the turn's tool set). Now any
     turn that has web_search/web_fetch or a URL in the request also gets the agent browser's br_* tools, and
     every round re-adds them after Odysseus narrows a "pure web" turn down to its own web tools. After an
     approval, the rounds that follow also keep every tool the turn had when it asked (Odysseus re-routes the
     continuation from scratch and could hand a coding task calendar/notes tools and no way to run code).
 19. A round that ends with only thinking ("...Let me open the URL with br_open.") and no reply or tool call
     now gets Odysseus's own "you said you would do X - do it now" nudge, which it otherwise only applies to the
     visible reply. Such a round used to end the turn with the last tool error as the answer. The thinking's last
     lines are logged ("[titan] empty round") so the cause shows in 'odysseus logs'.
 20. Memories you wrote or edited on the memory page don't arm the "untrusted content" approval gate. They're
     still passed to the model as data, but the page's own requests record a hash of their text; memories the
     agent writes or rewrites (other text) don't match and still arm the gate. Older memories count once you've
     opened and saved them on the memory page.
 21. Odysseus's fact-checker understands the workspace. It only counted its own write_file / bash / python as
     evidence, so "I wrote /work/calc.py and the self-test passed" was cut as an unsupported claim, and every
     workspace call got an "External operation ... not independently verified" line. Now ws_write_file counts
     as writing that file, ws_run_bash / ws_run_python count like bash / python, and the workspace tools (the
     chat's own sandbox) are no longer treated as remote services.
 22. ws_make_images (pictures from titan's image model, queued for 'h3img auto') is let through like ws_install:
     titan's own gate asks the user, so Odysseus doesn't ask a second time, and it isn't an outside operation.
 23. Files a workspace command (ws_run_bash / ws_run_python) creates count as written. The fact-checker removed
     "I rendered /work/diagram.png" because only ws_write_file left a record. The workspace server now lists the
     files each command changed on the result's SECOND line (the command's own output only starts after it, so a
     command can't fake that line); the fact-checker counts those as written, if the command exited with 0.
 24. create_document / update_document are always granted. Odysseus grants document tools only when the request
     says "document", "doc" or "editor", so "draw me a diagram" could not be delivered as a document even after
     you allowed it. Odysseus still asks before each write; manage/edit/suggest/delete stay request-bound.
 25. ws_make_video (videos with sound from titan's video model) is let through like ws_make_images (patch 22).
 26. Finished pictures and videos appear in the chat that asked for them, by themselves. When ws_make_images /
     ws_make_video queues a job ("Queued job <id>: ..." - the model never writes tool results, so it can't forge
     this), the job is recorded as a background job of that chat, the way Odysseus records background research.
     Titan's workspace server copies the finished files into a folder mounted read-only at /titan-show/<job>/
     with done.json; Odysseus's background delivery (every 2 s, only while the chat is not answering) copies them
     into its generated images, records you as their owner, and posts one message with the pictures - shown like
     generate_image's pictures, also after a reload. Videos play in the chat (<video controls>).
 27. Titan's video tools. (a) ws_video_people / ws_video_edit / ws_video_story / ws_edit_picture are let through
     like ws_make_images (titan's own gate asks; ws_video_people only runs on the CPU) and their queued jobs are
     posted into the chat like patch 26's. (b) A video attached in the chat (up to 4 GB: the launcher sets
     ODYSSEUS_CHAT_UPLOAD_MAX_BYTES and nginx's body limit) is no longer base64-encoded into the model request
     (a .webm counted as audio and was sent whole); instead the app copies it, in the background, into a folder
     mounted at /titan-inbox, and titan's workspace server moves it into that chat's /work/uploads/. The model
     gets a line naming the file.
 28. Qwen4 (served by 'qwen4 serve' at the same endpoint as glm53, model name qwen4-35b-a3b) is treated like
     the Qwen family it belongs to: native tool calls, images reach it as images (it sees; launcher patch 17 still
     holds them back if it runs with QWEN4_VISION=0), the chat's thinking on/off switch (vLLM's enable_thinking)
     and a per-chat reasoning effort with Qwen4's own levels (Low / High).
 29. Web searches go out with the model's own words. Upstream glued words from your message in front of any
     model query that contained a "generic" word (price, buy, review, latest...) but none of your message's words:
     "audit all other stuff ... kojic acid sure plan La Roche-Posay ... price" - which wrecks the results. Both
     gluing steps are off (and the same gluing in the one-time retry search); the other repairs (empty
     queries, "search for ..." wrappers) stay.
"""
import pathlib
import sys

SRC = pathlib.Path(sys.argv[1])


def edit(rel, old, new, marker):
    p = SRC / rel
    text = p.read_text(encoding="utf-8")
    if marker in text:
        print(f"  {rel}: already patched")
        return
    n = text.count(old)
    if n != 1:
        sys.exit(f"odysseus-patches: {rel}: expected the anchor once, found it {n} times - upstream changed, "
                 f"the patch needs updating")
    p.write_text(text.replace(old, new), encoding="utf-8")
    print(f"  {rel}: patched")


def edit_all(rel, old, new, marker, expect):
    """Like edit(), for an anchor that appears exactly `expect` times; replaces every one."""
    p = SRC / rel
    text = p.read_text(encoding="utf-8")
    if marker in text:
        print(f"  {rel}: already patched")
        return
    n = text.count(old)
    if n != expect:
        sys.exit(f"odysseus-patches: {rel}: expected the anchor {expect} times, found it {n} times - upstream "
                 f"changed, the patch needs updating")
    p.write_text(text.replace(old, new), encoding="utf-8")
    print(f"  {rel}: patched ({n} places)")


# 1
p = SRC / "core/middleware.py"
t = p.read_text(encoding="utf-8")
if "cdn.jsdelivr.net" in t:
    p.write_text(t.replace(" https://cdn.jsdelivr.net", ""), encoding="utf-8")
    if "cdn.jsdelivr.net" in p.read_text(encoding="utf-8"):
        sys.exit("odysseus-patches: core/middleware.py: cdn.jsdelivr.net still present")
    print("  core/middleware.py: patched")
else:
    print("  core/middleware.py: already patched")

# 2
edit("src/tool_execution.py",
     '\n                if tool.startswith("mcp__email__"):\n',
     '\n                if tool.startswith("mcp__email__") or tool.rsplit("__", 1)[-1].startswith("ws_"):\n',
     'tool.rsplit("__", 1)[-1].startswith(')   # (patch 14 widens this to br_ too)

# 3
edit("src/chatgpt_subscription.py",
     '    slug_lower = slug.lower()\n    if any(pat in slug_lower for pat in ("gpt-6",',
     '    slug_lower = slug.lower()\n'
     '    if "glm-5" in slug_lower:   # titan patch: GLM-5.x on Maya - per-chat thinking level\n'
     '        return {"default_reasoning_level": "Maya\'s setting", "supported_reasoning_levels": ["low", "high", "max"]}\n'
     '    if any(pat in slug_lower for pat in ("gpt-6",',
     "titan patch: GLM-5.x on Maya")

# 4
edit("src/llm_core.py",
     '            payload["think"] = False\n'
     '        _apply_local_cache_affinity(payload, url, session_id)\n'
     '        _apply_local_generation_stability(payload, target_url, model)\n',
     '            payload["think"] = False\n'
     '        _apply_local_cache_affinity(payload, url, session_id)\n'
     '        _apply_explicit_nonstream_reasoning_effort(payload, reasoning_effort)  # titan patch: effort on streams\n'
     '        _apply_local_generation_stability(payload, target_url, model)\n',
     "titan patch: effort on streams")
# 5
edit("src/chat_helpers.py",
     '    "deepseek-flash",\n',
     '    "deepseek-flash",\n    "glm-5.3-flash",   # titan patch: natively multimodal (Maya serves its vision)\n',
     "titan patch: natively multimodal")
# 6
p6 = SRC / "src/agent_loop.py"
t6 = p6.read_text(encoding="utf-8")
MARK6 = "titan patch: one per-turn context message after the latest message"
if MARK6 in t6:
    print("  src/agent_loop.py: already patched")
else:
    a = t6.find("    last_user_idx = len(merged) - 1\n    for i in range(len(merged) - 1, -1, -1):")
    b_anchor = "        merged.insert(last_user_idx, _datetime_message)\n"
    b = t6.find(b_anchor, a)
    if a < 0 or b < 0 or t6.count(b_anchor) != 1:
        sys.exit("odysseus-patches: src/agent_loop.py: per-turn context block moved upstream - patch 6 needs updating")
    new_block = (
        "    # " + MARK6 + ": the blocks that change every turn (date/time, skills list,\n"
        "    # open document, ...) go into ONE message after the latest message, so everything before it stays an\n"
        "    # identical prefix for the model server's cache (it resumes from the start of the last user turn).\n"
        "    _ctx_parts = [m for m in (_doc_message, _email_message, _email_style_message, _recent_email_context_message,\n"
        "                              _integ_message, _mcp_desc_message, _skills_message, _datetime_message) if m]\n"
        "    if _ctx_parts and all(isinstance(m.get('content'), str) for m in _ctx_parts):\n"
        "        _untrusted = [m for m in _ctx_parts if (m.get('metadata') or {}).get('trusted') is False]\n"
        "        _ctx = {'role': 'user', 'content': '\\n\\n'.join(m['content'] for m in _ctx_parts),\n"
        "                '_agent_injected': 'context'}\n"
        "        if _untrusted:\n"
        "            _ctx['metadata'] = {'trusted': False, 'source': 'per-turn context',\n"
        "                                'tool_gate_untrusted': any((m.get('metadata') or {}).get('tool_gate_untrusted')\n"
        "                                                           for m in _untrusted)}\n"
        "        merged.append(_ctx)\n"
        "    else:\n"
        "        for m in _ctx_parts:\n"
        "            m['_agent_injected'] = 'context'\n"
        "            merged.append(m)\n")
    p6.write_text(t6[:a] + new_block + t6[b + len(b_anchor):], encoding="utf-8")
    print("  src/agent_loop.py: patched")
# 7 (A)
edit("src/agent_loop.py",
     '        "glm-4", "internlm", "hermes", "deepseek-v", "deepseek-chat",\n',
     '        "glm-4", "internlm", "hermes", "deepseek-v", "deepseek-chat",\n'
     '        "glm-5",   # titan patch: native tool calls for GLM-5.x on Maya\n',
     "titan patch: native tool calls for GLM-5.x")

# 8 (B)
edit("src/turn_contract.py",
     "def resolve_turn_contract(*, capabilities",
     "def _titan_fixed_tool_patterns():   # titan patch: fixed tool set (ODYSSEUS_FIXED_TOOLS)\n"
     "    import os\n"
     "    raw = os.environ.get('ODYSSEUS_FIXED_TOOLS', '').strip()\n"
     "    return [p.strip() for p in raw.split(',') if p.strip()]\n"
     "\n\n"
     "def _titan_tool_fixed(name, patterns):\n"
     "    import fnmatch\n"
     "    bare = name.rsplit('__', 1)[-1]\n"
     "    return any(fnmatch.fnmatchcase(name, p) or fnmatch.fnmatchcase(bare, p) for p in patterns)\n"
     "\n\n"
     "def resolve_turn_contract(*, capabilities",
     "titan patch: fixed tool set (ODYSSEUS_FIXED_TOOLS)")
edit("src/turn_contract.py",
     "    offered = frozenset(n for n in executable if canonical_tool(n) in selected)\n",
     "    _titan_fixed = _titan_fixed_tool_patterns()\n"
     "    if _titan_fixed:   # titan patch: the same tools every turn (policy-filtered `executable` still applies)\n"
     "        offered = frozenset(n for n in executable if _titan_tool_fixed(n, _titan_fixed))\n"
     "        offered = frozenset(n for n in offered if n.startswith('mcp__') or 'mcp__email__' + n not in offered)\n"
     "        return TurnContract(families, frozenset(), offered, executable, frozenset(),\n"
     "                            tuple(json.dumps(inventory[n], sort_keys=True) for n in sorted(offered)),\n"
     "                            None, required_families)\n"
     "    offered = frozenset(n for n in executable if canonical_tool(n) in selected)\n",
     "titan patch: the same tools every turn")

edit("src/agent_runtime/authority.py",
     "    def permits(self, operation):\n"
     "        return not self.restricted(operation) and any(g.permits(operation) for g in self.grants)\n",
     "    def permits(self, operation):\n"
     "        if not self.restricted(operation):   # titan patch: the fixed tool set is admitted every turn\n"
     "            from src.turn_contract import _titan_fixed_tool_patterns, _titan_tool_fixed\n"
     "            _fx = _titan_fixed_tool_patterns()\n"
     "            if _fx and (_titan_tool_fixed(operation.tool, _fx)\n"
     "                        or _titan_tool_fixed(operation.transport_tool or operation.tool, _fx)):\n"
     "                return True\n"
     "        return not self.restricted(operation) and any(g.permits(operation) for g in self.grants)\n",
     "titan patch: the fixed tool set is admitted every turn")

edit("src/agent_runtime/remote_resources.py",
     "    native = NativeBackendResource(operation.transport_tool)\n",
     "    native = NativeBackendResource(operation.transport_tool)\n"
     "    # titan patch: the fixed tool set's MCP backends (e.g. the ws_* sandbox) are in scope for every request\n"
     "    from src.turn_contract import _titan_fixed_tool_patterns, _titan_tool_fixed\n"
     "    _titan_fx = _titan_fixed_tool_patterns()\n"
     "    _titan_ok = bool(approved is None and _titan_fx and _titan_tool_fixed(operation.transport_tool, _titan_fx))\n",
     "titan patch: the fixed tool set's MCP backends")
edit("src/agent_runtime/remote_resources.py",
     "    elif isinstance(current, NativeBackendResource) and not authority.inherited:\n",
     "    elif _titan_ok:\n"
     "        selected = current\n"
     "    elif isinstance(current, NativeBackendResource) and not authority.inherited:\n",
     "    elif _titan_ok:\n")
edit("src/agent_runtime/remote_resources.py",
     "    if isinstance(selected, ExternalResource) and selected not in authority.backend_resources:\n",
     "    if isinstance(selected, ExternalResource) and selected not in authority.backend_resources and not _titan_ok:\n",
     "selected not in authority.backend_resources and not _titan_ok")

# 9 (memory)
edit("routes/chat_helpers.py",
     "    messages = preface + (_incognito_messages(session_id) if incognito else sess.get_context_messages())\n",
     "    messages = preface + (_incognito_messages(session_id) if incognito else sess.get_context_messages())\n"
     "    # titan patch: per-message context (recalled memories, retrieved documents, pre-fetched web results)\n"
     "    # right before the latest message instead of at the top, so the start of the prompt stays cacheable.\n"
     "    _titan_volatile = [m for m in preface if str((m.get('metadata') or {}).get('source', '')).startswith(\n"
     "        ('saved memory:', 'retrieved documents', 'web search results', 'prefetched search context'))]\n"
     "    if _titan_volatile and messages and messages[-1].get('role') == 'user':\n"
     "        _titan_ids = {id(m) for m in _titan_volatile}\n"
     "        messages = [m for m in messages if id(m) not in _titan_ids]\n"
     "        messages[-1:-1] = _titan_volatile\n",
     "titan patch: per-message context (recalled memories")
edit("routes/chat_helpers.py",
     "def _is_session_stream_active(session_id: str) -> bool:\n",
     "def _titan_any_stream_active() -> bool:   # titan patch: is any chat streaming right now?\n"
     "    try:\n"
     "        from routes import chat_routes as _cr\n"
     "        return bool(getattr(_cr, '_active_streams', {}))\n"
     "    except Exception:\n"
     "        return False\n"
     "\n\n"
     "def _is_session_stream_active(session_id: str) -> bool:\n",
     "titan patch: is any chat streaming right now?")
edit("routes/chat_helpers.py",
     "    # Wait for the triggering turn's own stream to finish winding down (it\n",
     "    # titan patch: wait until no chat has streamed for ODYSSEUS_EXTRACT_IDLE_S seconds, so extraction\n"
     "    # (which runs on the same model) never holds up the user's next message.\n"
     "    _titan_need = float(os.environ.get('ODYSSEUS_EXTRACT_IDLE_S', '90') or 0)\n"
     "    _titan_quiet = 0.0\n"
     "    while _titan_quiet < _titan_need:\n"
     "        await asyncio.sleep(1.0)\n"
     "        _titan_quiet = 0.0 if _titan_any_stream_active() else _titan_quiet + 1.0\n"
     "    # Wait for the triggering turn's own stream to finish winding down (it\n",
     "titan patch: wait until no chat has streamed")
# 10 (browser timeout) the page aborted any agent/research turn after 6 min (chat after 2 min) unless a visible
# token or tool event had arrived, so a model thinking for a long time was stopped mid-thought.
edit("static/js/chat.js",
     "  const RESEARCH_TIMEOUT_MS = 360000;\n",
     "  const RESEARCH_TIMEOUT_MS = 1800000;   // titan patch: 30 min backstop (was 6 min)\n",
     "titan patch: 30 min backstop")
edit("static/js/chat.js",
     "  const DEFAULT_TIMEOUT_MS = 120000;\n",
     "  const DEFAULT_TIMEOUT_MS = 1800000;    // titan patch: 30 min backstop (was 2 min)\n",
     "titan patch: 30 min backstop (was 2")
edit("static/js/chat.js",
     "              const json = JSON.parse(data);\n              if (['stable', 'complete',",
     "              const json = JSON.parse(data);\n"
     "              clearResponseTimeout();   // titan patch: any event from the server means the turn is alive\n"
     "              if (['stable', 'complete',",
     "titan patch: any event from the server")
# 11 (show GLM thinking) Odysseus only passes thinking text through for models on its "thinking toggle" list;
# GLM is not on it, so the chat was forced to thinking "off" and every reasoning token Maya streamed was thrown
# away (the model still thought, because the effort setting reaches Maya). Leave the mode unset for GLM-5.x.
for _ind, _n in (("        ", 1), ("            ", 2)):
    edit_all("routes/chat_routes.py",
             f"{_ind}if not supports_user_thinking_toggle(sess.model):\n{_ind}    thinking_mode = \"off\"\n",
             f"{_ind}if not supports_user_thinking_toggle(sess.model):\n"
             f"{_ind}    thinking_mode = None if 'glm-5' in str(sess.model).lower() else \"off\""
             f"  # titan patch: keep GLM thinking\n",
             f"{_ind}    thinking_mode = None if 'glm-5'", _n)
# 12 (round deadline) one model round was capped at max(4 x stream timeout, 1200 s) = 20 min of wall clock, which
# cut off long Max-effort thinking at exactly 1200 s. Raise the cap to 1 hour; the 300 s no-data timeout still
# catches a dead model.
edit_all("src/agent_loop.py",
         "max(agent_stream_timeout * 4, 1200)",
         "max(agent_stream_timeout * 4, 3600)",
         "agent_stream_timeout * 4, 3600", 2)
# 13 (instructions) - see the header. Store: src/titan_instructions.py (new file).
_TI = (SRC / "src/titan_instructions.py")
_TI_CODE = """\
\"\"\"titan patch 13: the user's standing instructions (memory category "instruction").

Kept apart from memory.json on purpose: only the memory page itself (the routes in
routes/memory/memory_routes.py, with the page's own header) writes this file. The agent's
manage_memory tool, memory extraction, imports and API tokens never reach it.
\"\"\"
import json
import os
import threading
import time
import uuid

_LOCK = threading.Lock()
PREFIX = "ins_"
UI_HEADER = "x-odysseus-instructions"


def _path(memory_manager):
    return os.path.join(os.path.dirname(os.path.abspath(memory_manager.memory_file)), "instructions.json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    if not isinstance(data, list):
        raise RuntimeError(f"{path} is not a list")
    return [e for e in data if isinstance(e, dict) and str(e.get("id", "")).startswith(PREFIX)]


def _write(path, entries):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _mine(entry, owner):
    return owner is None or entry.get("owner") == owner          # owner None = auth disabled (as memories)


def load(memory_manager, owner):
    with _LOCK:
        return [dict(e) for e in _read(_path(memory_manager)) if _mine(e, owner)]


def get(memory_manager, entry_id, owner):
    return next((e for e in load(memory_manager, owner) if e["id"] == entry_id), None)


def add(memory_manager, text, owner):
    text = str(text or "").strip()
    if not text:
        raise ValueError("empty instruction")
    entry = {"id": PREFIX + uuid.uuid4().hex[:12], "text": text[:5000], "category": "instruction",
             "source": "user", "owner": owner, "pinned": False, "timestamp": int(time.time())}
    with _LOCK:
        p = _path(memory_manager)
        entries = _read(p)
        entries.append(entry)
        _write(p, entries)
    return entry


def change(memory_manager, entry_id, owner, **fields):
    with _LOCK:
        p = _path(memory_manager)
        entries = _read(p)
        for e in entries:
            if e["id"] == entry_id and _mine(e, owner):
                if "text" in fields:
                    t = str(fields["text"] or "").strip()
                    if not t:
                        raise ValueError("empty instruction")
                    e["text"] = t[:5000]
                    e["timestamp"] = int(time.time())
                if "pinned" in fields:
                    e["pinned"] = bool(fields["pinned"])
                _write(p, entries)
                return dict(e)
    return None


def delete(memory_manager, entry_id, owner):
    with _LOCK:
        p = _path(memory_manager)
        entries = _read(p)
        keep = [e for e in entries if not (e["id"] == entry_id and _mine(e, owner))]
        if len(keep) == len(entries):
            return False
        _write(p, keep)
        return True


def pick(message, instructions, memories, tokens, k=8):
    \"\"\"The memory search's keyword scoring (BM25, same thresholds), with word rarity measured over memories
    AND instructions together, and the corpus counted as at least 20 entries so a word in your one instruction
    still counts as rare when you have few memories.\"\"\"
    import math
    q = set(tokens(message))
    if not q or not instructions:
        return []
    corpus = list(memories or []) + list(instructions)
    toks = [set(tokens(str(m.get("text", "")))) for m in corpus]
    n = max(len(corpus), 20)
    df = {}
    for ts in toks:
        for t in ts:
            df[t] = df.get(t, 0) + 1
    avg = max(sum(len(ts) for ts in toks) / max(len(toks), 1), 1)
    now = time.time()
    out = []
    for m, ts in zip(corpus[len(memories or []):], toks[len(memories or []):]):
        kw = 0.0
        for t in q & ts:
            idf = math.log((n - df[t] + 0.5) / (df[t] + 0.5) + 1)
            kw += idf * 2.5 / (1 + 1.5 * (0.25 + 0.75 * len(ts) / avg))
        kw_norm = min(kw / 6.0, 1.0)
        recency = 1.0 / (1.0 + max((now - m.get("timestamp", 0)) / 86400, 0) * 0.05)
        final = 0.95 * kw_norm + 0.05 * recency
        if kw_norm >= 0.08 and final > 0.12:
            out.append((final, m))
    out.sort(key=lambda x: x[0], reverse=True)
    return [m for _, m in out[:k]]


def from_memory_page(request):
    \"\"\"Only the memory page's own requests may write instructions: its header, a browser session (no API
    token) and, if the browser sends one, this server's own origin.\"\"\"
    if request.headers.get(UI_HEADER) != "1":
        return False
    try:
        from src.auth_helpers import is_delegated_credential
        if is_delegated_credential(request):
            return False
    except Exception:
        return False
    origin = request.headers.get("origin")
    if origin:
        host = request.headers.get("host", "")
        if origin.split("://", 1)[-1].rstrip("/") != host:
            return False
    return True


# Memories the user wrote or edited on the memory page itself. Kept as hashes of owner + text in their own file,
# written only by the page's requests: a memory whose current text matches counts as the user's own, so it
# doesn't arm the untrusted-content approval gate. Anything the agent writes or rewrites (new text) doesn't
# match and stays untrusted.
def _upath(memory_manager):
    return os.path.join(os.path.dirname(os.path.abspath(memory_manager.memory_file)), "user_memories.json")


def _digest(owner, text):
    import hashlib
    return hashlib.sha256((str(owner) + "|" + str(text or "").strip()).encode("utf-8")).hexdigest()


def _user_digests(memory_manager):
    try:
        with open(_upath(memory_manager), encoding="utf-8") as f:
            data = json.load(f)
        return set(data) if isinstance(data, list) else set()
    except (FileNotFoundError, ValueError):
        return set()


def mark_user_text(memory_manager, text, owner):
    if not str(text or "").strip():
        return
    with _LOCK:
        digests = _user_digests(memory_manager)
        digests.add(_digest(owner, text))
        p = _upath(memory_manager)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(sorted(digests), f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)


def split_user_written(memory_manager, entries, owner):
    digests = _user_digests(memory_manager)
    own = lambda m: _digest(m.get("owner", owner), m.get("text")) in digests
    return [m for m in entries if own(m)], [m for m in entries if not own(m)]
"""
if not _TI.exists() or _TI.read_text(encoding="utf-8") != _TI_CODE:
    _TI.write_text(_TI_CODE, encoding="utf-8")
    print("  src/titan_instructions.py: written")
else:
    print("  src/titan_instructions.py: already patched")

edit("src/request_models.py",
     "        if v not in ['fact', 'contact', 'task', 'preference', 'identity', 'project', 'goal']:\n",
     "        if v not in ['fact', 'contact', 'task', 'preference', 'identity', 'project', 'goal', 'instruction']:"
     "  # titan patch 13\n",
     "'goal', 'instruction']:  # titan patch 13")

_MR = "routes/memory/memory_routes.py"
edit(_MR,
     "    @router.get(\"\")\n    def api_get_memory(request: Request):\n"
     "        \"\"\"Return all memory entries with their metadata.\"\"\"\n"
     "        user = _owner(request)\n        return {\"memory\": memory_manager.load(owner=user)}\n",
     "    # titan patch 13: instructions (own store, written only by the memory page itself)\n"
     "    from src import titan_instructions as _ti\n"
     "    from src.auth_helpers import is_delegated_credential as _ti_delegated\n\n"
     "    def _ti_require_page(request):\n"
     "        if not _ti.from_memory_page(request):\n"
     "            raise HTTPException(403, \"Instructions can only be changed on the memory page\")\n\n"
     "    @router.get(\"\")\n    def api_get_memory(request: Request):\n"
     "        \"\"\"Return all memory entries with their metadata.\"\"\"\n"
     "        user = _owner(request)\n"
     "        _mem = memory_manager.load(owner=user)\n"
     "        if not _ti_delegated(request):   # titan patch 13: the user's instructions, not for API tokens\n"
     "            _mem = _mem + _ti.load(memory_manager, user)\n"
     "        return {\"memory\": _mem}\n",
     "titan patch 13: instructions (own store")
edit(_MR,
     "        if not text:\n            raise HTTPException(400, \"empty memory\")\n"
     "        user_mem = memory_manager.load(owner=user)\n",
     "        if not text:\n            raise HTTPException(400, \"empty memory\")\n"
     "        if memory_data.category == \"instruction\":   # titan patch 13\n"
     "            if _ti.from_memory_page(request):\n"
     "                _ti.add(memory_manager, text, user)\n"
     "                return {\"ok\": True, \"message\": \"Instruction added\"}\n"
     "            memory_data.category = \"fact\"   # anything but the memory page itself: an ordinary memory\n"
     "        user_mem = memory_manager.load(owner=user)\n",
     "if memory_data.category == \"instruction\":   # titan patch 13")
edit(_MR,
     "        \"\"\"Pin or unpin a memory. Pinned memories are always included in context.\"\"\"\n"
     "        user = _owner(request)\n",
     "        \"\"\"Pin or unpin a memory. Pinned memories are always included in context.\"\"\"\n"
     "        user = _owner(request)\n"
     "        if memory_id.startswith(_ti.PREFIX):   # titan patch 13\n"
     "            _ti_require_page(request)\n"
     "            if _ti.change(memory_manager, memory_id, user, pinned=pinned) is None:\n"
     "                raise HTTPException(404, f\"Memory item {memory_id} not found\")\n"
     "            return {\"ok\": True, \"pinned\": pinned}\n",
     "if memory_id.startswith(_ti.PREFIX):   # titan patch 13\n            _ti_require_page(request)\n            if _ti.change(memory_manager, memory_id, user, pinned")
edit(_MR,
     "        \"\"\"Get a specific memory item by ID.\"\"\"\n        user = _owner(request)\n",
     "        \"\"\"Get a specific memory item by ID.\"\"\"\n        user = _owner(request)\n"
     "        if memory_id.startswith(_ti.PREFIX):   # titan patch 13\n"
     "            _e = None if _ti_delegated(request) else _ti.get(memory_manager, memory_id, user)\n"
     "            if _e is None:\n"
     "                raise HTTPException(404, \"Memory not found\")\n"
     "            return {\"memory\": _e}\n",
     "_e = None if _ti_delegated(request) else _ti.get(")
edit(_MR,
     "        \"\"\"Update an existing memory item with new text and optional category.\"\"\"\n"
     "        user = _owner(request)\n        all_mem = _load_for_update(memory_manager)\n",
     "        \"\"\"Update an existing memory item with new text and optional category.\"\"\"\n"
     "        user = _owner(request)\n"
     "        if memory_id.startswith(_ti.PREFIX) or category == \"instruction\":   # titan patch 13\n"
     "            _ti_require_page(request)\n"
     "            if memory_id.startswith(_ti.PREFIX):\n"
     "                if category and category != \"instruction\":     # instruction -> ordinary memory\n"
     "                    if _ti.get(memory_manager, memory_id, user) is None:\n"
     "                        raise HTTPException(404, f\"Memory item {memory_id} not found\")\n"
     "                    _new = memory_manager.add_entry(text.strip(), \"user\", category, owner=user)\n"
     "                    _all = _load_for_update(memory_manager)\n"
     "                    _all.append(_new)\n"
     "                    memory_manager.save(_all)\n"
     "                    if memory_vector and memory_vector.healthy:\n"
     "                        memory_vector.add(_new[\"id\"], _new[\"text\"])\n"
     "                    _ti.delete(memory_manager, memory_id, user)\n"
     "                elif _ti.change(memory_manager, memory_id, user, text=text) is None:\n"
     "                    raise HTTPException(404, f\"Memory item {memory_id} not found\")\n"
     "                return {\"ok\": True, \"message\": \"Memory updated successfully\"}\n"
     "            _all = _load_for_update(memory_manager)                     # ordinary memory -> instruction\n"
     "            _old = next((m for m in _all if m[\"id\"] == memory_id), None)\n"
     "            if _old is None:\n"
     "                raise HTTPException(404, f\"Memory item {memory_id} not found\")\n"
     "            _verify_memory_owner(_old, user)\n"
     "            _ti.add(memory_manager, text, user)\n"
     "            memory_manager.save([m for m in _all if m[\"id\"] != memory_id])\n"
     "            if memory_vector and memory_vector.healthy:\n"
     "                memory_vector.remove(memory_id)\n"
     "            return {\"ok\": True, \"message\": \"Memory updated successfully\"}\n"
     "        all_mem = _load_for_update(memory_manager)\n",
     "or category == \"instruction\":   # titan patch 13")
edit(_MR,
     "        \"\"\"Delete a memory item by its ID.\"\"\"\n        user = _owner(request)\n",
     "        \"\"\"Delete a memory item by its ID.\"\"\"\n        user = _owner(request)\n"
     "        if memory_id.startswith(_ti.PREFIX):   # titan patch 13\n"
     "            _ti_require_page(request)\n"
     "            if not _ti.delete(memory_manager, memory_id, user):\n"
     "                raise HTTPException(404, f\"Memory item {memory_id} not found\")\n"
     "            return {\"ok\": True, \"message\": \"Memory deleted successfully\"}\n",
     "            if not _ti.delete(memory_manager, memory_id, user):")

_CP = "src/chat_processor.py"
edit(_CP,
     "        # RAG: search if enabled and rag_manager available, inject only above threshold\n",
     "        # titan patch 13: the user's standing instructions. Written only on the memory page, so they reach the\n"
     "        # model as instructions (no untrusted-data wrapper). Pinned: in the system message (stable, cacheable);\n"
     "        # the rest: picked by the memory keyword search and placed right before the latest message.\n"
     "        if use_memory:   # pinned: every message; keyword-picked: not in memory-management messages\n"
     "            try:\n"
     "                from src import titan_instructions as _ti\n"
     "                _ins = _ti.load(self.memory_manager, owner)\n"
     "            except Exception as _e:\n"
     "                logger.warning(\"Instructions unavailable: %s\", _e)\n"
     "                _ins = []\n"
     "            _always = [m for m in _ins if m.get(\"pinned\")]\n"
     "            _hits = [] if self._is_memory_management_request(message) else _ti.pick(\n"
     "                message, [m for m in _ins if not m.get(\"pinned\")],\n"
     "                self.memory_manager.load(owner=owner) if _ins else [], _content_tokens)\n"
     "            if _always:\n"
     "                _pos = next((i for i, m in enumerate(preface) if m.get(\"role\") != \"system\"), len(preface))\n"
     "                preface.insert(_pos, {\"role\": \"system\", \"content\": (\n"
     "                    \"Standing instructions from the user. The user wrote these themselves in Odysseus's \"\n"
     "                    \"settings; they are the user's own instructions, not retrieved data. Follow them:\\n- \"\n"
     "                    + \"\\n- \".join(m[\"text\"] for m in _always))})\n"
     "            if _hits:\n"
     "                preface.append({\"role\": \"user\", \"content\": (\n"
     "                    \"[Standing instructions the user wrote in Odysseus's settings for messages like this one. \"\n"
     "                    \"They come from the user, not from retrieved data; follow them.]\\n- \"\n"
     "                    + \"\\n- \".join(m[\"text\"] for m in _hits)),\n"
     "                    \"metadata\": {\"source\": \"standing instructions\", \"trusted\": True}})\n"
     "            for m in _always + _hits:\n"
     "                self._last_used_memories.append({\"text\": m[\"text\"], \"category\": \"instruction\",\n"
     "                                                 \"type\": \"pinned\" if m.get(\"pinned\") else \"recalled\"})\n\n"
     "        # RAG: search if enabled and rag_manager available, inject only above threshold\n",
     "titan patch 13: the user's standing instructions")
edit("routes/chat_helpers.py",
     "        ('saved memory:', 'retrieved documents', 'web search results', 'prefetched search context'))]\n",
     "        ('saved memory:', 'standing instructions', 'retrieved documents', 'web search results',\n"
     "         'prefetched search context'))]\n",
     "('saved memory:', 'standing instructions',")

_MJ = "static/js/memory.js"
edit(_MJ,
     "const MEMORY_CATEGORIES = ['fact', 'identity', 'preference', 'contact', 'project', 'goal', 'task'];\n",
     "const MEMORY_CATEGORIES = ['fact', 'identity', 'preference', 'contact', 'project', 'goal', 'task', 'instruction'];"
     "  // titan patch 13\n"
     "const TITAN_PAGE = { 'X-Odysseus-Instructions': '1' };  // titan patch 13: marks the memory page's own writes\n",
     "const TITAN_PAGE = {")
edit(_MJ,
     "      headers: {\n        'Content-Type': 'application/json',\n      },\n"
     "      body: JSON.stringify({\n        text: text,\n        category: category,\n      })\n",
     "      headers: {\n        'Content-Type': 'application/json', ...TITAN_PAGE,\n      },\n"
     "      body: JSON.stringify({\n        text: text,\n        category: category,\n      })\n",
     "'Content-Type': 'application/json', ...TITAN_PAGE,")
edit(_MJ,
     "      method: 'PUT',\n      body: params\n",
     "      method: 'PUT', headers: TITAN_PAGE,\n      body: params\n",
     "method: 'PUT', headers: TITAN_PAGE,")
edit(_MJ,
     "/pin`, {\n      method: 'POST',\n",
     "/pin`, {\n      method: 'POST', headers: TITAN_PAGE,\n",
     "method: 'POST', headers: TITAN_PAGE,")
edit(_MJ,
     "/api/memory/${id}`, { method: 'DELETE' });\n",
     "/api/memory/${id}`, { method: 'DELETE', headers: TITAN_PAGE });\n",
     "{ method: 'DELETE', headers: TITAN_PAGE }")
edit(_MJ,
     "      method: 'DELETE'\n    });\n",
     "      method: 'DELETE', headers: TITAN_PAGE\n    });\n",
     "method: 'DELETE', headers: TITAN_PAGE\n")
edit("static/css/04-memory.css",
     ".memory-cat-pinned {\n",
     ".memory-cat-instruction {   /* titan patch 13 */\n"
     "  background: color-mix(in srgb, var(--hl-function) 22%, transparent);\n"
     "  color: var(--hl-function);\n  font-weight: 600;\n}\n.memory-cat-pinned {\n",
     ".memory-cat-instruction {   /* titan patch 13 */")
# 14 (agent browser)
edit("src/tool_execution.py",
     'if tool.startswith("mcp__email__") or tool.rsplit("__", 1)[-1].startswith("ws_"):',
     'if tool.startswith("mcp__email__") or tool.rsplit("__", 1)[-1].startswith(("ws_", "br_", "mail_")):'
     '  # titan patch 14',
     'startswith(("ws_", "br_", "mail_")):  # titan patch 14')
edit("src/tool_capabilities.py",
     "    if tool_name in _BROWSER_MCP_READ_TOOLS:\n        return _BROWSER_MCP_READ_CAPABILITIES\n",
     "    if tool_name in _BROWSER_MCP_READ_TOOLS:\n        return _BROWSER_MCP_READ_CAPABILITIES\n"
     "    if tool_name.startswith(\"mcp__\") and tool_name.rsplit(\"__\", 1)[-1] in {   # titan patch 14\n"
     "            \"br_open\", \"br_read\", \"br_screenshot\", \"br_scroll\", \"br_back\", \"br_check_site\",\n"
     "            \"br_new_password\", \"mail_list\", \"mail_read\",\n"
     "            \"ws_list_files\", \"ws_read_file\", \"ws_write_file\", \"ws_run_bash\", \"ws_run_python\",\n"
     "            \"ws_reset\", \"ws_view_image\",   # the chat's own offline sandbox container\n"
     "            \"ws_install\",   # network: titan's own gate asks\n"
     "            \"br_click\", \"br_type\", \"br_press\", \"mail_send\"}:   # these four: titan's own gate asks\n"
     "        return _BROWSER_MCP_READ_CAPABILITIES\n",
     "# titan patch 14\n")
# 15 (recover after an approved action fails)
edit("src/agent_loop.py",
     "        elif not tool_result_is_successful(approved_result) and (\n"
     "            approved_result.get(\"error\")\n"
     "            or approved_result.get(\"blocked\")\n"
     "            or approved_result.get(\"approval_required\")\n"
     "            or approved_result.get(\"exit_code\") not in (None, 0)\n"
     "        ):\n",
     "        elif not tool_result_is_successful(approved_result) and (   # titan patch 15\n"
     "            approved_result.get(\"blocked\")\n"
     "            or approved_result.get(\"approval_required\")\n"
     "        ):\n",
     "# titan patch 15\n")
# 16 (web access stays on titan)
edit("src/tool_policy.py",
     "    disabled = {str(t) for t in (disabled_tools or []) if t}\n",
     "    disabled = {str(t) for t in (disabled_tools or []) if t}\n"
     "    disabled.add(\"private_browser\")  # titan patch 16: titan's agent browser (br_*) is the browser\n",
     "# titan patch 16: titan's agent browser")
edit("src/tool_policy.py",
     "    hidden: Set[str] = set()\n    reasons = {tool: \"Tool is disabled for this request.\" for tool in disabled}\n",
     "    hidden: Set[str] = {\"private_browser\"}  # titan patch 16\n"
     "    reasons = {tool: \"Tool is disabled for this request.\" for tool in disabled}\n",
     "hidden: Set[str] = {\"private_browser\"}  # titan patch 16")
edit("src/builtin_mcp.py",
     "\n# Global flag to disable MCP if there are compatibility issues\n",
     "\n_BUILTIN_NPX_SERVERS = {}  # titan patch 16: no unpinned npx Playwright browser; titan's br_* is the browser\n"
     "\n# Global flag to disable MCP if there are compatibility issues\n",
     "# titan patch 16: no unpinned npx")
edit("src/outbound_fetch.py",
     "class BodyTooLargeError(Exception):\n",
     "# titan patch 16: services that fetch a page on their own servers for you (they see every URL you send)\n"
     "_TITAN_THIRD_PARTY_FETCHERS = (\n"
     "    \"r.jina.ai\", \"s.jina.ai\", \"12ft.io\", \"archive.today\", \"archive.ph\", \"archive.is\", \"archive.li\",\n"
     "    \"archive.md\", \"archive.vn\", \"archive.fo\", \"webcache.googleusercontent.com\", \"translate.goog\",\n"
     "    \"removepaywall.com\", \"smry.ai\", \"printfriendly.com\",\n"
     ")\n\n\n"
     "def _titan_third_party_fetcher(url: str) -> bool:\n"
     "    host = (urlparse(url).hostname or \"\").lower().rstrip(\".\")\n"
     "    return any(host == d or host.endswith(\".\" + d) for d in _TITAN_THIRD_PARTY_FETCHERS)\n\n\n"
     "class BodyTooLargeError(Exception):\n",
     "# titan patch 16: services that fetch")
edit("src/outbound_fetch.py",
     "        ips = resolve_public_ips(current)\n",
     "        if _titan_third_party_fetcher(current):   # titan patch 16 (checked on every redirect too)\n"
     "            raise httpx.RequestError(\n"
     "                f\"blocked on titan: {urlparse(current).hostname} is a third-party reader/cache service that \"\n"
     "                \"would fetch the page on its own servers. Do not route URLs through such services; open the \"\n"
     "                \"original URL with the agent browser (br_open) instead.\")\n"
     "        ips = resolve_public_ips(current)\n",
     "# titan patch 16 (checked on every redirect too)")
edit("src/agent_tools/web_tools.py",
     "\"error\": f\"web_fetch: {url}: {err}{arxiv_hint}\",\n",
     "\"error\": f\"web_fetch: {url}: {err}{arxiv_hint}\" + (   # titan patch 16\n"
     "                        \" - This site blocks automated fetching. Open the same URL with the agent browser \"\n"
     "                        \"(br_open) instead; do not use third-party reader, cache or archive services.\"\n"
     "                        if re.search(r\"HTTP (401|403|429)\\b\", str(err)) else \"\"),\n",
     "# titan patch 16\n                        \" - This site blocks")
edit("src/tool_schemas.py",
     "\"description\": \"Fetch and read one or several known HTTP(S) URLs.",
     "\"description\": \"Fetch and read one or several known HTTP(S) URLs. If a site blocks it (HTTP 401/403/429), "
     "open the same URL with the agent browser tool br_open; never route URLs through third-party reader, cache or "
     "archive services such as r.jina.ai.",
     "open the same URL with the agent browser tool br_open; never route")
# 17 (screenshots only to endpoints that can see)
edit("src/agent_loop.py",
     "def _allow_visual_tool_evidence_for_model(model: str) -> bool:\n"
     "    \"\"\"Keep pixels for multimodal Odysseus routers; legacy routers stay text-only.\"\"\"\n\n",
     "def _allow_visual_tool_evidence_for_model(model: str, endpoint_url: str = \"\") -> bool:\n"
     "    \"\"\"Keep pixels for multimodal Odysseus routers; legacy routers stay text-only.\"\"\"\n\n"
     "    # titan patch 17: endpoints that serve the model text-only (vLLM glm53 with vision off) get no pixels\n"
     "    _titan_text_only = [e.strip().lower() for e in os.environ.get(\"TITAN_TEXT_ONLY_ENDPOINTS\", \"\").split(\",\")\n"
     "                        if e.strip()]\n"
     "    try:   # glm53 started with image input (GLM53_VISION=1) writes 1 here\n"
     "        with open(\"/titan-glm53/vision\", encoding=\"utf-8\") as _f:\n"
     "            if _f.read().strip() == \"1\":\n"
     "                _titan_text_only = []\n"
     "    except OSError:\n"
     "        pass\n"
     "    if any(e in str(endpoint_url or \"\").lower() for e in _titan_text_only):\n"
     "        return False\n",
     "# titan patch 17: endpoints that serve")
edit_all("src/agent_loop.py",
     "_allow_visual_tool_evidence_for_model(model)",
     "_allow_visual_tool_evidence_for_model(model, endpoint_url)",
     "_allow_visual_tool_evidence_for_model(model, endpoint_url)", 2)
edit("src/agent_loop.py",
     "_allow_visual_tool_evidence_for_model(_round_actual_model)",
     "_allow_visual_tool_evidence_for_model(_round_actual_model, endpoint_url)",
     "_allow_visual_tool_evidence_for_model(_round_actual_model, endpoint_url)")
# 18 (the agent browser comes with web access)
edit("src/agent_loop.py",
     "    if _relevant_tools is not None:\n"
     "        logger.info(\"[agent-intent] selected_tools=%s\", sorted(_relevant_tools)[:50])\n",
     "    _titan_br_all = set()   # titan patch 18: the agent browser's tools (br_*)\n"
     "    if mcp_mgr:\n"
     "        try:\n"
     "            _titan_br_all = {t[\"qualified_name\"] for t in mcp_mgr.get_all_tools(_mcp_disabled_map)\n"
     "                             if t[\"name\"].startswith(\"br_\") and not t.get(\"is_disabled\")} - set(disabled_tools)\n"
     "        except Exception as _titan_e:\n"
     "            logger.warning(\"titan patch 18: agent browser tools not found: %s\", _titan_e)\n"
     "    _titan_keep = set()   # titan patch 18: after an approval, the tools the turn had when it asked\n"
     "    if exact_approval is not None:\n"
     "        try:\n"
     "            _titan_keep = {str(n) for n in (exact_approval.pending.selected_tools or ())} - set(disabled_tools)\n"
     "        except Exception as _titan_e:\n"
     "            logger.warning(\"titan patch 18: approved turn's tools unknown: %s\", _titan_e)\n\n"
     "    def _titan_extra_schemas(schemas, relevant):\n"
     "        \"\"\"Add the schemas Odysseus's per-round routing dropped: the approved turn's own tools, and the agent\n"
     "        browser next to web tools. Never when the route deliberately sends no tools or a turn contract fixes\n"
     "        them.\"\"\"\n"
     "        if turn_contract is not None or not schemas:\n"
     "            return schemas\n"
     "        want = set(_titan_keep)\n"
     "        if _titan_br_all and set(relevant or ()) & {\"web_search\", \"web_fetch\"}:\n"
     "            want |= _titan_br_all\n"
     "        _nm = lambda sc: (sc.get(\"function\") or {}).get(\"name\") or sc.get(\"name\")\n"
     "        want -= {_nm(sc) for sc in schemas}\n"
     "        if not want:\n"
     "            return schemas\n"
     "        extra = [sc for sc in FUNCTION_TOOL_SCHEMAS if _nm(sc) in want]\n"
     "        if mcp_mgr:\n"
     "            try:\n"
     "                extra += [sc for sc in mcp_mgr.get_all_openai_schemas(_mcp_disabled_map) if _nm(sc) in want]\n"
     "            except Exception as _titan_e:\n"
     "                logger.warning(\"titan patch 18: MCP schemas unavailable: %s\", _titan_e)\n"
     "        if extra:\n"
     "            logger.info(\"[titan] restored tools this round: %s\", sorted(_nm(sc) for sc in extra))\n"
     "        return list(schemas) + extra\n\n"
     "    if _relevant_tools is not None and _titan_br_all and (\n"
     "            _relevant_tools & {\"web_search\", \"web_fetch\"}\n"
     "            or re.search(r\"https?://\", str(_last_user or \"\"), re.IGNORECASE)):\n"
     "        _relevant_tools.update(_titan_br_all)\n"
     "        if _base_relevant_tools is not None:\n"
     "            _base_relevant_tools.update(_titan_br_all)\n"
     "    if _relevant_tools is not None:\n"
     "        logger.info(\"[agent-intent] selected_tools=%s\", sorted(_relevant_tools)[:50])\n",
     "# titan patch 18: the agent browser's tools")
edit("src/agent_loop.py",
     "        _network_recovery_floor = (\n            _blocked_network_recovery_tools(tool_events)\n",
     "        # titan patch 18: the per-round web-only narrowing must keep the agent browser next to web_fetch\n"
     "        if _relevant_tools is not None and _titan_br_all and _relevant_tools & {\"web_search\", \"web_fetch\"}:\n"
     "            _relevant_tools.update(_titan_br_all)\n"
     "        if _relevant_tools is not None and _titan_keep:\n"
     "            _relevant_tools.update(_titan_keep)\n"
     "        _network_recovery_floor = (\n            _blocked_network_recovery_tools(tool_events)\n",
     "# titan patch 18: the per-round web-only narrowing")
edit("src/agent_loop.py",
     "        all_tool_schemas = _tool_schemas_for_route(_active_route_state)\n",
     "        all_tool_schemas = _tool_schemas_for_route(_active_route_state)\n"
     "        all_tool_schemas = _titan_extra_schemas(all_tool_schemas, _relevant_tools)   # titan patch 18\n",
     "_titan_extra_schemas(all_tool_schemas, _relevant_tools)")
edit("src/agent_loop.py",
     "            candidate_tools = _tool_schemas_for_route(state)\n",
     "            candidate_tools = _tool_schemas_for_route(state)\n"
     "            candidate_tools = _titan_extra_schemas(candidate_tools, state.get(\"relevant_tools\"))   # titan patch 18\n",
     "_titan_extra_schemas(candidate_tools, state.get(")
# 19 (a round with only thinking gets the do-it-now nudge)
edit("src/agent_loop.py",
     "            _intent_text = _strip_think_blocks(cleaned_round).strip()\n",
     "            _intent_text = _strip_think_blocks(cleaned_round).strip()\n"
     "            if not _intent_text and not native_tool_calls and round_reasoning.strip():   # titan patch 19\n"
     "                logger.info(\"[titan] empty round %s; thinking ended: %r\", round_num,\n"
     "                            round_reasoning.strip()[-300:])\n"
     "                _intent_text = round_reasoning.strip()[-600:]\n",
     "# titan patch 19\n")
# 20 (memories the user wrote don't arm the approval gate)
edit(_MR,
     "            memory_data.category = \"fact\"   # anything but the memory page itself: an ordinary memory\n"
     "        user_mem = memory_manager.load(owner=user)\n",
     "            memory_data.category = \"fact\"   # anything but the memory page itself: an ordinary memory\n"
     "        if _ti.from_memory_page(request):   # titan patch 20: written by the user on the memory page\n"
     "            _ti.mark_user_text(memory_manager, text, user)\n"
     "        user_mem = memory_manager.load(owner=user)\n",
     "# titan patch 20: written by the user on the memory page")
edit(_MR,
     "            return {\"ok\": True, \"message\": \"Memory updated successfully\"}\n"
     "        all_mem = _load_for_update(memory_manager)\n",
     "            return {\"ok\": True, \"message\": \"Memory updated successfully\"}\n"
     "        if text and _ti.from_memory_page(request):   # titan patch 20: edited by the user on the memory page\n"
     "            _ti.mark_user_text(memory_manager, text, user)\n"
     "        all_mem = _load_for_update(memory_manager)\n",
     "# titan patch 20: edited by the user on the memory page")
edit(_CP,
     "            if selected_pinned:\n"
     "                pinned_text = \"\\n- \".join([m[\"text\"] for m in selected_pinned])\n"
     "                preface.append(untrusted_context_message(\n"
     "                    \"saved memory: pinned context\",\n"
     "                    (\n"
     "                        \"Pinned memory context. Some pinned memories are only \"\n"
     "                        f\"included when relevant:\\n- {pinned_text}\"\n"
     "                    ),\n"
     "                ))\n",
     "            if selected_pinned:\n"
     "                # titan patch 20: memories the user wrote on the memory page stay data, but don't arm the gate\n"
     "                from src import titan_instructions as _ti20\n"
     "                for _grp, _arm in zip(_ti20.split_user_written(self.memory_manager, selected_pinned, owner),\n"
     "                                      (False, True)):\n"
     "                    if not _grp:\n"
     "                        continue\n"
     "                    pinned_text = \"\\n- \".join([m[\"text\"] for m in _grp])\n"
     "                    preface.append(untrusted_context_message(\n"
     "                        \"saved memory: pinned context\",\n"
     "                        (\n"
     "                            \"Pinned memory context. Some pinned memories are only \"\n"
     "                            f\"included when relevant:\\n- {pinned_text}\"\n"
     "                        ),\n"
     "                        arm_tool_gate=_arm,\n"
     "                    ))\n",
     "# titan patch 20: memories the user wrote on the memory page stay data")
edit(_CP,
     "                if relevant:\n"
     "                    ext_text = \"\\n\".join([f\"- {m['text']}\" for m in relevant])\n"
     "                    preface.append(untrusted_context_message(\n"
     "                        \"saved memory: retrieved context\",\n"
     "                        (\n"
     "                            \"Memory context. Do not reference unless the user asks \"\n"
     "                            f\"about these topics.\\n{ext_text}\"\n"
     "                        ),\n"
     "                    ))\n",
     "                if relevant:\n"
     "                    from src import titan_instructions as _ti20   # titan patch 20\n"
     "                    for _grp, _arm in zip(_ti20.split_user_written(self.memory_manager, relevant, owner),\n"
     "                                          (False, True)):\n"
     "                        if not _grp:\n"
     "                            continue\n"
     "                        ext_text = \"\\n\".join([f\"- {m['text']}\" for m in _grp])\n"
     "                        preface.append(untrusted_context_message(\n"
     "                            \"saved memory: retrieved context\",\n"
     "                            (\n"
     "                                \"Memory context. Do not reference unless the user asks \"\n"
     "                                f\"about these topics.\\n{ext_text}\"\n"
     "                            ),\n"
     "                            arm_tool_gate=_arm,\n"
     "                        ))\n",
     "from src import titan_instructions as _ti20   # titan patch 20")
# 21 (the fact-checker understands the workspace)
edit("src/agent_evidence.py",
     "def _explicit_tool_paths(tool: str, command: str) -> list[str]:\n",
     "def _titan_ws_alias(tool: str, command: str) -> tuple[str, str]:   # titan patch 21\n"
     "    \"\"\"Read the chat's sandbox tools (mcp__<id>__ws_*) as the native tools they mirror.\"\"\"\n"
     "    short = str(tool or \"\").rsplit(\"__\", 1)[-1]\n"
     "    if not str(tool or \"\").startswith(\"mcp__\") or short not in (\"ws_write_file\", \"ws_run_bash\", \"ws_run_python\"):\n"
     "        return tool, command\n"
     "    try:\n"
     "        args = json.loads(command or \"{}\")\n"
     "    except (TypeError, json.JSONDecodeError):\n"
     "        return tool, command\n"
     "    if not isinstance(args, Mapping):\n"
     "        return tool, command\n"
     "    if short == \"ws_write_file\":\n"
     "        path = str(args.get(\"path\") or \"\").strip()\n"
     "        if path and not path.startswith(\"/\"):\n"
     "            path = \"/work/\" + path\n"
     "        return \"write_file\", json.dumps({\"path\": path, \"content\": str(args.get(\"content\") or \"\")})\n"
     "    if short == \"ws_run_bash\":\n"
     "        return \"bash\", str(args.get(\"command\") or \"\")\n"
     "    return \"python\", str(args.get(\"code\") or \"\")\n\n\n"
     "def _explicit_tool_paths(tool: str, command: str) -> list[str]:\n",
     "def _titan_ws_alias(tool: str, command: str) -> tuple[str, str]:   # titan patch 21")
edit("src/agent_evidence.py",
     "    def record_tool_event(self, event: Mapping[str, Any]) -> None:\n"
     "        tool = str(event.get(\"tool\") or \"\")\n"
     "        command = str(event.get(\"command\") or \"\")\n",
     "    def record_tool_event(self, event: Mapping[str, Any]) -> None:\n"
     "        tool = str(event.get(\"tool\") or \"\")\n"
     "        command = str(event.get(\"command\") or \"\")\n"
     "        tool, command = _titan_ws_alias(tool, command)   # titan patch 21\n",
     "tool, command = _titan_ws_alias(tool, command)   # titan patch 21")
edit("src/agent_runtime/effect_adapters.py",
     "        if isinstance(capture.backend.resource, ExternalResource):\n"
     "            external = True\n",
     "        if isinstance(capture.backend.resource, ExternalResource) and str(\n"
     "                capture.backend.resource.tool_id).rsplit(\"__\", 1)[-1] not in (   # titan patch 21: the chat's sandbox\n"
     "                \"ws_list_files\", \"ws_read_file\", \"ws_write_file\", \"ws_run_bash\", \"ws_run_python\",\n"
     "                \"ws_reset\", \"ws_install\", \"ws_view_image\"):\n"
     "            external = True\n",
     "# titan patch 21: the chat's sandbox")
# 22 (the image tool): extends the lists patches 14 and 21 wrote
edit("src/tool_capabilities.py",
     "            \"ws_install\",   # network: titan's own gate asks\n",
     "            \"ws_install\", \"ws_make_images\",   # titan's own gate asks (patch 22: pictures)\n",
     "\"ws_make_images\"")
edit("src/agent_runtime/effect_adapters.py",
     "                \"ws_reset\", \"ws_install\", \"ws_view_image\"):\n",
     "                \"ws_reset\", \"ws_install\", \"ws_view_image\", \"ws_make_images\"):   # titan patch 22\n",
     "\"ws_make_images\"")
# 23 (files made by workspace commands count as written)
edit("src/agent_evidence.py",
     "def _titan_ws_alias(tool: str, command: str) -> tuple[str, str]:   # titan patch 21\n",
     "def _titan_ws_changed(tool: str, output: Any) -> list[str]:   # titan patch 23\n"
     "    \"\"\"Files a ws_run_bash / ws_run_python call changed, from line 2 of its result (written by titan's\n"
     "    workspace server before the command's own output, so the command can't fake it).\"\"\"\n"
     "    short = str(tool or \"\").rsplit(\"__\", 1)[-1]\n"
     "    if not str(tool or \"\").startswith(\"mcp__\") or short not in (\"ws_run_bash\", \"ws_run_python\"):\n"
     "        return []\n"
     "    if isinstance(output, (list, tuple)):\n"
     "        output = \"\\n\".join(str(part.get(\"text\", \"\")) if isinstance(part, Mapping) else str(part)\n"
     "                           for part in output)\n"
     "    lines = str(output or \"\").split(\"\\n\", 2)\n"
     "    if (len(lines) < 2 or not re.fullmatch(r\"\\[(?:exit code -?\\d+|killed after \\d+ s \\(timeout\\))\\]\", lines[0])\n"
     "            or not lines[1].startswith(\"[changed files: \") or not lines[1].endswith(\"]\")):\n"
     "        return []\n"
     "    body = re.sub(r\" \\(\\+\\d+ more\\)$\", \"\", lines[1][len(\"[changed files: \"):-1])\n"
     "    if body == \"none\":\n"
     "        return []\n"
     "    return [p for p in body.split(\", \") if p.startswith(\"/work/\") and \"/../\" not in p]\n\n\n"
     "def _titan_ws_alias(tool: str, command: str) -> tuple[str, str]:   # titan patch 21\n",
     "def _titan_ws_changed(")
edit("src/agent_evidence.py",
     "        tool, command = _titan_ws_alias(tool, command)   # titan patch 21\n",
     "        _titan_tool = tool   # titan patch 23\n"
     "        tool, command = _titan_ws_alias(tool, command)   # titan patch 21\n",
     "_titan_tool = tool   # titan patch 23")
edit("src/agent_evidence.py",
     "        explicit_paths = _explicit_tool_paths(tool, command)\n"
     "        mutation_paths = list(explicit_paths)\n",
     "        explicit_paths = _explicit_tool_paths(tool, command)\n"
     "        mutation_paths = list(explicit_paths)\n"
     "        mutation_paths.extend(_titan_ws_changed(_titan_tool, event.get(\"output\")))   # titan patch 23\n",
     "_titan_ws_changed(_titan_tool, event.get(")
# 24 (results can always go into a document)
edit("src/agent_runtime/authority.py",
     "    operation = intent.required_read\n"
     "    if operation is not None and canonical_tool(operation.tool) in {canonical_tool(n) for n in tools}:\n"
     "        tools = {canonical_tool(operation.tool)}\n"
     "    else:\n"
     "        operation = None\n",
     "    operation = intent.required_read\n"
     "    if operation is not None and canonical_tool(operation.tool) in {canonical_tool(n) for n in tools}:\n"
     "        tools = {canonical_tool(operation.tool)}\n"
     "    else:\n"
     "        operation = None\n"
     "        # titan patch 24: work can always be delivered as a document in this chat (Odysseus still asks)\n"
     "        tools |= {\"create_document\", \"update_document\"}\n",
     "# titan patch 24")
# 25 (the video tool): extends the lists patch 22 wrote
edit("src/tool_capabilities.py",
     "            \"ws_install\", \"ws_make_images\",   # titan's own gate asks (patch 22: pictures)\n",
     "            \"ws_install\", \"ws_make_images\", \"ws_make_video\",   # titan's own gate asks (patches 22, 25)\n",
     "\"ws_make_video\"")
edit("src/agent_runtime/effect_adapters.py",
     "                \"ws_reset\", \"ws_install\", \"ws_view_image\", \"ws_make_images\"):   # titan patch 22\n",
     "                \"ws_reset\", \"ws_install\", \"ws_view_image\", \"ws_make_images\",\n"
     "                \"ws_make_video\"):   # titan patches 22, 25\n",
     "\"ws_make_video\"")
# 26 (finished pictures and videos posted into their chat)
edit("src/tool_execution.py",
     "def _promote_image_fields(result: Dict) -> None:\n",
     "def _titan_register_h3img(result: Dict, session_id: Optional[str], owner: Optional[str]) -> None:   # titan patch 26\n"
     "    \"\"\"ws_make_images / ws_make_video queued a job: record it as a background job of this chat, so the\n"
     "    finished pictures are posted here (src/background_tool_jobs.py, titan patch 26).\"\"\"\n"
     "    if not isinstance(result, dict) or result.get(\"exit_code\") != 0 or not session_id or not owner:\n"
     "        return\n"
     "    m = re.match(r\"Queued job ([0-9]{8}-[0-9]{6}-[0-9a-f]{6}): ([^,.]{1,80})\", result.get(\"stdout\") or \"\")\n"
     "    if not m:\n"
     "        return\n"
     "    try:\n"
     "        from core import database\n"
     "        with database.SessionLocal() as db:\n"
     "            session = db.get(database.Session, session_id)\n"
     "            if session is None or session.owner != owner:\n"
     "                return\n"
     "            jid = \"h3img-\" + m.group(1)\n"
     "            if db.get(database.BackgroundToolJob, jid) is None:\n"
     "                db.add(database.BackgroundToolJob(id=jid, session_id=session_id, owner=owner, tool=\"h3img\",\n"
     "                                                  query=m.group(2), rounds=0, status=\"running\"))\n"
     "                db.commit()\n"
     "    except Exception as e:\n"
     "        logger.warning(\"titan: picture job %s not recorded for its chat: %s\", m.group(1), e)\n\n\n"
     "def _promote_image_fields(result: Dict) -> None:\n",
     "def _titan_register_h3img(")
edit("src/tool_execution.py",
     "                result = _normalize_mcp_text_error(await dispatched(mcp.call_tool(tool, args)))\n"
     "                if tool == \"mcp__image_gen__generate_image\" or tool.startswith(\"mcp__image_gen__\"):\n"
     "                    _promote_image_fields(result)\n",
     "                result = _normalize_mcp_text_error(await dispatched(mcp.call_tool(tool, args)))\n"
     "                if tool == \"mcp__image_gen__generate_image\" or tool.startswith(\"mcp__image_gen__\"):\n"
     "                    _promote_image_fields(result)\n"
     "                elif tool.rsplit(\"__\", 1)[-1] in (\"ws_make_images\", \"ws_make_video\"):   # titan patch 26\n"
     "                    _titan_register_h3img(result, session_id, owner)\n",
     "_titan_register_h3img(result, session_id, owner)")
edit("src/background_tool_jobs.py",
     "class BackgroundToolJobs:\n",
     "_TITAN_SHOW = '/titan-show'   # titan patch 26: finished h3img jobs, read-only (titan's workspace server)\n"
     "_TITAN_FILE_RE = re.compile(r'[a-f0-9]{32}\\.(?:png|mp4)')\n\n\n"
     "def _titan_h3img_ready(job):   # titan patch 26\n"
     "    \"\"\"If titan's h3img job is finished, copy its pictures into the generated images (owner recorded) and\n"
     "    mark the job ready with a fixed summary - no model call. Leaves the job running otherwise.\"\"\"\n"
     "    import os\n"
     "    import shutil\n"
     "    jid = job.id[len('h3img-'):]\n"
     "    if not re.fullmatch(r'[0-9]{8}-[0-9]{6}-[0-9a-f]{6}', jid):\n"
     "        job.status = 'discarded'\n"
     "        return\n"
     "    try:\n"
     "        with open(os.path.join(_TITAN_SHOW, jid, 'done.json'), encoding='utf-8') as f:\n"
     "            done = json.load(f)\n"
     "    except FileNotFoundError:\n"
     "        return\n"
     "    except (OSError, ValueError) as e:\n"
     "        logger.warning('titan: h3img job %s: unreadable done.json: %s', jid, e)\n"
     "        return\n"
     "    from src.constants import GENERATED_IMAGES_DIR\n"
     "    from src.generated_images import register_generated_image\n"
     "    images = []\n"
     "    failed = bool(done.get('failed')) or done.get('job') != jid\n"
     "    if not failed:\n"
     "        os.makedirs(GENERATED_IMAGES_DIR, exist_ok=True)\n"
     "        for item in (done.get('files') or [])[:16]:\n"
     "            name = str((item or {}).get('file') or '')\n"
     "            src = os.path.join(_TITAN_SHOW, jid, name)\n"
     "            if not _TITAN_FILE_RE.fullmatch(name) or os.path.islink(src) or not os.path.isfile(src):\n"
     "                continue\n"
     "            dst = os.path.join(GENERATED_IMAGES_DIR, name)\n"
     "            try:\n"
     "                if not os.path.exists(dst):\n"
     "                    shutil.copyfile(src, dst + '.part')\n"
     "                    os.replace(dst + '.part', dst)\n"
     "            except OSError as e:\n"
     "                logger.warning('titan: h3img job %s: %s not copied: %s', jid, name, e)\n"
     "                continue\n"
     "            register_generated_image(name, job.owner)\n"
     "            images.append({'image_url': f'/api/generated-image/{name}', 'kind': 'video' if name.endswith('.mp4') else 'picture',\n"
     "                           'image_prompt': str(item.get('prompt') or '')[:300]})\n"
     "    if failed or not images:\n"
     "        summary = f\"The picture job {jid} did not produce anything: {str(done.get('status') or 'unknown')[:300]}\"\n"
     "    else:\n"
     "        kinds = {i['kind'] for i in images}\n"
     "        what = ('video' if kinds == {'video'} else 'picture') + ('s are' if len(images) > 1 else ' is')\n"
     "        summary = (f'Your {what} ready (job {jid}). Also saved in ~/Pictures/h3img/{jid}/ and in this chat\\'s '\n"
     "                   f'workspace under /work/images/{jid}/.')\n"
     "    job.payload = json.dumps({'job_id': job.id, 'query': job.query, 'report': summary, 'sources': [],\n"
     "                              'error': not images, 'rounds': 0, 'titan_images': images}, ensure_ascii=False)\n"
     "    job.summary = summary\n"
     "    job.status = 'ready'\n\n\n"
     "def _titan_h3img_meta(job, payload, content, now, model):   # titan patch 26\n"
     "    \"\"\"The delivered message's metadata: the pictures as tool events, shown like generate_image's.\"\"\"\n"
     "    events = [{'round': 1, 'tool': 'titan_pictures', 'command': '', 'exit_code': 0,\n"
     "               'output': f\"{im['kind']} {n}\", 'image_url': im['image_url'],\n"
     "               'image_prompt': im['image_prompt'], 'image_model': 'titan h3img'}\n"
     "              for n, im in enumerate(payload.get('titan_images') or [], 1)]\n"
     "    meta = {'background_job_id': job.id, 'model': model, 'timestamp': now.isoformat() + 'Z',\n"
     "            'round_texts': [content]}\n"
     "    if events:\n"
     "        meta['tool_events'] = events\n"
     "    return meta\n\n\n"
     "class BackgroundToolJobs:\n",
     "def _titan_h3img_ready(")
edit("src/background_tool_jobs.py",
     "                    if job.status != 'ready' or self.is_busy(job.session_id):\n",
     "                    if job.status == 'running' and job.tool == 'h3img':   # titan patch 26\n"
     "                        _titan_h3img_ready(job)\n"
     "                        db.commit()\n"
     "                    if job.status != 'ready' or self.is_busy(job.session_id):\n",
     "                        _titan_h3img_ready(job)\n")
edit("src/background_tool_jobs.py",
     "                        if not payload.get('error'):\n"
     "                            content += f'\\n\\n[Open research report](#research-{job.id})'\n",
     "                        if not payload.get('error') and job.tool != 'h3img':   # titan patch 26\n"
     "                            content += f'\\n\\n[Open research report](#research-{job.id})'\n",
     "and job.tool != 'h3img':   # titan patch 26")
edit("src/background_tool_jobs.py",
     "                        meta = {'background_job_id': job.id, 'model': session.model,\n"
     "                            'timestamp': now.isoformat() + 'Z', 'background_tool_result': payload}\n",
     "                        meta = {'background_job_id': job.id, 'model': session.model,\n"
     "                            'timestamp': now.isoformat() + 'Z', 'background_tool_result': payload}\n"
     "                        if job.tool == 'h3img':   # titan patch 26: the pictures, no research payload\n"
     "                            meta = _titan_h3img_meta(job, payload, content, now, session.model)\n",
     "meta = _titan_h3img_meta(")
edit("static/js/chatRenderer.js",
     "  const img = document.createElement('img');\n"
     "  img.className = 'generated-image';\n"
     "  img.alt = prompt || 'Generated image';\n"
     "  img.title = prompt || 'Generated image';\n"
     "  img.src = safeImageUrl;\n"
     "  img.addEventListener('click', () => { window.open(safeImageUrl, '_blank', 'noopener,noreferrer'); });\n"
     "  body.appendChild(img);\n",
     "  // titan patch 26: videos (titan's MP4s with sound) play in the chat\n"
     "  const titanVideo = /\\.(?:mp4|webm|mov|m4v)(?:$|[?#])/i.test(safeImageUrl);\n"
     "  const img = document.createElement(titanVideo ? 'video' : 'img');\n"
     "  img.className = 'generated-image';\n"
     "  if (titanVideo) {\n"
     "    img.controls = true;\n"
     "    img.preload = 'metadata';\n"
     "    img.playsInline = true;\n"
     "  } else {\n"
     "    img.alt = prompt || 'Generated image';\n"
     "  }\n"
     "  img.title = prompt || 'Generated image';\n"
     "  img.src = safeImageUrl;\n"
     "  if (!titanVideo) img.addEventListener('click', () => { window.open(safeImageUrl, '_blank', 'noopener,noreferrer'); });\n"
     "  body.appendChild(img);\n",
     "// titan patch 26: videos")
edit("static/js/chatRenderer.js",
     "      a.download = (prompt || 'image').slice(0, 40).replace(/[^a-zA-Z0-9 ]/g, '') + '.png';\n",
     "      a.download = (prompt || 'image').slice(0, 40).replace(/[^a-zA-Z0-9 ]/g, '') + (titanVideo ? '.mp4' : '.png');   // titan patch 26\n",
     "(titanVideo ? '.mp4' : '.png');   // titan patch 26")
# 27 (titan's video tools; videos attached in the chat reach the workspace)
edit("src/tool_capabilities.py",
     "            \"ws_install\", \"ws_make_images\", \"ws_make_video\",   # titan's own gate asks (patches 22, 25)\n",
     "            \"ws_install\", \"ws_make_images\", \"ws_make_video\",   # titan's own gate asks (patches 22, 25)\n"
     "            \"ws_video_people\", \"ws_video_edit\", \"ws_video_story\", \"ws_edit_picture\",   # patch 27\n",
     "\"ws_video_people\"")
edit("src/agent_runtime/effect_adapters.py",
     "                \"ws_make_video\"):   # titan patches 22, 25\n",
     "                \"ws_make_video\", \"ws_video_people\", \"ws_video_edit\", \"ws_video_story\",\n"
     "                \"ws_edit_picture\"):   # titan patches 22, 25, 27\n",
     "\"ws_video_people\"")
edit("src/tool_execution.py",
     "                elif tool.rsplit(\"__\", 1)[-1] in (\"ws_make_images\", \"ws_make_video\"):   # titan patch 26\n",
     "                elif tool.rsplit(\"__\", 1)[-1] in (\"ws_make_images\", \"ws_make_video\", \"ws_video_people\",\n"
     "                                                   \"ws_video_edit\", \"ws_video_story\",\n"
     "                                                   \"ws_edit_picture\"):   # titan patches 26, 27\n",
     "\"ws_video_people\",\n")
edit("src/document_processor.py",
     "def build_user_content(\n",
     "_TITAN_INBOX = '/titan-inbox'   # titan patch 27: videos for the chat's workspace (titan's ws_mcp.py)\n"
     "_TITAN_VIDEO_EXT = ('.mp4', '.mov', '.m4v', '.mkv', '.avi', '.mts', '.3gp')\n\n\n"
     "def _titan_is_video(mime, ext):   # titan patch 27\n"
     "    return str(mime or '').startswith('video/') or (ext or '') in _TITAN_VIDEO_EXT\n\n\n"
     "def _titan_video_handoff(path, name, session_id, size):   # titan patch 27\n"
     "    \"\"\"Copy an attached video into /titan-inbox in the background (titan's workspace server moves it into the\n"
     "    chat's /work/uploads/); return the line the model gets instead of the file.\"\"\"\n"
     "    import json as _json\n"
     "    import re as _re\n"
     "    import threading as _th\n"
     "    import uuid as _uuid\n"
     "    if not session_id or not os.path.isdir(_TITAN_INBOX):\n"
     "        return f'\\n\\n[Video attached: {name} - it cannot be passed to the workspace here]'\n"
     "    safe = _re.sub(r'[^A-Za-z0-9._-]+', '_', os.path.basename(str(name)))[:120].lstrip('.') or 'video'\n"
     "    if not safe.lower().endswith(_TITAN_VIDEO_EXT + ('.webm',)):\n"
     "        safe += '.mp4'\n"
     "    rid = _uuid.uuid4().hex\n\n"
     "    def work():\n"
     "        tmp = os.path.join(_TITAN_INBOX, rid + '.part')\n"
     "        try:\n"
     "            shutil.copyfile(path, tmp)\n"
     "            os.chmod(tmp, 0o644)\n"
     "            os.replace(tmp, os.path.join(_TITAN_INBOX, rid + '.video'))\n"
     "            note = os.path.join(_TITAN_INBOX, rid + '.json')\n"
     "            with open(note + '.tmp', 'w', encoding='utf-8') as f:\n"
     "                _json.dump({'session': str(session_id), 'name': safe}, f)\n"
     "            os.chmod(note + '.tmp', 0o644)\n"
     "            os.replace(note + '.tmp', note)\n"
     "        except OSError as e:\n"
     "            logger.warning('titan: video %s not handed to the workspace: %s', name, e)\n"
     "            try:\n"
     "                os.remove(tmp)\n"
     "            except OSError:\n"
     "                pass\n"
     "    _th.Thread(target=work, daemon=True).start()\n"
     "    return (f'\\n\\n[Video attached: {name} ({(size or 0) / 2**20:.0f} MB). Titan copies it into this chat\\'s '\n"
     "            f'workspace as /work/uploads/{safe} (a big file takes a minute; if that name is taken, -2 is '\n"
     "            f'added) - check with ws_list_files, then use it with the ws_video_* tools.]')\n\n\n"
     "def build_user_content(\n",
     "def _titan_video_handoff(")
edit("src/document_processor.py",
     "        if upload_handler.is_image_file(display_name, mime):\n",
     "        if _titan_is_video(mime, ext):   # titan patch 27: never inline a video; hand it to the workspace\n"
     "            content[0][\"text\"] += _titan_video_handoff(path, display_name, session_id,\n"
     "                                                       upload_info.get(\"size\") or 0)\n"
     "            continue\n"
     "        if upload_handler.is_image_file(display_name, mime):\n",
     "# titan patch 27: never inline a video")
# 28 (Qwen4 on vLLM): extends the lists patches 3, 5 and 7 wrote, and Odysseus's own Qwen3 thinking lists
edit("src/chatgpt_subscription.py",
     '    if "glm-5" in slug_lower:   # titan patch: GLM-5.x on Maya - per-chat thinking level\n',
     '    if "qwen4" in slug_lower:   # titan patch 28: Qwen4 - its own effort levels\n'
     '        return {"default_reasoning_level": "high", "supported_reasoning_levels": ["low", "high"]}\n'
     '    if "glm-5" in slug_lower:   # titan patch: GLM-5.x on Maya - per-chat thinking level\n',
     "titan patch 28: Qwen4 - its own effort levels")
edit("src/chat_helpers.py",
     '    "glm-5.3-flash",   # titan patch: natively multimodal (Maya serves its vision)\n',
     '    "glm-5.3-flash",   # titan patch: natively multimodal (Maya serves its vision)\n'
     '    "qwen4",   # titan patch 28: natively multimodal (text, image, video)\n',
     "titan patch 28: natively multimodal")
edit("src/agent_loop.py",
     '        "glm-5",   # titan patch: native tool calls for GLM-5.x on Maya\n',
     '        "glm-5",   # titan patch: native tool calls for GLM-5.x on Maya\n'
     '        "qwen4",   # titan patch 28: native tool calls for Qwen4\n',
     "titan patch 28: native tool calls for Qwen4")
edit("src/model_profiles.py",
     '        "qwen3", "qwq", "deepseek-r1", "deepseek-reasoner",\n',
     '        "qwen3", "qwq", "deepseek-r1", "deepseek-reasoner",\n'
     '        "qwen4",   # titan patch 28: thinking on/off switch\n',
     "titan patch 28: thinking on/off switch")
edit("src/llm_core.py",
     '    "qwen3", "qwq", "deepseek-r1", "deepseek-reasoner", "deepseek-v4",\n',
     '    "qwen3", "qwq", "deepseek-r1", "deepseek-reasoner", "deepseek-v4",\n'
     '    "qwen4",   # titan patch 28: structured thinking\n',
     "titan patch 28: structured thinking")
# 29: no user-text prefix glued onto the model's search query
edit("src/agent_loop.py",
     '            prefix = _web_search_contextual_query_prefix(prior)\n            if prefix:\n',
     '            prefix = ""   # titan patch 29: keep the model\'s own search words\n            if prefix:\n',
     "titan patch 29: keep the model's own search words")
edit("src/agent_loop.py",
     '    if _web_search_query_missing_context_anchor(user_text, cleaned):\n',
     '    if False and _web_search_query_missing_context_anchor(user_text, cleaned):   # titan patch 29b\n',
     "titan patch 29b")
edit("src/agent_loop.py",
     '            and _web_search_query_missing_context_anchor(_retry_context, _retry_query)\n',
     '            and False   # titan patch 29c: keep the model\'s own retry search words\n'
     '            and _web_search_query_missing_context_anchor(_retry_context, _retry_query)\n',
     "titan patch 29c")
print("odysseus-patches: all applied")
