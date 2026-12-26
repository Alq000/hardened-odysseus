"""titan patch 69: with titan_parallel_reads on, the thin loop runs independent read-only calls from one model reply at
the same time (web_search, web_fetch, br_read, ws_read_file, ...). Writes, installs, clicks, mail, ask_user and
anything the approval gate doesn't allow outright run alone, in order. Results go back to the model in the model's
own call order (the prompt is the same as with serial execution), and the gate decides every call exactly as it
would serially: a call whose decision could change after an earlier result (e.g. web_fetch after a search) never
joins a batch behind another call."""
import asyncio, json, time
import pytest

from tests.test_titan_harness import FakeLLM, llm, collect   # noqa: F401  (fixtures)
from src.titan_harness import thin, turn as T

SLOW = 0.6


def key(content):
    """web_search's block content is the plain query; other tools carry JSON"""
    try:
        d = json.loads(content or "{}")
    except ValueError:
        return content
    return d.get("q") or d.get("path") or d.get("url") if isinstance(d, dict) else content


def setup(url, monkeypatch, settings, delays=None, deny=()):
    monkeypatch.setattr("src.settings.get_setting", lambda k, d=None: settings.get(k, d))
    log = []

    async def fake_exec(block, **k):
        t0 = time.monotonic()
        await asyncio.sleep((delays or {}).get(block.tool_type, SLOW))
        log.append((block.tool_type, key(block.content), t0, time.monotonic()))
        return "ok", {"output": f"result of {block.content}", "exit_code": 0}
    monkeypatch.setattr("src.tool_execution.execute_tool_block", fake_exec)
    t = T.Turn(endpoint_url=url, model="m", messages=[{"role": "user", "content": "compare three things"}], max_rounds=4)
    real = t.security.decision_for
    from src.tool_capabilities import ToolGateDecision
    monkeypatch.setattr(t.security, "decision_for",
                        lambda name, content=None: ToolGateDecision(False, "needs approval") if name in deny else real(name, content))
    monkeypatch.setattr(t, "schemas", lambda: [{"type": "function", "function": {"name": n, "parameters": {"type": "object"}}}
                                               for n in ("web_search", "web_fetch", "write_file")])
    return t, log


def searches(*qs):
    return {"calls": [("web_search", {"q": q}) for q in qs]}


def tool_msgs(body):
    return [m for m in body["messages"] if m.get("role") == "tool"]


def test_three_slow_searches_take_about_as_long_as_one(llm, monkeypatch):
    FakeLLM.script = [searches("a", "b", "c"), {"content": "done"}]
    t, log = setup(llm, monkeypatch, {"titan_parallel_reads": True}, delays={"web_search": SLOW})
    t0 = time.monotonic(); collect(t, thin); took = time.monotonic() - t0
    assert len(log) == 3 and took < 2 * SLOW, took                      # serial would be >= 3 * SLOW
    starts = sorted(x[2] for x in log)
    assert starts[-1] - starts[0] < SLOW / 2                               # all three started together


def test_off_by_default_runs_one_after_the_other(llm, monkeypatch):
    FakeLLM.script = [searches("a", "b", "c"), {"content": "done"}]
    t, log = setup(llm, monkeypatch, {}, delays={"web_search": 0.2})
    collect(t, thin)
    assert all(log[i][3] <= log[i + 1][2] + 1e-3 for i in range(2))       # each ends before the next starts


def test_results_keep_the_models_call_order(llm, monkeypatch):
    FakeLLM.script = [searches("slow", "fast", "medium"), {"content": "done"}]
    t, log = setup(llm, monkeypatch, {"titan_parallel_reads": True})
    delays = {"slow": 0.6, "fast": 0.05, "medium": 0.3}

    async def fake_exec(block, **k):
        q = key(block.content)
        await asyncio.sleep(delays[q]); log.append(q)
        return "ok", {"output": f"result {q}", "exit_code": 0}
    monkeypatch.setattr("src.tool_execution.execute_tool_block", fake_exec)
    evs, _ = collect(t, thin)
    assert log == ["fast", "medium", "slow"]                                 # finished out of order ...
    msgs = tool_msgs(FakeLLM.seen[1])
    assert [m["tool_call_id"] for m in msgs] == ["c0", "c1", "c2"]          # ... but the prompt keeps the call order
    assert ["result slow" in msgs[0]["content"], "result fast" in msgs[1]["content"], "result medium" in msgs[2]["content"]] == [True] * 3
    outs = [e.get("call_id") for e in evs if e.get("type") == "tool_output"]
    assert outs == ["c0", "c1", "c2"]                                        # UI cards in order too


def test_a_write_and_a_search_in_one_reply_still_run_one_after_the_other(llm, monkeypatch):
    FakeLLM.script = [{"calls": [("web_search", {"q": "a"}), ("write_file", {"path": "x"}), ("web_search", {"q": "b"})]},
                      {"content": "done"}]
    t, log = setup(llm, monkeypatch, {"titan_parallel_reads": True}, delays={"web_search": 0.2, "write_file": 0.2})
    # (a search result arms the gate, which would then send the write to approval - also serially; this test is
    #  about ordering, so results don't arm it here)
    monkeypatch.setattr(t.security, "observe_tool_result", lambda *a, **k: None)
    collect(t, thin)
    assert [x[0] for x in log] == ["web_search", "write_file", "web_search"]
    assert all(log[i][3] <= log[i + 1][2] + 1e-3 for i in range(2))       # strictly sequential around the write


def test_gate_is_unchanged_a_call_that_needs_approval_is_not_batched(llm, monkeypatch):
    FakeLLM.script = [searches("a", "b") | {}, {"content": "done"}]
    FakeLLM.script[0]["calls"].append(("web_fetch", {"url": "https://x.example"}))
    t, log = setup(llm, monkeypatch, {"titan_parallel_reads": True}, delays={"web_search": 0.2}, deny=("web_fetch",))
    evs, _ = collect(t, thin)
    assert [x[0] for x in log] == ["web_search", "web_search"]             # the fetch never ran ...
    assert any(e.get("type") == "ask_user" for e in evs)                    # ... it became the usual approval card
    assert len(FakeLLM.seen) == 1                                            # and the turn ended there, as before


def test_web_fetch_starts_a_batch_but_never_joins_one(llm, monkeypatch):
    from src.titan_harness.thin import _batches
    t, _ = setup(llm, monkeypatch, {"titan_parallel_reads": True})
    c = lambda n: {"name": n, "args": "{}", "id": None}
    shape = lambda calls: [len(g["calls"]) for g in _batches(t, calls)]
    assert shape([c("web_fetch"), c("web_search"), c("web_search")]) == [3]
    assert shape([c("web_search"), c("web_fetch")]) == [1, 1]             # a search result could change its decision
    assert shape([c("web_search"), c("write_file"), c("web_search")]) == [1, 1, 1]
    assert shape([c("mcp__ab12cd34__br_read"), c("mcp__ab12cd34__ws_read_file")]) == [2]
    assert shape([c("mcp__ab12cd34__br_click"), c("mcp__ab12cd34__br_read")]) == [1, 1]
