"""titan patch 50: alternative agent backends behind Odysseus's chat route (harness race, Phase 2).

Setting `titan_agent_loop` (Settings JSON, default "thin" since titan patch 61; it replaced `titan_agent_backend`,
whose saved value "odysseus" sits in every settings file Odysseus ever saved) picks the loop for agent turns:
  odysseus  - Odysseus's own loop (unchanged)
  thin      - titan's minimal loop (src/titan_harness/thin.py)
  openai_agents / pydantic_ai - the open-source SDK loops (only if the package is installed)
Every backend gets the same tools, the same approval gate, the same sandbox and the same model endpoint through
src/titan_harness/turn.py; only the loop logic and its prompt differ. Unknown or unavailable -> Odysseus's loop.
"""
import logging

logger = logging.getLogger(__name__)
BACKENDS = ("odysseus", "thin", "openai_agents", "pydantic_ai")


def selected():
    try:
        from src.settings import get_setting
        name = str(get_setting("titan_agent_loop", "thin") or "thin").strip().lower()   # titan patch 61
    except Exception:  # noqa: BLE001
        return "odysseus"
    return name if name in BACKENDS else "odysseus"


def stream_for(args, kwargs):
    """-> an async generator of SSE chunks from the selected alternative backend, or None for Odysseus's loop."""
    name = selected()
    if name == "odysseus":
        return None
    try:
        if name == "thin":
            from src.titan_harness.thin import stream
        elif name == "openai_agents":
            from src.titan_harness.oai_agents import stream
        else:
            from src.titan_harness.pyd_ai import stream
    except ImportError as e:
        logger.warning("titan backend %s unavailable (%s): using Odysseus's loop", name, e)
        return None
    from inspect import signature
    from src.agent_loop import stream_agent_loop
    from src.agent_runtime.authority import with_request_authority
    from src.titan_harness.turn import Turn

    # The server request authority is bound by stream_agent_loop's @with_request_authority, which this path skips:
    # bind it the same way (same signature, same grants), or execute_tool_block denies every tool.
    async def alt(*a, **k):
        async for chunk in stream(Turn.from_call(a, k)):
            yield chunk
    alt.__signature__ = signature(getattr(stream_agent_loop, "__wrapped__", stream_agent_loop))
    return with_request_authority(alt)(*args, **kwargs)
