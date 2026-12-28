"""titan patch 50: "thin" - titan's minimal agent loop (the race's control arm).

Plain OpenAI-compatible chat completions with native tool calls, streamed; no intent routing, no rewriting of the
model's calls, no finalizers. Tools, approvals and sandbox come from turn.py (exactly Odysseus's)."""
import asyncio
import json
import os

import httpx

from src.titan_harness.turn import sse

# titan patch 67/68: names of tools that change files / run things (built-in and titan's workspace tools)
WRITE_TOOLS = ("ws_write_file", "ws_edit_file", "write_file", "edit_file", "apply_patch")
RUN_TOOLS = ("ws_run_bash", "ws_run_python", "bash", "python")
NUDGE = ("[Automated harness note, not from the user] You changed files but have not run or tested them since the "
         "last change. Run a quick test of what you built now and fix what fails; then give your answer.")


def _short(name):
    return str(name or "").split("__")[-1]


# titan patch 69: read-only tools that may run at the same time when one reply asks for several
PARALLEL_SAFE = ("web_search", "web_fetch", "br_read", "br_screenshot", "ws_read_file", "ws_list_files",
                 "ws_view_image", "read_file", "ls", "glob", "grep", "pdf_extract", "extract_text", "inspect_media",
                 "youtube_tool")


def _parallel_on():
    try:
        from src.settings import get_setting
        return str(get_setting("titan_parallel_reads", False)).strip().lower() in ("1", "true", "on")
    except Exception:  # noqa: BLE001
        return False


def _batches(turn, calls):
    """titan patch 69: split one reply's calls (in order) into batches; a batch of more than one call runs at once.
    A call joins a parallel batch only if (1) its name is a read-only tool (PARALLEL_SAFE), (2) the approval gate
    allows it right now, and (3) - unless it is the batch's first call - its capabilities can't be blocked by results
    of the calls before it (no POST_EXTERNAL_BLOCKED_EFFECTS: serial execution would decide it the same way).
    Everything else (writes, installs, clicks, mail, ask_user, approvals) runs alone, in order."""
    from src.tool_capabilities import POST_EXTERNAL_BLOCKED_EFFECTS, capabilities_for_action
    out = []
    for c in calls:
        name = c["name"]
        args = c["args"] or "{}"
        safe = _short(name) in PARALLEL_SAFE and not (getattr(turn, "plan_mode", False) and name.startswith("mcp__"))
        if safe:
            try:
                safe = turn.security.decision_for(name, args).allowed
            except Exception:  # noqa: BLE001
                safe = False
        stable = False
        if safe:
            try:
                caps = capabilities_for_action(name, args)
                stable = caps.known and not (caps.effects & POST_EXTERNAL_BLOCKED_EFFECTS)
                from src.titan_egress import is_egress_tool  # titan patch 70: br_open's decision depends on earlier results
                stable = stable and not is_egress_tool(name)
            except Exception:  # noqa: BLE001
                stable = False
        if safe and out and out[-1]["parallel"] and stable:
            out[-1]["calls"].append(c)
        else:
            out.append({"parallel": safe, "calls": [c]})
    return out


# titan patch 76: long turns without a hard 20-step wall, but stop a turn that makes no progress
CONTINUE = ("[Automated harness note, not from the user] Your reply was cut off at the output limit. Continue exactly "
            "where it stopped - no repetition, no recap.")
CUT_CALL = ("[Automated harness note] This call was cut off at the output limit before its arguments were complete, so "
            "it did NOT run. Do the same in smaller parts (e.g. write the first part of the file, then append the rest "
            "with further calls).")
REPEAT_NOTE = ("\n[Automated harness note] You made this exact call {n} times and got the same result; repeating it "
               "won't change anything. Do something different, or stop and tell the user what is blocking you.")
FAIL_NOTE = ("[Automated harness note, not from the user] Your last {n} steps all failed. Step back: re-read the errors, "
             "check your assumptions, and try a different approach - or tell the user what is blocking you.")
STALL_STOP = ("[Automated harness note, not from the user] This turn is stopped: the last steps made no progress "
              "(repeated calls / failures). Tell the user plainly what you did, what works, and what is blocking you.")
