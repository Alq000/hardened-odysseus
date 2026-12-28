"""titan patch 76: no hard 20-step wall in the thin loop, but a turn that makes no progress stops; cut-off replies
continue; cut-off tool calls don't run; long turns shorten old tool outputs.
- titan_agent_max_rounds (default 150; 0 = Odysseus's agent_max_rounds)
- the same call with the same result: a note at the 3rd time, the turn stops (honest report, no tools) at the 5th
- 6 failed steps in a row: a "step back" note; 10: the turn stops
- finish_reason "length": a text reply continues (up to 3 times); a call with incomplete arguments doesn't run and the
  model is told to write in parts
- at 60 % of the context, tool outputs older than the newest 8 are shortened (guard markers kept)"""
from tests.test_titan_harness import FakeLLM, llm, collect, make_turn   # noqa: F401  (fixtures)
from src.titan_harness import thin


def _metrics(evs):
    return next(e["data"] for e in evs if e.get("type") == "metrics")


def _tool_msgs(body):
    return [m["content"] for m in body["messages"] if m.get("role") == "tool"]


def test_long_turn_runs_past_the_old_20_step_limit(llm, monkeypatch):
    monkeypatch.setattr(thin, "_round_limit", lambda t: 150)
    FakeLLM.script = [{"calls": [("web_search", {"query": f"q{i}"})]} for i in range(25)] + [{"content": "Done."}]
    evs, _ = collect(make_turn(llm, monkeypatch, []), thin)
    d = _metrics(evs)
    assert len(FakeLLM.seen) == 26 and d["rounds"] == 26 and not d.get("exhausted") and not d.get("stalled")


def test_round_limit_setting(monkeypatch):
    t = type("T", (), {"max_rounds": 20})()
    for value, want in ((None, 150), (0, 20), (40, 40), (10_000, 500)):
        monkeypatch.setattr("src.settings.get_setting", lambda k, d=None, v=value: d if v is None else v)
        assert thin._round_limit(t) == want


def test_same_call_same_result_gets_a_note_then_stops(llm, monkeypatch):
    monkeypatch.setattr(thin, "_round_limit", lambda t: 150)
    FakeLLM.script = [{"calls": [("web_search", {"query": "same"})]} for _ in range(5)] + [{"content": "Blocked by X."}]
    evs, _ = collect(make_turn(llm, monkeypatch, []), thin)
    assert len(FakeLLM.seen) == 6
    tools = _tool_msgs(FakeLLM.seen[-1])
    assert "exact call" not in tools[1] and "made this exact call 3 times" in tools[2]
    assert "tools" not in FakeLLM.seen[-1]                                        # the report call has no tools
    assert "stopped" in FakeLLM.seen[-1]["messages"][-1]["content"]
    assert _metrics(evs)["stalled"] == "repeat"


def test_same_call_with_new_result_is_progress(llm, monkeypatch):
    monkeypatch.setattr(thin, "_round_limit", lambda t: 150)
    n = iter(range(100))

    async def fake_exec(block, **k):
        return "web_search: ok", {"output": f"page {next(n)}", "exit_code": 0}   # e.g. polling a job that advances
    monkeypatch.setattr("src.tool_execution.execute_tool_block", fake_exec)
    FakeLLM.script = [{"calls": [("web_search", {"query": "status"})]} for _ in range(7)] + [{"content": "Done."}]
    t = make_turn(llm, monkeypatch, [])
    monkeypatch.setattr("src.tool_execution.execute_tool_block", fake_exec)
    evs, _ = collect(t, thin)
    assert not _metrics(evs).get("stalled") and len(FakeLLM.seen) == 8


