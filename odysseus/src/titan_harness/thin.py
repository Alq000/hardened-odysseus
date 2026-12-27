"""titan patch 50: "thin" - titan's minimal agent loop (the race's control arm).

Plain OpenAI-compatible chat completions with native tool calls, streamed; no intent routing, no rewriting of the
model's calls, no finalizers. Tools, approvals and sandbox come from turn.py (exactly Odysseus's)."""
import asyncio
import json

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


async def _complete(turn, messages, tools, emit, thinking_budget=None):
    """One streamed model call. Calls emit(chunk) for UI chunks; returns (text, tool_calls, usage)."""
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
    text, calls, usage = "", {}, {}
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
    for rnd in range(1, turn.max_rounds + 1):
        if rnd > 1:
            yield sse({"type": "agent_step", "round": rnd})
        budget = round_budget if (round_budget and routine) else None
        budgets.append(budget)
        text, calls, usage = await _complete(turn, messages, tools, emit, thinking_budget=budget)
        tokens_in += usage.get("prompt_tokens") or 0
        tokens_out += usage.get("completion_tokens") or 0
        last_in = usage.get("prompt_tokens") or last_in
        if not calls:
            if nudge_on and dirty and not nudged and rnd < turn.max_rounds:
                # titan patch 68: it wants to finish without having tested its latest changes -> one nudge
                nudged = True
                messages.append({"role": "assistant", "content": text or ""})
                messages.append({"role": "user", "content": NUDGE})
                yield sse({"type": "agent_step", "round": rnd, "note": "testing before finishing"})
                routine = False
                continue
            yield turn.metrics(backend="thin", rounds=rnd, tool_calls=calls_n, input_tokens=tokens_in,
                               output_tokens=tokens_out, last_input_tokens=last_in, test_nudged=nudged,
                               round_thinking_budgets=budgets if round_budget else None)
            return
        messages.append({"role": "assistant", "content": text or None, "tool_calls": [
            {"id": c["id"] or f"call_{rnd}_{i}", "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
            for i, c in enumerate(calls)]})
        all_ok = True
        for i, c in enumerate(calls):
            c["_cid"] = c["id"] or f"call_{rnd}_{i}"
        groups = (_batches(turn, calls) if _parallel_on() and len(calls) > 1
                  else [{"parallel": False, "calls": [c]} for c in calls])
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
                if chunks is not None:
                    for item in chunks:
                        yield item
                else:
                    async for item in turn.run_tool(c["name"], c["args"] or "{}", rnd, cid):
                        if isinstance(item, dict):
                            outcome = item
                        else:
                            yield item
                messages.append({"role": "tool", "tool_call_id": cid, "content": outcome["text"]})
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
        routine = all_ok        # a failed or surprising step gets full thinking next round
    # out of rounds: one last call without tools
    messages.append({"role": "user", "content": "You have used all tool rounds for this turn. Answer now from what "
                                                "you have; say plainly what is still missing."})
    _, _, usage = await _complete(turn, messages, None, emit)
    yield sse({"type": "rounds_exhausted", "rounds": turn.max_rounds})   # the UI offers "Continue" (as Odysseus's loop)
    yield turn.metrics(backend="thin", rounds=turn.max_rounds, tool_calls=calls_n, exhausted=True,
                       input_tokens=tokens_in + (usage.get("prompt_tokens") or 0),
                       output_tokens=tokens_out + (usage.get("completion_tokens") or 0),
                       last_input_tokens=usage.get("prompt_tokens") or last_in)