MAX_CONTINUES, REPEAT_WARN, REPEAT_STOP, FAIL_WARN, FAIL_STOP = 3, 3, 5, 6, 10
COMPACT_AT, KEEP_RECENT_TOOLS, SHORT_OVER = 0.6, 8, 1500


def _round_limit(turn):
    """titan patch 76: steps per message. Setting titan_agent_max_rounds (default 150; 0 = Odysseus's agent_max_rounds,
    which saved settings files keep at its old default of 20). Progress checks stop a stuck turn long before."""
    try:
        from src.settings import get_setting
        n = int(get_setting("titan_agent_max_rounds", 150) or 0)
    except Exception:  # noqa: BLE001
        n = 150
    return max(1, min(500, n)) if n > 0 else turn.max_rounds


def _sig(c, outcome_text):
    """titan patch 76: (tool, normalized args, result) - the same call with the same result means no progress."""
    try:
        args = json.dumps(json.loads(c["args"] or "{}"), sort_keys=True)
    except ValueError:
        args = c["args"] or ""
    return (_short(c["name"]), args, hash(outcome_text or ""))


def _args_complete(c):
    try:
        json.loads(c["args"] or "{}")
        return True
    except ValueError:
        return False


def _estimate(messages):
    """titan patch 77: token estimate of the request after trimming (Odysseus's estimator; ~4 chars/token fallback)."""
    try:
        from src.model_context import estimate_tokens
        return int(estimate_tokens(messages))
    except Exception:  # noqa: BLE001
        return sum(len(json.dumps(m, ensure_ascii=False)) for m in messages) // 4


def _context_size(turn):
    try:
        from src.model_context import budget_context_for_model
        return int(budget_context_for_model(turn.endpoint_url, turn.model, fallback=0) or 0)
    except Exception:  # noqa: BLE001
        return 0


def _shorten(text, head=800, tail=500):
    """titan patch 76: keep the first and last lines of a tool output (whole lines, ~head/~tail characters of the
    OUTPUT itself - the untrusted-data wrapper around it is kept intact and not counted)."""
    from src.prompt_security import GUARD_CLOSE, GUARD_OPEN
    pre, body, post = "", text, ""
    if GUARD_OPEN in text and text.rstrip().endswith(GUARD_CLOSE):
        a = text.index(GUARD_OPEN) + len(GUARD_OPEN) + 1
        if text[a:].startswith("Source: "):
            a = text.index("\n", a) + 1
        b = text.rstrip().rindex(GUARD_CLOSE)
        pre, body, post = text[:a], text[a:b].rstrip("\n"), "\n" + text[b:]
    lines = body.split("\n")
    top, n = [], 0
    while lines and n + len(lines[0]) <= head:
        n += len(lines[0]) + 1
        top.append(lines.pop(0))
    bottom, n = [], 0
    while lines and n + len(lines[-1]) <= tail:
        n += len(lines[-1]) + 1
        bottom.insert(0, lines.pop())
    if not lines:
        return text
    if not top and not bottom:                      # one huge line: cut by characters
        top, bottom, lines = [body[:head]], [body[-tail:]], [body[head:-tail]]
    cut = "\n".join(lines)
    note = (f"[... {len(lines)} lines ({len(cut)} characters) of this older tool output removed to save context; "
            "re-run the command or re-read the file if you need them ...]")
    return pre + "\n".join(top + [note] + bottom) + post


def compact(messages, keep=KEEP_RECENT_TOOLS, over=SHORT_OVER):
    """titan patch 76 (layer 1 of 2): when the context fills up, shorten the outputs of older tool calls to their first
    and last lines; the model's own messages and the newest results stay whole. Returns how many were shortened."""
    tools = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    n = 0
    for i in tools[:-keep] if keep else tools:
        c = messages[i].get("content")
        if isinstance(c, str) and len(c) > over and "of this older tool output removed" not in c:
            short = _shorten(c)
            if short != c:
                messages[i]["content"] = short
                n += 1
    return n


