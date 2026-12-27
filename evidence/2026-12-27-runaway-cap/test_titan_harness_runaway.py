"""titan patch 72: the thin loop sends no max_tokens when the user set none (a fixed 4096 cut glm53 off mid-thought), but
one runaway reply must not run to the end of the context (12-27: a looping tool call streamed for 2.6 h). So it sends
RUNAWAY_CAP when the context has room for it, nothing when it hasn't (vLLM rejects a max_tokens that doesn't fit), and
the user's own limit unchanged."""
from tests.test_titan_harness import FakeLLM, llm, collect   # noqa: F401  (fixtures)
from src.titan_harness import thin, turn as T


def run(url, monkeypatch, ctx, **kw):
    monkeypatch.setattr("src.model_context.budget_context_for_model", lambda *a, **k: ctx)
    FakeLLM.script = [{"content": "Hi."}]
    t = T.Turn(endpoint_url=url, model="m", messages=[{"role": "user", "content": "hi"}], max_rounds=2, **kw)
    monkeypatch.setattr(t, "schemas", lambda: [])
    collect(t, thin)
    return FakeLLM.seen[0].get("max_tokens", "absent")


def test_cap_sent_when_the_context_has_room(llm, monkeypatch):
    assert run(llm, monkeypatch, 262144) == thin.RUNAWAY_CAP == 32768


def test_no_cap_when_it_would_not_fit(llm, monkeypatch):
    assert run(llm, monkeypatch, 32768) == "absent"      # the remaining context is the bound, as before


def test_no_cap_when_the_context_is_unknown(llm, monkeypatch):
    assert run(llm, monkeypatch, 0) == "absent"


def test_user_limit_wins(llm, monkeypatch):
    assert run(llm, monkeypatch, 262144, max_tokens=5000) == 5000
