"""titan patch 65: the alternative agent loops get the current date and time in the user's timezone, as Odysseus's loop
does: a user-role message next to the request (the system prompt stays the same for the server's prefix cache)."""
from datetime import datetime, timezone

import pytest

from src.titan_harness import turn as T

MSGS = [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "What time is it?"}]


@pytest.fixture(autouse=True)
def _no_runtime(monkeypatch):   # titan patch 66 adds the backend runtime context in containers
    monkeypatch.setattr("src.agent_loop._backend_runtime_context_message", lambda: None)


def mk():
    return T.Turn(endpoint_url="http://127.0.0.1:9/v1", model="m", messages=list(MSGS))


def test_clock_goes_next_to_the_request_in_the_users_timezone(monkeypatch):
    import src.user_time as U
    real = U.current_datetime_context_message
    monkeypatch.setattr(U, "current_datetime_context_message",
                        lambda now_utc=None: real(datetime(2026, 12, 26, 22, 30, tzinfo=timezone.utc)))
    t = mk()
    assert [m["role"] for m in t.history] == ["user", "assistant", "user", "user"]
    ctx = t.history[2]["content"]
    assert ctx.startswith("[Context — current date/time") and "2026" in ctx
    assert t.history[3]["content"] == "What time is it?"
    assert "current date/time" not in t.system_prompt()        # the cached system prompt does not change per minute


def test_clock_failure_is_harmless(monkeypatch):
    def boom(now_utc=None):
        raise RuntimeError("no tz")
    monkeypatch.setattr("src.user_time.current_datetime_context_message", boom)
    assert mk().history == T.Turn._history(MSGS)
