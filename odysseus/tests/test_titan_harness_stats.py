"""titan patch 62: the thin loop's metrics carry the message-stats fields Odysseus's loop sends (footer tok/s, popup
speed, time to first token, context %, rounds, real token counts), so switching loops doesn't empty the stats; and
at the round limit it sends rounds_exhausted, so the UI offers "Continue" as with Odysseus's loop."""
import pytest

from tests.test_titan_harness import FakeLLM, llm, collect, make_turn   # noqa: F401  (fixtures)
from src.titan_harness import thin


def metrics(evs):
    m = [e for e in evs if e.get("type") == "metrics"]
    assert m, "no metrics event"
    return m[-1]["data"]


@pytest.fixture()
def ctx(monkeypatch):
    monkeypatch.setattr("src.model_context.budget_context_for_model", lambda url, model, fallback=0: 1000)


def test_plain_answer_has_the_footer_and_popup_fields(llm, monkeypatch, ctx):
    FakeLLM.script = [{"think": "hmm", "content": "It is 42."}]
    d = metrics(collect(make_turn(llm, monkeypatch, []), thin)[0])
    assert d["input_tokens"] == 10 and d["output_tokens"] == 5 and d["total_tokens"] == 15   # the fake's usage
    assert d["usage_source"] == "real" and d["agent_rounds"] == 1
    assert d["tokens_per_second"] > 0 and d["tps_source"] == "computed"
    assert 0 <= d["time_to_first_token"] <= d["response_time"]
    assert d["context_length"] == 1000 and d["request_context_tokens"] == 10 and d["context_percent"] == 1.0


def test_tool_round_sums_tokens_and_uses_the_last_prompt_for_context(llm, monkeypatch, ctx):
    FakeLLM.script = [{"calls": [("web_search", {"query": "x"})]}, {"content": "Answer."}]
    d = metrics(collect(make_turn(llm, monkeypatch, []), thin)[0])
    assert d["input_tokens"] == 20 and d["output_tokens"] == 10 and d["agent_rounds"] == 2
    assert d["context_percent"] == 1.0                      # last round's prompt (10 of 1000), not the sum


def test_question_to_the_user_keeps_the_counts(llm, monkeypatch, ctx):
    FakeLLM.script = [{"calls": [("ask_user", {"question": "Which city?", "options": [{"label": "A"}, {"label": "B"}]})]}]
    t = make_turn(llm, monkeypatch, [])
    monkeypatch.setattr(t, "schemas", lambda: [{"type": "function", "function": {"name": "ask_user", "parameters": {"type": "object"}}}])

    async def fake_run_tool(name, args, rnd, cid=None):
        yield {"text": "asked", "ok": True, "ask_user": {"question": "Which city?"}}
    monkeypatch.setattr(t, "run_tool", fake_run_tool)
    d = metrics(collect(t, thin)[0])
    assert d.get("awaiting_user") is True and d["input_tokens"] == 10 and d["total_tokens"] == 15


def test_unknown_context_window_leaves_context_out(llm, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no /models")
    monkeypatch.setattr("src.model_context.budget_context_for_model", boom)
    FakeLLM.script = [{"content": "ok"}]
    d = metrics(collect(make_turn(llm, monkeypatch, []), thin)[0])
    assert "context_percent" not in d and d["tokens_per_second"] > 0


def test_round_limit_offers_continue(llm, monkeypatch, ctx):
    FakeLLM.script = [{"calls": [("web_search", {"query": str(i)})]} for i in range(3)] + [{"content": "Best effort."}]
    monkeypatch.setattr(thin, "_round_limit", lambda t: t.max_rounds)   # titan patch 76: Odysseus's limit (3)
    evs, _ = collect(make_turn(llm, monkeypatch, []), thin)            # make_turn: max_rounds=3
    ex = [e for e in evs if e.get("type") == "rounds_exhausted"]
    assert ex and ex[0]["rounds"] == 3
    d = metrics(evs)
    assert d["exhausted"] is True and d["input_tokens"] == 40 and d["output_tokens"] == 20   # 4 calls x (10 + 5)
