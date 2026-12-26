"""titan patch 66: the alternative agent loops get the workspace context Odysseus's loop adds itself: the workspace
coding rules (path, inspect first, edit tools, verify) in the system prompt and the workspace's AGENTS.md, the client
runtime facts and the backend container's capabilities as untrusted data next to the request. Odysseus's
suppress_local_context flag turns all local context off, as in its loop."""
from types import SimpleNamespace

import pytest

from src.titan_harness import turn as T

MSGS = [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "Make the tests pass."}]


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr("src.user_time.current_datetime_context_message", lambda now_utc=None: None)
    monkeypatch.setattr("src.agent_loop._backend_runtime_context_message", lambda: None)
    monkeypatch.setattr("routes.prefs_routes._load_for_user", lambda owner=None: {"skills_enabled": False})
    monkeypatch.setattr("src.integrations.get_integrations_prompt", lambda: "")


def mk(**kw):
    return T.Turn(endpoint_url="http://127.0.0.1:9/v1", model="m", messages=list(MSGS), **kw)


def test_workspace_gets_the_coding_rules_and_agents_md(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Run `make check` before you finish.", encoding="utf-8")
    t = mk(workspace=str(tmp_path))
    p = t.system_prompt()
    assert "## Workspace coding mode" in p and f"Active workspace: `{tmp_path}`" in p
    assert "make check" not in p                                     # project text never in the trusted prompt
    assert [m["role"] for m in t.history] == ["user", "assistant", "user", "user"]
    assert "make check" in t.history[2]["content"] and "UNTRUSTED" in t.history[2]["content"]
    assert t.history[3]["content"] == "Make the tests pass."


def test_no_workspace_no_rules():
    t = mk()
    assert "Workspace coding mode" not in t.system_prompt() and len(t.history) == 3


def test_client_runtime_facts_and_backend_context_are_added(monkeypatch):
    from src.prompt_security import untrusted_context_message
    monkeypatch.setattr("src.agent_loop._backend_runtime_context_message",
                        lambda: untrusted_context_message("backend runtime context", "containerized=true"))
    t = mk(client_runtime_context={"surface": "web", "os": "linux"})
    ctx = "\n".join(m["content"] for m in t.history[:-1])
    assert "containerized=true" in ctx and t.history[-1]["content"] == "Make the tests pass."


def test_suppress_local_context_drops_all_local_context(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Run `make check`.", encoding="utf-8")
    doc = SimpleNamespace(id="d", title="Notes", language="markdown", current_content="secret notes")
    t = mk(workspace=str(tmp_path), active_document=doc, active_email={"uid": "1", "subject": "x"},
           suppress_local_context=True)
    assert t.history == T.Turn._history(MSGS)
    assert "Workspace coding mode" not in t.system_prompt()
