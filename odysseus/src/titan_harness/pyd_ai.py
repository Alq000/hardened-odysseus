"""titan patch 50: the Pydantic AI loop (pydantic-ai-slim, MIT) as an Odysseus agent backend.

Pydantic AI runs the loop (Agent.run_stream_events, OpenAI chat model on the same OpenAI-compatible endpoint); every
tool is a Tool.from_schema whose call goes through turn.run_tool (Odysseus's gate + executor). No Logfire/OTel is
configured, so nothing leaves the machine."""
import asyncio
import os

from openai import AsyncOpenAI
from pydantic_ai import Agent, Tool
from pydantic_ai.messages import (ModelRequest, ModelResponse, PartDeltaEvent, PartStartEvent, TextPart,
                                  TextPartDelta, ThinkingPart, ThinkingPartDelta, UserPromptPart)
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.usage import UsageLimits

from src.titan_harness.turn import sse


class _AwaitUser(Exception):
    def __init__(self, payload):
        super().__init__("awaiting the user")
        self.payload = payload


def _tools(turn, emit, state):
    out = []
    for s in turn.schemas():
        fn = s["function"]

        async def call(_name=fn["name"], **kwargs):
            import json
            state["calls"] += 1
            outcome = None
            async for item in turn.run_tool(_name, json.dumps(kwargs, ensure_ascii=False), state["calls"]):
                if isinstance(item, dict):
                    outcome = item
                else:
                    await emit(item)
            if outcome.get("ask_user"):
                state["await"] = outcome["ask_user"]
                raise _AwaitUser(outcome["ask_user"])
            return outcome["text"]

        out.append(Tool.from_schema(call, name=fn["name"], description=fn.get("description") or "",
                                    json_schema=fn.get("parameters") or {"type": "object", "properties": {}},
                                    sequential=True))
    return out


def _history(msgs):
    """Odysseus's earlier turns as Pydantic AI messages; returns (history, last user prompt)."""
    hist = []
    for m in msgs[:-1]:
        c = m["content"] if isinstance(m["content"], str) else str(m["content"])
        hist.append(ModelRequest(parts=[UserPromptPart(content=c)]) if m["role"] == "user"
                    else ModelResponse(parts=[TextPart(content=c)]))
    last = msgs[-1]["content"] if msgs else ""
    return hist, last if isinstance(last, str) else str(last)


async def stream(turn):
    q, DONE = asyncio.Queue(), object()

    async def emit(chunk):
        await q.put(chunk)

    async def run():
        try:
            await _run(turn, emit)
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


async def _run(turn, emit):
    state = {"calls": 0}
    msgs = list(turn.history)
    async for item in turn.run_approved():
        if isinstance(item, dict):
            if item.get("end"):          # the approved action was rejected: the turn ends here (as Odysseus's loop)
                await emit(turn.metrics(backend="pydantic_ai", tool_calls=1, approved_action_rejected=True))
                return
            msgs.append({"role": "user", "content": item["text"]})
        else:
            await emit(item)
    hist, prompt = _history(msgs)
    client = AsyncOpenAI(base_url=turn.base_url(), api_key=os.environ.get("TITAN_LOCAL_API_KEY", "local"),
                         default_headers=turn.headers or None, timeout=1200, max_retries=0)
    provider = OpenAIProvider(openai_client=client)
    settings = {"max_tokens": turn.max_tokens} if turn.max_tokens else {}
    if turn.temperature is not None:
        settings["temperature"] = turn.temperature
    if turn.reasoning_effort:
        settings["extra_body"] = {"reasoning_effort": turn.reasoning_effort}
    agent = Agent(OpenAIChatModel(turn.model, provider=provider),
                  system_prompt=turn.system_prompt(),
                  tools=_tools(turn, emit, state), model_settings=settings)
    usage = None
    try:
        async with agent.run_stream_events(prompt, message_history=hist,
                                           usage_limits=UsageLimits(request_limit=turn.max_rounds + 1)) as events:
            async for ev in events:
                if isinstance(ev, PartStartEvent):
                    if isinstance(ev.part, TextPart) and ev.part.content:
                        await emit(sse({"delta": ev.part.content}))
                    elif isinstance(ev.part, ThinkingPart) and ev.part.content:
                        await emit(sse({"delta": ev.part.content, "thinking": True}))
                elif isinstance(ev, PartDeltaEvent):
                    if isinstance(ev.delta, TextPartDelta) and ev.delta.content_delta:
                        await emit(sse({"delta": ev.delta.content_delta}))
                    elif isinstance(ev.delta, ThinkingPartDelta) and ev.delta.content_delta:
                        await emit(sse({"delta": ev.delta.content_delta, "thinking": True}))
                elif hasattr(ev, "result") and hasattr(ev.result, "usage"):
                    usage = ev.result.usage()
    except Exception:  # noqa: BLE001 - _AwaitUser may arrive wrapped
        payload = state.get("await")
        if payload is None:
            raise
        qn = str(payload.get("question") or "").strip()
        if qn:
            await emit(sse({"delta": qn}))
            await emit(sse({"type": "final_response", "content": qn}))
        await emit(sse({"type": "ask_user", "data": payload}))
        await emit(turn.metrics(backend="pydantic_ai", tool_calls=state["calls"], awaiting_user=True))
        return
    finally:
        await client.close()
    await emit(turn.metrics(backend="pydantic_ai", tool_calls=state["calls"],
                            input_tokens=getattr(usage, "input_tokens", None),
                            output_tokens=getattr(usage, "output_tokens", None)))
