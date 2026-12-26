"""titan patch 63: the alternative agent loops get the user's matching skills and the enabled API integrations, like
Odysseus's own loop: same preferences (on/off, auto-approve, confidence, how many), untrusted-data wrapper, next to
the request."""
import pytest

from src.titan_harness import turn as T


@pytest.fixture(autouse=True)
def _no_clock(monkeypatch):     # titan patch 65 adds a date/time message; these tests count the other context messages
    monkeypatch.setattr("src.user_time.current_datetime_context_message", lambda now_utc=None: None)
    monkeypatch.setattr("src.agent_loop._backend_runtime_context_message", lambda: None)   # titan patch 66

MSGS = [{"role": "user", "content": "earlier question"}, {"role": "assistant", "content": "earlier answer"},
        {"role": "user", "content": "Turn clip.mp4 into a small gif."}]
SKILL = {"name": "video-to-gif", "description": "Make a small GIF from a video.", "when_to_use": "a GIF from a clip",
         "procedure": ["ffmpeg palettegen", "ffmpeg paletteuse at 12 fps"], "pitfalls": ["keep it under 5 MB"],
         "verification": ["open the gif"]}


class FakeSM:
    calls, used = [], []

    def __init__(self, data_dir):
        pass

    def load(self, owner=None):
        return [SKILL]

    def get_relevant_skills(self, query, skills=None, threshold=0.3, max_items=5, min_confidence=0.0,
                            available_toolsets=None, platform=None, published_only=False):
        FakeSM.calls.append(dict(query=query, max_items=max_items, min_confidence=min_confidence,
                                 published_only=published_only))
        return list(skills or [])[:max_items]

    def record_use(self, name, owner=None):
        FakeSM.used.append((name, owner))


@pytest.fixture()
def env(monkeypatch):
    FakeSM.calls, FakeSM.used = [], []
    prefs = {}
    monkeypatch.setattr("services.memory.skills.SkillsManager", FakeSM)
    monkeypatch.setattr("routes.prefs_routes._load_for_user", lambda owner=None: prefs)
    monkeypatch.setattr("src.integrations.get_integrations_prompt", lambda: "")
    return prefs


def mk(**kw):
    return T.Turn(endpoint_url="http://127.0.0.1:9/v1", model="m", messages=list(MSGS), owner="u", **kw)


def test_matching_skill_goes_next_to_the_request_as_untrusted_data(env):
    t = mk()
    assert [m["role"] for m in t.history] == ["user", "assistant", "user", "user"]
    ctx = t.history[2]["content"]
    assert "UNTRUSTED" in ctx and "## Relevant skills for this request" in ctx and "### video-to-gif" in ctx
    assert "1. ffmpeg palettegen" in ctx and "Pitfalls: keep it under 5 MB" in ctx
    assert t.history[3]["content"] == "Turn clip.mp4 into a small gif."
    assert FakeSM.calls[0]["query"] == "Turn clip.mp4 into a small gif." and FakeSM.calls[0]["max_items"] == 3
    assert FakeSM.used == [("video-to-gif", "u")]                        # the skill's use counter, as Odysseus
    assert "video-to-gif" not in t.system_prompt()                      # never in the trusted system prompt


def test_preferences_are_respected(env):
    env.update(skills_enabled=False)
    assert len(mk().history) == 3 and FakeSM.calls == []
    env.update(skills_enabled=True, skill_max_injected=0)
    assert len(mk().history) == 3
    env.update(skill_max_injected=2, auto_approve_skills=False)
    mk()
    assert FakeSM.calls[-1]["published_only"] is True and FakeSM.calls[-1]["max_items"] == 2


def test_integrations_are_added_and_failures_are_harmless(env, monkeypatch):
    monkeypatch.setattr("src.integrations.get_integrations_prompt", lambda: "You have access to: weather API")
    t = mk()
    assert any("weather API" in m["content"] and "UNTRUSTED" in m["content"] for m in t.history[:-1])

    class Broken(FakeSM):
        def load(self, owner=None):
            raise RuntimeError("skills store unreadable")
    monkeypatch.setattr("services.memory.skills.SkillsManager", Broken)
    monkeypatch.setattr("src.integrations.get_integrations_prompt", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    assert [m["role"] for m in mk().history] == ["user", "assistant", "user"]   # nothing added, no crash