SUMMARIZE_AT, KEEP_RECENT_ROUNDS = 0.85, 6
STEP_SUMMARY_PROMPT = """You are summarizing the earlier steps of an AI agent's current task so it can continue with less context. The agent will see only your summary plus its most recent steps, so anything you leave out is gone.

Use exactly this format:

### Task
The user's request for this task in one or two sentences, with every concrete requirement (names, sizes, formats, constraints).

### Done so far
- One bullet per meaningful step: files created/changed (full paths and what is in them), commands run and their result, tests and whether they passed.
- Errors met and how they were fixed (or that they are still open).

### Current state
What exists and works right now; what the last steps were doing.

### Open problems
- Failures, bugs or unknowns not solved yet (exact error messages where useful). Write "none" if none.

### Next steps
- What remains, in order.

### Key facts
- Exact values the agent must not lose: paths, file names, ports, URLs, function/variable names, versions, settings, user preferences.

Be dense and specific; no pleasantries. At most about 1200 words."""


def _render_steps(msgs):
    """titan patch 77: the steps as text for the summarizer - including the tool CALLS (name + arguments; long values
    shortened), which Odysseus's compactor drops because they have no text content, and tool outputs as first+last
    lines (where errors and results are) instead of only their first 2000 characters."""
    out = []
    for m in msgs:
        role = m.get("role")
        c = m.get("content")
        if role == "assistant":
            if isinstance(c, str) and c.strip():
                out.append(f"AGENT: {c.strip()[:3000]}")
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                    args = {k: (v if not isinstance(v, str) or len(v) <= 300 else v[:200] + f"...<{len(v)} chars>")
                            for k, v in args.items()} if isinstance(args, dict) else args
                    args = json.dumps(args, ensure_ascii=False)
                except ValueError:
                    args = (fn.get("arguments") or "")[:300]
                out.append(f"AGENT CALLED {fn.get('name')}({args})")
        elif role == "tool":
            out.append("RESULT: " + _shorten(c if isinstance(c, str) else str(c), head=1200, tail=1200))
        elif role == "user":
            text = c if isinstance(c, str) else " ".join(p.get("text", "") for p in c if isinstance(p, dict))
            if "images returned by the tool calls" in text:
                n = sum(1 for p in c if isinstance(p, dict) and p.get("type") == "image_url") if isinstance(c, list) else 0
                out.append(f"[{n} image(s) shown to the agent]")
            else:
                out.append(f"NOTE: {text.strip()[:1500]}")
    return "\n\n".join(out)


def _round_starts(messages, first):
    """indexes (>= first) where a round starts: an assistant message (its tool messages and image note follow it)."""
    return [i for i in range(first, len(messages)) if messages[i].get("role") == "assistant"]


async def summarize_steps(turn, messages, first, keep=KEEP_RECENT_ROUNDS):
    """titan patch 77 (layer 2 of 2): when trimming old tool outputs isn't enough, replace this turn's older rounds
    (messages[first:cut]) by one structured summary written by the same model; the newest `keep` rounds stay whole.
    `first` = index of the first message of this turn's steps (after the user's request). The summary goes in as a
    user-role note, so the system prompt stays byte-identical. Returns True if it summarized; on any failure (no
    answer, empty, no structure) nothing changes."""
    starts = _round_starts(messages, first)
    if len(starts) <= keep:
        return False
    cut = starts[-keep]
    older = messages[first:cut]
    body = {"model": turn.model, "stream": False, "temperature": 0.2, "max_tokens": 4096,
            "thinking_token_budget": 1024,      # thinking must not eat the summary (Odysseus's: 1024 incl. thinking)
            "messages": [{"role": "system", "content": STEP_SUMMARY_PROMPT},
                         {"role": "user", "content": _render_steps(older)}]}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(900, connect=15)) as client:
            r = await client.post(turn.chat_url(), json=body, headers=turn.headers)
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        summary = (msg.get("content") or "").strip()
    except Exception:  # noqa: BLE001
        return False
    if "### Done so far" not in summary or len(summary) < 200:
        return False
    note = {"role": "user", "content": "[Automated harness note, not from the user] Your earlier steps in this task "
            f"({len(_round_starts(messages, first)) - keep} rounds) were replaced by this summary to save context; "
            "the files and results they produced still exist - re-read or re-run anything you need.\n\n" + summary}
    messages[first:cut] = [note]
    return True


