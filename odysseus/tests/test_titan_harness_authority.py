"""titan patch 50 regression: the alternative backends must run with the server request authority bound (as
Odysseus's own loop does via @with_request_authority), and must save their tool events with the reply."""
import asyncio
import json

import pytest

import src.titan_harness as H
from src.agent_runtime.authority import RequestAuthority, active_request_authority
from src.titan_harness import turn as T


def _drain(agen):
    async def run():
        return [x async for x in agen]
    return asyncio.run(run())


def _fake_backend(monkeypatch, seen):
    async def fake_stream(turn):
        seen.append(active_request_authority())
        yield "data: {}\n\n"
    import src.titan_harness.thin as thin
    monkeypatch.setattr(thin, "stream", fake_stream)
    monkeypatch.setattr("src.settings.get_setting", lambda k, d=None: "thin" if k == "titan_agent_backend" else d)


KW = dict(endpoint_url="http://127.0.0.1:9/v1", model="m", owner="u", session_id="s", workspace="w",
          messages=[{"role": "user", "content": "In your workspace, write fib.py and run it."}])


def test_alt_backend_runs_with_request_authority_bound(monkeypatch):
    seen = []
    _fake_backend(monkeypatch, seen)
    assert active_request_authority() is None
    _drain(H.stream_for((), dict(KW)))
    a = seen[0]
    assert isinstance(a, RequestAuthority), "no server request authority bound -> every tool would be denied"
    assert a.bound_to(owner="u", session_id="s", workspace="w")
    assert active_request_authority() is None          # unbound again afterwards


def test_alt_backend_uses_the_routes_authority_not_a_wider_one(monkeypatch):
    seen = []
    _fake_backend(monkeypatch, seen)
    given = RequestAuthority.empty(owner="u", session_id="s", workspace="w")   # no grants
    _drain(H.stream_for((), dict(KW, request_authority=given)))
    a = seen[0]
    assert a.bound_to(owner="u", session_id="s", workspace="w")
    assert tuple(a.grants) == tuple(given.grants) == ()   # nothing added by the alternative path


def test_odysseus_backend_is_untouched(monkeypatch):
    monkeypatch.setattr("src.settings.get_setting", lambda k, d=None: "odysseus" if k == "titan_agent_loop" else d)
    assert H.stream_for((), dict(KW)) is None


def _turn():
    return T.Turn(**dict(KW))


def test_tool_events_are_saved_with_the_reply_without_screenshots():
    t = _turn()
    from src.tool_types import ToolBlock
    list(t._result_events(ToolBlock("br_open", "{}"), {"output": "page", "exit_code": 0,
                                                       "images": [{"mimeType": "image/png", "data": "QUJD"}]}, {}))
    data = json.loads(t.metrics(backend="thin")[len("data: "):])["data"]
    assert data["tool_events"] == [{"tool": "br_open", "command": "{}", "output": "page", "exit_code": 0}]
    assert "screenshot" in t.tool_events[0]               # the live card still gets it


@pytest.mark.parametrize("result,want", [
    ({"stdout": "6765\n", "stderr": "", "exit_code": 0}, "6765\n"),
    ({"stdout": "", "stderr": "boom", "exit_code": 1}, "boom"),
    ({"output": "x", "exit_code": 0}, "x"),
    ({"error": "denied", "exit_code": 1}, "denied"),
])
def test_tool_card_output_reads_every_result_shape(result, want):
    t = _turn()
    from src.tool_types import ToolBlock
    list(t._result_events(ToolBlock("ws_run_bash", "{}"), result, {}))
    assert t.tool_events[0]["output"] == want


def test_reloaded_reply_puts_the_answer_after_the_tool_cards():
    # the history renderer draws round_texts[i] before the tool cards of round i+1 and fills the first slot after the
    # last non-empty one with the saved reply: one empty slot per tool round = answer below the cards
    t = _turn()
    t.tool_events += [{"tool": "br_open", "round": 1}, {"tool": "br_read", "round": 3}]
    data = json.loads(t.metrics(backend="pydantic_ai")[len("data: "):])["data"]
    assert data["round_texts"] == ["", "", ""]
    assert "round_texts" not in json.loads(_turn().metrics(backend="thin")[len("data: "):])["data"]   # no tools: unchanged
