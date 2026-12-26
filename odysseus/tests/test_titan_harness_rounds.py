"""titan patch 67/68: the thin loop can (67) give routine follow-up rounds a small thinking budget via vLLM's
per-request thinking_token_budget (round 1 and the round after a failed tool keep full thinking; the prompt is not
touched, so the prefix cache holds) and (68) nudge the model once to test when it is about to finish right after
changing files without running anything. Both are off unless their settings are set."""
import pytest

from tests.test_titan_harness import FakeLLM, llm, collect   # noqa: F401  (fixtures)
from src.titan_harness import thin, turn as T
from src.tool_capabilities import ToolGateDecision


def setup(url, monkeypatch, settings, results):
    monkeypatch.setattr("src.settings.get_setting", lambda k, d=None: settings.get(k, d))
    done = []

    async def fake_exec(block, **k):
        done.append(block.tool_type)
        return "ok", results.get(block.tool_type, {"output": "fine", "exit_code": 0})
    monkeypatch.setattr("src.tool_execution.execute_tool_block", fake_exec)
    t = T.Turn(endpoint_url=url, model="m", messages=[{"role": "user", "content": "build calc.py"}], max_rounds=6)
    monkeypatch.setattr(t.security, "decision_for", lambda *a, **k: ToolGateDecision(True, ""))
    monkeypatch.setattr(t, "schemas", lambda: [{"type": "function", "function": {"name": n, "parameters": {"type": "object"}}}
                                               for n in ("write_file", "bash", "web_search")])
    return t, done


def budgets():
    return [b.get("thinking_token_budget", "absent") for b in FakeLLM.seen]


def test_off_by_default_nothing_changes(llm, monkeypatch):
    FakeLLM.script = [{"calls": [("write_file", {"path": "calc.py", "content": "x"})]}, {"content": "Done."}]
    t, done = setup(llm, monkeypatch, {}, {})
    evs, _ = collect(t, thin)
    assert budgets() == ["absent", "absent"] and done == ["write_file"]          # no budget, no nudge
    assert len(FakeLLM.seen) == 2


def test_budget_only_for_routine_follow_up_rounds(llm, monkeypatch):
    FakeLLM.script = [{"calls": [("web_search", {"query": "a"})]},          # round 1: full
                      {"calls": [("bash", {"command": "false"})]},           # round 2: routine -> budget
                      {"calls": [("web_search", {"query": "b"})]},           # round 3: after a failure -> full
                      {"content": "Answer."}]                                 # round 4: routine -> budget
    t, _ = setup(llm, monkeypatch, {"titan_round_thinking_budget": 256},
                 {"bash": {"error": "exit 1", "exit_code": 1}})
    evs, _ = collect(t, thin)
    assert budgets() == ["absent", 256, "absent", 256]
    m = [e for e in evs if e.get("type") == "metrics"][-1]["data"]
    assert m["round_thinking_budgets"] == [None, 256, None, 256]


def test_nudge_when_finishing_right_after_a_change(llm, monkeypatch):
    FakeLLM.script = [{"calls": [("write_file", {"path": "calc.py", "content": "x"})]},
                      {"content": "All done!"},                                # untested -> nudge
                      {"calls": [("bash", {"command": "python3 calc.py"})]},
                      {"content": "Tested, works."}]
    t, done = setup(llm, monkeypatch, {"titan_test_nudge": True}, {})
    evs, _ = collect(t, thin)
    assert done == ["write_file", "bash"] and len(FakeLLM.seen) == 4
    assert FakeLLM.seen[2]["messages"][-1]["content"] == thin.NUDGE         # the note went to the model
    assert FakeLLM.seen[2]["messages"][-2] == {"role": "assistant", "content": "All done! "}
    m = [e for e in evs if e.get("type") == "metrics"][-1]["data"]
    assert m["test_nudged"] is True


def test_no_nudge_when_tested_and_only_one_nudge(llm, monkeypatch):
    FakeLLM.script = [{"calls": [("write_file", {"path": "a", "content": "x"})]},
                      {"calls": [("bash", {"command": "python3 a"})]}, {"content": "Done."}]
    t, _ = setup(llm, monkeypatch, {"titan_test_nudge": True}, {})
    collect(t, thin)
    assert len(FakeLLM.seen) == 3 and thin.NUDGE not in str(FakeLLM.seen)   # tested -> no nudge
    FakeLLM.script, FakeLLM.seen = [{"calls": [("write_file", {"path": "a", "content": "x"})]}, {"content": "Done."},
                                    {"calls": [("write_file", {"path": "a", "content": "y"})]}, {"content": "Done again."}], []
    t, _ = setup(llm, monkeypatch, {"titan_test_nudge": True}, {})
    collect(t, thin)
    assert len(FakeLLM.seen) == 4 and str(FakeLLM.seen[-1]).count("Automated harness note") == 1   # nudged once only


def test_system_prompt_untouched_by_either(llm, monkeypatch):
    FakeLLM.script = [{"calls": [("write_file", {"path": "a", "content": "x"})]}, {"content": "Done."},
                      {"calls": [("bash", {"command": "t"})]}, {"content": "ok"}]
    t, _ = setup(llm, monkeypatch, {"titan_test_nudge": True, "titan_round_thinking_budget": 128}, {})
    collect(t, thin)
    firsts = {str(b["messages"][0]) for b in FakeLLM.seen}
    assert len(firsts) == 1                                                  # same first message every round: cache kept
    for b in FakeLLM.seen:                                                    # each request extends the previous one
        assert b["messages"][:len(FakeLLM.seen[0]["messages"])] == FakeLLM.seen[0]["messages"]