def test_failure_streak_note_then_stop(llm, monkeypatch):
    monkeypatch.setattr(thin, "_round_limit", lambda t: 150)
    k = iter(range(100))

    async def failing(block, **kw):
        return "web_search: error", {"error": f"boom {next(k)}", "exit_code": 1}
    FakeLLM.script = [{"calls": [("web_search", {"query": f"try {i}"})]} for i in range(10)] + [{"content": "Stuck."}]
    t = make_turn(llm, monkeypatch, [])
    monkeypatch.setattr("src.tool_execution.execute_tool_block", failing)
    evs, _ = collect(t, thin)
    users = [m["content"] for m in FakeLLM.seen[-1]["messages"] if m.get("role") == "user" and isinstance(m["content"], str)]
    assert sum("last 6 steps all failed" in u for u in users) == 1
    assert _metrics(evs)["stalled"] == "failures" and len(FakeLLM.seen) == 11


def test_cut_off_text_reply_continues(llm, monkeypatch):
    FakeLLM.script = [{"content": "First half", "finish": "length"}, {"content": "second half."}]
    evs, _ = collect(make_turn(llm, monkeypatch, []), thin)
    assert len(FakeLLM.seen) == 2
    last = FakeLLM.seen[1]["messages"]
    assert last[-2] == {"role": "assistant", "content": "First half "} and "Continue exactly" in last[-1]["content"]
    assert _metrics(evs)["continued"] == 1


def test_continuations_are_bounded(llm, monkeypatch):
    FakeLLM.script = [{"content": f"part {i}", "finish": "length"} for i in range(6)]
    evs, _ = collect(make_turn(llm, monkeypatch, []), thin)
    assert len(FakeLLM.seen) == 1 + thin.MAX_CONTINUES


def test_cut_off_tool_call_does_not_run(llm, monkeypatch):
    executed = []
    FakeLLM.script = [{"calls": [("web_search", '{"query": "a very long fi')], "finish": "length"}, {"content": "ok"}]
    collect(make_turn(llm, monkeypatch, executed), thin)
    assert executed == []
    assert "did NOT run" in _tool_msgs(FakeLLM.seen[1])[0]


def test_complete_call_before_a_cut_one_still_runs(llm, monkeypatch):
    executed = []
    FakeLLM.script = [{"calls": [("web_search", {"query": "fine"}), ("web_search", '{"query": "cut')],
                       "finish": "length"}, {"content": "ok"}]
    collect(make_turn(llm, monkeypatch, executed), thin)
    assert [e[1] for e in executed] == ["fine"]          # the cut second call never ran


def test_compact_shortens_only_old_long_tool_outputs():
    long = "HEAD" + "x" * 5000 + "TAIL"
    msgs = [{"role": "system", "content": "s"}, {"role": "assistant", "content": "plan " * 1000}]
    msgs += [{"role": "tool", "content": long} for _ in range(10)] + [{"role": "tool", "content": "short"}]
    n = thin.compact(msgs)
    tools = [m["content"] for m in msgs if m["role"] == "tool"]
    assert n == 3                                                   # 11 tools, newest 8 kept -> 3 old long ones
    assert all(t.startswith("HEAD") and t.endswith("TAIL") and "removed to save context" in t for t in tools[:3])
    assert tools[3] == long and msgs[1]["content"] == "plan " * 1000   # newer results + the model's own text intact
    assert thin.compact(msgs) == 0                                   # idempotent


def test_compaction_happens_when_the_context_fills(llm, monkeypatch):
    monkeypatch.setattr(thin, "_context_size", lambda t: 15)
    monkeypatch.setattr(thin, "_estimate", lambda m: 0)               # layer 1 only (layer 2: test_titan_harness_summary)         # fake server reports 10 prompt tokens per call (> 60 % of 15)
    monkeypatch.setattr(thin, "_round_limit", lambda t: 150)
    big = {"output": "y" * 4000, "exit_code": 0}
    FakeLLM.script = [{"calls": [("web_search", {"query": f"q{i}"})]} for i in range(10)] + [{"content": "Done."}]
    evs, _ = collect(make_turn(llm, monkeypatch, [], result=big), thin)
    assert any("removed to save context" in t for t in _tool_msgs(FakeLLM.seen[-1]))
    assert _metrics(evs)["compacted"] >= 1
