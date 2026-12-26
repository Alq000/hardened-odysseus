"""titan patch 50: the OpenAI Agents SDK loop (openai-agents, MIT) as an Odysseus agent backend.

The SDK runs the loop (Runner.run_streamed, chat-completions model on the same OpenAI-compatible endpoint); every
tool is a FunctionTool whose call goes through turn.run_tool (Odysseus's gate + executor). Tracing is switched off
(it would otherwise try to upload traces to OpenAI)."""
import asyncio
import json
import os

os.environ.setdefault("OPENAI_AGENTS_DISABLE_TRACING", "1")
from agents import (Agent, FunctionTool, ModelSettings, OpenAIChatCompletionsModel, Runner,  # noqa: E402
                    set_tracing_disabled)
from agents.exceptions import MaxTurnsExceeded  # noqa: E402
from openai import AsyncOpenAI  # noqa: E402

from src.titan_harness.turn import sse  # noqa: E402

set_tracing_disabled(True)


class _AwaitUser(Exception):
    def __init__(self, payload):
        super().__init__("awaiting the user")
        self.payload = payload


def _tools(turn, emit, state):
    out = []
    for s in turn.schemas():
        fn = s["function"]

        async def invoke(ctx, args_json, _name=fn["name"]):
            state["round"] += 0
            state["calls"] += 1
            outcome = None
            async for item in turn.run_tool(_name, args_json or "{}", state["calls"], getattr(ctx, "tool_call_id", None)):
                if isinstance(item, dict):
                    outcome = item
                else:
                    await emit(item)
            if outcome.get("ask_user"):
                state["await"] = outcome["ask_user"]        # the SDK wraps tool exceptions; remember it here
                raise _AwaitUser(outcome["ask_user"])
            return outcome["text"]

        out.append(FunctionTool(name=fn["name"], description=fn.get("description") or "",
                                params_json_schema=fn.get("parameters") or {"type": "object", "properties": {}},
                                on_invoke_tool=invoke, strict_json_schema=False))
    return out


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
    state = {"round": 0, "calls": 0}
    history = list(turn.history)
    async for item in turn.run_approved():
        if isinstance(item, dict):
            if item.get("end"):          # the approved action was rejected: the turn ends here (as Odysseus's loop)
                await emit(turn.metrics(backend="openai_agents", tool_calls=1, approved_action_rejected=True))
                return
            history.append({"role": "user", "content": item["text"]})
        else:
            await emit(item)
    client = AsyncOpenAI(base_url=turn.base_url(), api_key=os.environ.get("TITAN_LOCAL_API_KEY", "local"),
                         default_headers=turn.headers or None, timeout=1200, max_retries=0)
    extra = {"reasoning_effort": turn.reasoning_effort} if turn.reasoning_effort else None
    agent = Agent(name="assistant", instructions=turn.system_prompt(),
                  model=OpenAIChatCompletionsModel(model=turn.model, openai_client=client),
                  model_settings=ModelSettings(max_tokens=turn.max_tokens, temperature=turn.temperature,
                                               extra_body=extra),
                  tools=_tools(turn, emit, state))
    result = Runner.run_streamed(agent, input=history, max_turns=turn.max_rounds)
    try:
        async for ev in result.stream_events():
            if ev.type != "raw_response_event":
                continue
            d = ev.data
            t = getattr(d, "type", "")
            if t == "response.output_text.delta":
                await emit(sse({"delta": d.delta}))
            elif "reasoning" in t and t.endswith(".delta") and getattr(d, "delta", None):
                await emit(sse({"delta": d.delta, "thinking": True}))
    except Exception as e:  # noqa: BLE001 - _AwaitUser arrives wrapped in the SDK's UserError
        if isinstance(e, MaxTurnsExceeded):
            await emit(sse({"delta": "\n\n(I ran out of steps for this turn before finishing.)"}))
            await emit(turn.metrics(backend="openai_agents", tool_calls=state["calls"], exhausted=True))
            return
        payload = state.get("await")
        if payload is None:
            raise
        qn = str(payload.get("question") or "").strip()
        if qn:
            await emit(sse({"delta": qn}))
            await emit(sse({"type": "final_response", "content": qn}))
        await emit(sse({"type": "ask_user", "data": payload}))
        await emit(turn.metrics(backend="openai_agents", tool_calls=state["calls"], awaiting_user=True))
        return
    u = getattr(getattr(result, "context_wrapper", None), "usage", None)
    await emit(turn.metrics(backend="openai_agents", tool_calls=state["calls"],
                            input_tokens=getattr(u, "input_tokens", None), output_tokens=getattr(u, "output_tokens", None)))
