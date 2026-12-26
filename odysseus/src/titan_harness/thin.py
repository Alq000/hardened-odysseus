"""titan patch 50: "thin" - titan's minimal agent loop (the race's control arm).

Plain OpenAI-compatible chat completions with native tool calls, streamed; no intent routing, no rewriting of the
model's calls, no finalizers. Tools, approvals and sandbox come from turn.py (exactly Odysseus's)."""
import json

import httpx

from src.titan_harness.turn import sse




async def _complete(turn, messages, tools, emit):
    """One streamed model call. Calls emit(chunk) for UI chunks; returns (text, tool_calls, usage)."""
    body = {"model": turn.model, "messages": messages, "stream": True, "stream_options": {"include_usage": True}}
    if turn.max_tokens:
        body["max_tokens"] = turn.max_tokens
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
    for rnd in range(1, turn.max_rounds + 1):
        if rnd > 1:
            yield sse({"type": "agent_step", "round": rnd})
        text, calls, usage = await _complete(turn, messages, tools, emit)
        tokens_in += usage.get("prompt_tokens") or 0
        tokens_out += usage.get("completion_tokens") or 0
        last_in = usage.get("prompt_tokens") or last_in
        if not calls:
            yield turn.metrics(backend="thin", rounds=rnd, tool_calls=calls_n, input_tokens=tokens_in,
                               output_tokens=tokens_out, last_input_tokens=last_in)
            return
        messages.append({"role": "assistant", "content": text or None, "tool_calls": [
            {"id": c["id"] or f"call_{rnd}_{i}", "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
            for i, c in enumerate(calls)]})
        for i, c in enumerate(calls):
            cid = c["id"] or f"call_{rnd}_{i}"
            calls_n += 1
            outcome = None
            async for item in turn.run_tool(c["name"], c["args"] or "{}", rnd, cid):
                if isinstance(item, dict):
                    outcome = item
                else:
                    yield item
            messages.append({"role": "tool", "tool_call_id": cid, "content": outcome["text"]})
            if outcome.get("ask_user"):
                q = str(outcome["ask_user"].get("question") or "").strip()
                if q:
                    yield sse({"delta": ("\n\n" if text.strip() else "") + q})
                    yield sse({"type": "final_response", "content": q})
                yield sse({"type": "ask_user", "data": outcome["ask_user"]})
                yield turn.metrics(backend="thin", rounds=rnd, tool_calls=calls_n, awaiting_user=True,
                                   input_tokens=tokens_in, output_tokens=tokens_out, last_input_tokens=last_in)
                return
    # out of rounds: one last call without tools
    messages.append({"role": "user", "content": "You have used all tool rounds for this turn. Answer now from what "
                                                "you have; say plainly what is still missing."})
    _, _, usage = await _complete(turn, messages, None, emit)
    yield sse({"type": "rounds_exhausted", "rounds": turn.max_rounds})   # the UI offers "Continue" (as Odysseus's loop)
    yield turn.metrics(backend="thin", rounds=turn.max_rounds, tool_calls=calls_n, exhausted=True,
                       input_tokens=tokens_in + (usage.get("prompt_tokens") or 0),
                       output_tokens=tokens_out + (usage.get("completion_tokens") or 0),
                       last_input_tokens=usage.get("prompt_tokens") or last_in)
