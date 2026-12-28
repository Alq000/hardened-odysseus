"""titan patch 77: layer 2 of in-turn context management. Layer 1 (patch 76) shortens old tool outputs to their first and
last lines; if the request is still above 85 % of the context, this turn's older rounds are replaced by one structured
summary from the same model (the newest 6 rounds stay whole). Unlike Odysseus's between-message compactor, the
summarizer sees the tool CALLS and the ends of tool outputs, and thinking can't eat the summary's budget."""
import asyncio
import json

from tests.test_titan_harness import FakeLLM, llm, collect, make_turn   # noqa: F401  (fixtures)
from src.titan_harness import thin

GOOD = ("### Task\nBuild calc.py.\n\n### Done so far\n- wrote /work/calc.py (add, divide)\n- pytest: 47 passed, 1 failed "
        "(ZeroDivisionError)\n\n### Current state\nfixing divide\n\n### Open problems\n- divide by zero\n\n### Next steps\n"
        "- guard divide\n\n### Key facts\n- file /work/calc.py\n")


def _rounds(n, big=False):
    msgs = []
    for i in range(n):
        args = {"path": f"/work/f{i}.py", "content": "x = 1\n" * (400 if big else 1)}
        msgs.append({"role": "assistant", "content": f"step {i}", "tool_calls": [
            {"id": f"c{i}", "type": "function", "function": {"name": "ws_write_file", "arguments": json.dumps(args)}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": f"wrote f{i}.py\n" + "ok line\n" * 50 + "END"})
    return msgs


def test_render_shows_calls_and_result_ends():
    text = thin._render_steps(_rounds(1, big=True))
    assert 'AGENT CALLED ws_write_file({"path": "/work/f0.py", "content": "x = 1' in text
    assert "<2400 chars>" in text                        # long argument values shortened, length kept
    assert "RESULT: wrote f0.py" in text and text.rstrip().endswith("END")


def test_summary_replaces_older_rounds_and_keeps_recent_ones(llm, monkeypatch):
    t = make_turn(llm, monkeypatch, [])
    head = [{"role": "system", "content": "sys"}, {"role": "user", "content": "build calc"}]
    msgs = head + _rounds(10)
    recent = [m for m in msgs[-12:]]                      # 6 newest rounds = 12 messages
    FakeLLM.script = [{"content": GOOD}]
    assert asyncio.run(thin.summarize_steps(t, msgs, len(head))) is True
    assert msgs[:2] == head and msgs[3:] == recent
    note = msgs[2]
    assert note["role"] == "user" and "### Done so far" in note["content"] and "4 rounds" in note["content"]
    sent = FakeLLM.seen[0]
    assert sent["stream"] is False and "tools" not in sent and sent["thinking_token_budget"] == 1024
    assert "AGENT CALLED ws_write_file" in sent["messages"][1]["content"]
    assert "/work/f9.py" not in sent["messages"][1]["content"]           # recent rounds are not summarized
    ids = {tc["id"] for m in msgs if m.get("tool_calls") for tc in m["tool_calls"]}
    assert all(m["tool_call_id"] in ids for m in msgs if m["role"] == "tool")   # no orphaned tool results


def test_bad_or_failed_summary_changes_nothing(llm, monkeypatch):
    t = make_turn(llm, monkeypatch, [])
    for step in ({"content": "Sure! Here is a summary."}, {"content": "", "status": 500}):
        msgs = [{"role": "user", "content": "go"}] + _rounds(10)
        before = json.dumps(msgs)
        FakeLLM.script = [step]
        assert asyncio.run(thin.summarize_steps(t, msgs, 1)) is False
        assert json.dumps(msgs) == before


def test_too_few_rounds_is_not_summarized(llm, monkeypatch):
    t = make_turn(llm, monkeypatch, [])
    msgs = [{"role": "user", "content": "go"}] + _rounds(6)
    assert asyncio.run(thin.summarize_steps(t, msgs, 1)) is False and FakeLLM.seen == []


def test_layer_two_runs_in_a_long_turn(llm, monkeypatch):
    monkeypatch.setattr(thin, "_context_size", lambda t: 12)        # every request is "full" (10 tokens > 60 %)
    monkeypatch.setattr(thin, "_estimate", lambda m: 11)             # still > 85 % after trimming
    monkeypatch.setattr(thin, "_round_limit", lambda t: 150)
    script = [{"calls": [("web_search", {"query": f"q{i}"})]} for i in range(8)]
    script.insert(7, {"content": GOOD})                              # the summary call comes after round 7's tools
    FakeLLM.script = script + [{"content": "Done."}]
    evs, _ = collect(make_turn(llm, monkeypatch, []), thin)
    d = next(e["data"] for e in evs if e.get("type") == "metrics")
    assert d["summarized"] >= 1
    last = FakeLLM.seen[-1]["messages"]
    assert any(m["role"] == "user" and "### Done so far" in str(m["content"]) for m in last)
    assert not any("summary" in str(e.get("delta", "")).lower() for e in evs)   # the summary is not shown as the reply