def _options():
    """titan patch 67/68 settings: (per-round thinking budget or 0 = off, test nudge on?)"""
    try:
        from src.settings import get_setting
        budget = int(get_setting("titan_round_thinking_budget", 0) or 0)
        nudge = str(get_setting("titan_test_nudge", False)).strip().lower() in ("1", "true", "on")
    except Exception:  # noqa: BLE001
        return 0, False
    return max(0, budget), nudge




RUNAWAY_CAP = 32768   # titan patch 72: per-call output cap when the user set none (largest whole turn so far: 26K)


def _runaway_cap_fits(turn, messages, tools):
    """titan patch 72: True if the context has room for RUNAWAY_CAP output tokens (vLLM rejects a max_tokens that
    doesn't fit, so near the end of the context no cap is sent and the context itself is the bound)."""
    try:
        from src.generation_budget import fit_output_token_budget
        from src.model_context import budget_context_for_model
        ctx = int(budget_context_for_model(turn.endpoint_url, turn.model, fallback=0) or 0)
        return ctx > 0 and fit_output_token_budget(RUNAWAY_CAP, ctx, messages, tools) >= RUNAWAY_CAP
    except Exception:  # noqa: BLE001
        return False


def max_images():
    """titan patch 75: images per request (vLLM's --limit-mm-per-prompt; Odysseus's loop uses 3 for the same reason)."""
    try:
        return max(1, min(16, int(os.environ.get("ODYSSEUS_MAX_VISUAL_EVIDENCE_FRAMES", "3"))))
    except ValueError:
        return 3


def visual_message(images):
    """titan patch 75: the round's tool images as one guarded (untrusted) user message."""
    from src.prompt_security import GUARD_CLOSE, GUARD_OPEN, UNTRUSTED_CONTEXT_HEADER
    note = (f"{UNTRUSTED_CONTEXT_HEADER}\n{GUARD_OPEN}\nSource: images returned by the tool calls above "
            f"({len(images)}). Judge them as they look, not as you intended them.\n{GUARD_CLOSE}")
    return {"role": "user", "content": [{"type": "text", "text": note}, *images]}


def prune_images(messages, limit):
    """titan patch 75: tool images count against the server's per-request image limit after the user's own images
    (which are never touched); only the newest tool images that fit stay, older ones become a short text note."""
    def _imgs(m):
        c = m.get("content")
        return sum(1 for p in c if isinstance(p, dict) and p.get("type") == "image_url") if isinstance(c, list) else 0
    budget = limit - sum(_imgs(m) for m in messages if not _is_visual(m))
    seen = 0
    for i in range(len(messages) - 1, -1, -1):
        if not _is_visual(messages[i]):
            continue
        parts = []
        for part in reversed(messages[i]["content"]):
            if isinstance(part, dict) and part.get("type") == "image_url":
                seen += 1
                if seen > budget:
                    part = {"type": "text", "text": "[earlier image removed to stay within the image limit]"}
            parts.append(part)
        messages[i]["content"] = list(reversed(parts))


def _is_visual(m):
    c = m.get("content")
    return isinstance(c, list) and bool(c) and isinstance(c[0], dict) and "images returned by the tool calls" in str(
        c[0].get("text", ""))


def strip_images(messages):
    """titan patch 75: replace every tool image in the request by a note (server without image input). Returns how
    many were removed. The user's own images are left alone (that is Odysseus's business, patch 17)."""
    n = 0
    for m in messages:
        if _is_visual(m):
            parts = []
            for p in m["content"]:
                if isinstance(p, dict) and p.get("type") == "image_url":
                    n += 1
                    p = {"type": "text", "text": "[image not shown: this model runs without image input, so you can't "
                                                 "see it - check it with code instead]"}
                parts.append(p)
            m["content"] = parts
    return n


