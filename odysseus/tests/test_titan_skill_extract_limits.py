"""titan patch 51: skill extraction on a local endpoint gets low effort, a long timeout and no retries."""
import asyncio
from services.memory import skill_extractor as S


class Sess:
    def get_context_messages(self):
        return [{"role": "user", "content": "do x"}, {"role": "assistant", "content": "done"}]


def run(url, monkeypatch):
    seen = {}
    async def fake(u, m, msgs, **kw):
        seen.update(kw); return "null"
    monkeypatch.setattr("src.llm_core.llm_call_async", fake)
    monkeypatch.setattr("src.utility_effort.effort_for_call", lambda *a, **k: "high")
    asyncio.run(S.maybe_extract_skill(Sess(), None, url, "m", {}, round_count=3, tool_count=3))
    return seen


def test_local_endpoint(monkeypatch):
    monkeypatch.delenv("TITAN_SKILL_EXTRACT_TIMEOUT", raising=False)
    kw = run("http://127.0.0.1:8092/v1/chat/completions", monkeypatch)
    assert kw["timeout"] == 180 and kw["reasoning_effort"] == "low" and kw["max_retries"] == 0
    monkeypatch.setenv("TITAN_SKILL_EXTRACT_TIMEOUT", "5")
    assert run("http://127.0.0.1:8092/v1/chat/completions", monkeypatch)["timeout"] == 30


def test_hosted_endpoint_unchanged(monkeypatch):
    kw = run("https://api.example.com/v1/chat/completions", monkeypatch)
    assert kw["timeout"] == 30 and kw["reasoning_effort"] == "high" and "max_retries" not in kw