async def _complete(turn, messages, tools, emit, thinking_budget=None):
    """One streamed model call. Calls emit(chunk) for UI chunks; returns (text, tool_calls, usage).
    titan patch 75: if the server refuses images (text-only model), they are removed and the call is retried once."""
    try:
        return await _complete_once(turn, messages, tools, emit, thinking_budget)
    except RuntimeError as e:
        if "HTTP 400" in str(e) and "image" in str(e).lower() and strip_images(messages):
            turn._can_see = False              # no more pixels this turn; tool results say so instead
            return await _complete_once(turn, messages, tools, emit, thinking_budget)
        raise


async def _complete_once(turn, messages, tools, emit, thinking_budget=None):
    body = {"model": turn.model, "messages": messages, "stream": True, "stream_options": {"include_usage": True}}
    if thinking_budget is not None:
        # titan patch 67: vLLM's per-request thinking budget (sampler only: the prompt and its cache stay the same)
        body["thinking_token_budget"] = thinking_budget
    if turn.max_tokens:
        body["max_tokens"] = turn.max_tokens
    elif _runaway_cap_fits(turn, messages, tools):
        # titan patch 72: no user limit -> still stop one runaway reply (12-27: a looping tool call streamed for 2.6 h,
        # ~230K tokens, to the end of the context). Only when more than the cap is left; otherwise the context bounds it.
        body["max_tokens"] = RUNAWAY_CAP
    if tools:
        body["tools"] = tools
    if turn.temperature is not None:
        body["temperature"] = turn.temperature
    if turn.reasoning_effort:
        body["reasoning_effort"] = turn.reasoning_effort
    text, calls, usage, finish = "", {}, {}, None
    async with httpx.AsyncClient(timeout=httpx.Timeout(1200, connect=15)) as client:
        async with client.stream("POST", turn.chat_url(), json=body, headers=turn.headers) as r:
            if r.status_code != 200:
                raise RuntimeError(f"model HTTP {r.status_code}: {(await r.aread())[:300]!r}")
            async for line in r.aiter_lines():
                if not line.startswith("data: ") or line.strip() == "data: [DONE]":
                    continue
                try:
                    d = json.loads(line[6:])
                except ValueError:
                    continue
                usage = d.get("usage") or usage
                for c in d.get("choices") or []:
                    finish = c.get("finish_reason") or finish
                    dl = c.get("delta") or {}
                    th = dl.get("reasoning_content") or dl.get("reasoning")
                    if th or dl.get("content") or dl.get("tool_calls"):
                        turn.token_seen()
                    if th:
                        await emit(sse({"delta": th, "thinking": True}))
                    if dl.get("content"):
                        text += dl["content"]
                        await emit(sse({"delta": dl["content"]}))
                    for tc in dl.get("tool_calls") or []:
                        slot = calls.setdefault(tc.get("index", 0), {"id": None, "name": "", "args": ""})
                        slot["id"] = tc.get("id") or slot["id"]
                        fn = tc.get("function") or {}
                        slot["name"] += fn.get("name") or ""
                        slot["args"] += fn.get("arguments") or ""
    usage = dict(usage, finish_reason=finish)   # titan patch 76: "length" = cut off at max_tokens
    return text, [calls[k] for k in sorted(calls)], usage


async def stream(turn):
    import asyncio
    q = asyncio.Queue()
    DONE = object()

    async def emit(chunk):
        await q.put(chunk)

    async def run():
        try:
            async for chunk in _loop(turn, emit):
                await q.put(chunk)
        except Exception as e:  # noqa: BLE001
            await q.put(sse({"type": "error", "message": f"agent backend error: {type(e).__name__}: {e}"}))
        finally:
            await q.put(DONE)

    task = asyncio.create_task(run())
    try:
        while True:
            item = await q.get()
            if item is DONE:
                break
            yield item
    finally:
        task.cancel()
    yield "data: [DONE]\n\n"


async def _loop(turn, emit):
    tools = turn.schemas()
    messages = [{"role": "system", "content": turn.system_prompt()}] + turn.history
    async for item in turn.run_approved():
        if isinstance(item, dict):
            if item.get("end"):          # the approved action was rejected: the turn ends here (as Odysseus's loop)
                yield turn.metrics(backend="thin", rounds=0, tool_calls=1, approved_action_rejected=True)
                return
            messages.append({"role": "user", "content": item["text"]})
        else:
            yield item
    tokens_in = tokens_out = calls_n = last_in = 0
    round_budget, nudge_on = _options()
    routine = False          # titan patch 67: the previous round's tools all worked -> a routine follow-up step
    dirty = nudged = False   # titan patch 68: files changed since the last run/test; the nudge was sent
    budgets = []
    max_rounds = _round_limit(turn)                       # titan patch 76
    steps_from = len(messages)                            # titan patch 77: this turn's steps start here
    summarized = 0
    ctx = _context_size(turn)
    continues, sigs, fail_streak, fail_warned, stop, compacted = 0, [], 0, False, None, 0
    for rnd in range(1, max_rounds + 1):
        if rnd > 1:
            yield sse({"type": "agent_step", "round": rnd})
        budget = round_budget if (round_budget and routine) else None
        budgets.append(budget)
        text, calls, usage = await _complete(turn, messages, tools, emit, thinking_budget=budget)
        tokens_in += usage.get("prompt_tokens") or 0
        tokens_out += usage.get("completion_tokens") or 0
        last_in = usage.get("prompt_tokens") or last_in
        cut = usage.get("finish_reason") == "length"
        if not calls and cut and continues < MAX_CONTINUES and rnd < max_rounds:
            # titan patch 76: a reply cut off at max_tokens continues instead of ending the turn half-written
            continues += 1
            messages.append({"role": "assistant", "content": text or ""})
            messages.append({"role": "user", "content": CONTINUE})
            yield sse({"type": "agent_step", "round": rnd, "note": "continuing a reply that hit the output limit"})
            continue
        if not calls:
            if nudge_on and dirty and not nudged and rnd < max_rounds:
                # titan patch 68: it wants to finish without having tested its latest changes -> one nudge
                nudged = True
                messages.append({"role": "assistant", "content": text or ""})
                messages.append({"role": "user", "content": NUDGE})
                yield sse({"type": "agent_step", "round": rnd, "note": "testing before finishing"})
                routine = False
                continue
            yield turn.metrics(backend="thin", rounds=rnd, tool_calls=calls_n, input_tokens=tokens_in,
                               output_tokens=tokens_out, last_input_tokens=last_in, test_nudged=nudged,
                               round_thinking_budgets=budgets if round_budget else None,
                               continued=continues or None, compacted=compacted or None,
                               summarized=summarized or None)
            return
        messages.append({"role": "assistant", "content": text or None, "tool_calls": [
            {"id": c["id"] or f"call_{rnd}_{i}", "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
            for i, c in enumerate(calls)]})
        all_ok = True
        for i, c in enumerate(calls):
            c["_cid"] = c["id"] or f"call_{rnd}_{i}"
            c["_cut"] = cut and not _args_complete(c)     # titan patch 76: cut off mid-arguments -> don't run it
        groups = (_batches(turn, calls) if _parallel_on() and len(calls) > 1 and not any(c["_cut"] for c in calls)
                  else [{"parallel": False, "calls": [c]} for c in calls])
        round_images = []
        for g in groups:
            if len(g["calls"]) > 1:
                # titan patch 69: run the batch at once; stream and record the results in the original call order
                async def _collect(c):
                    chunks, out = [], None
                    async for item in turn.run_tool(c["name"], c["args"] or "{}", rnd, c["_cid"]):
                        if isinstance(item, dict):
                            out = item
                        else:
                            chunks.append(item)
                    return chunks, out
                tasks = [asyncio.create_task(_collect(c)) for c in g["calls"]]
                done = await asyncio.gather(*tasks)
                pairs = [(c, ch, out) for c, (ch, out) in zip(g["calls"], done)]
            else:
                pairs = [(g["calls"][0], None, None)]
            for c, chunks, outcome in pairs:
                cid = c["_cid"]
                calls_n += 1
                if c["_cut"]:
                    outcome = {"text": CUT_CALL, "ok": False}
                    yield sse({"type": "agent_step", "round": rnd, "note": "a tool call was cut off at the output limit"})
                elif chunks is not None:
                    for item in chunks:
                        yield item
                else:
                    async for item in turn.run_tool(c["name"], c["args"] or "{}", rnd, cid):
                        if isinstance(item, dict):
                            outcome = item
                        else:
                            yield item
                sig = _sig(c, outcome["text"])
                reps = sigs[-8:].count(sig) + 1
                sigs.append(sig)
                tool_text = outcome["text"] + (REPEAT_NOTE.format(n=reps) if reps >= REPEAT_WARN else "")
                if reps >= REPEAT_STOP:
                    stop = "repeat"
                messages.append({"role": "tool", "tool_call_id": cid, "content": tool_text})
                round_images += outcome.get("images") or []
                all_ok = all_ok and bool(outcome.get("ok", True))
                name = _short(c["name"])
                if name in WRITE_TOOLS and outcome.get("ok", True):
                    dirty = True
                elif name in RUN_TOOLS:
                    dirty = False
                if outcome.get("ask_user"):
                    q = str(outcome["ask_user"].get("question") or "").strip()
                    if q:
                        yield sse({"delta": ("\n\n" if text.strip() else "") + q})
                        yield sse({"type": "final_response", "content": q})
                    yield sse({"type": "ask_user", "data": outcome["ask_user"]})
                    yield turn.metrics(backend="thin", rounds=rnd, tool_calls=calls_n, awaiting_user=True,
                                       input_tokens=tokens_in, output_tokens=tokens_out, last_input_tokens=last_in)
                    return
        if round_images:
            # titan patch 75: tool images (ws_view_image, screenshots) reach the model as pixels, like Odysseus's loop
            messages.append(visual_message(round_images))
            prune_images(messages, max_images())
        routine = all_ok        # a failed or surprising step gets full thinking next round
        fail_streak = 0 if all_ok else fail_streak + 1     # titan patch 76: progress checks
        if fail_streak >= FAIL_STOP:
            stop = stop or "failures"
        elif fail_streak >= FAIL_WARN and not fail_warned:
            fail_warned = True
            messages.append({"role": "user", "content": FAIL_NOTE.format(n=fail_streak)})
        if stop:
            break
        if ctx and last_in > COMPACT_AT * ctx:
            compacted += compact(messages)
            if _estimate(messages) > SUMMARIZE_AT * ctx and await summarize_steps(turn, messages, steps_from):
                summarized += 1                            # titan patch 77: layer 2
                yield sse({"type": "agent_step", "round": rnd, "note": "summarized earlier steps to save context"})
    if stop:
        # titan patch 76: no progress -> one last call without tools to report honestly
        messages.append({"role": "user", "content": STALL_STOP})
        yield sse({"type": "agent_step", "round": rnd, "note": "stopped: no progress"})
        _, _, usage = await _complete(turn, messages, None, emit)
        yield turn.metrics(backend="thin", rounds=rnd, tool_calls=calls_n, stalled=stop,
                           input_tokens=tokens_in + (usage.get("prompt_tokens") or 0),
                           output_tokens=tokens_out + (usage.get("completion_tokens") or 0),
                           last_input_tokens=usage.get("prompt_tokens") or last_in)
        return
    # out of rounds: one last call without tools
    messages.append({"role": "user", "content": "You have used all tool rounds for this turn. Answer now from what "
                                                "you have; say plainly what is still missing."})
    _, _, usage = await _complete(turn, messages, None, emit)
    yield sse({"type": "rounds_exhausted", "rounds": max_rounds})   # the UI offers "Continue" (as Odysseus's loop)
    yield turn.metrics(backend="thin", rounds=max_rounds, tool_calls=calls_n, exhausted=True,
                       input_tokens=tokens_in + (usage.get("prompt_tokens") or 0),
                       output_tokens=tokens_out + (usage.get("completion_tokens") or 0),
                       last_input_tokens=usage.get("prompt_tokens") or last_in)
