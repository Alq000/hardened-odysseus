"""titan patch 57: the alternative agent loops honour plan mode, an approved plan, the document open in the editor and the uploaded-files manifest,
like Odysseus's own loop (src/agent_loop.py: PLAN_MODE_DIRECTIVE, plan_mode_disabled_tools, build_active_plan_note,
the ACTIVE DOCUMENT block)."""
import json
import asyncio
from types import SimpleNamespace

import pytest

from src.agent_loop import PLAN_MODE_DIRECTIVE
from src.titan_harness import turn as T


@pytest.fixture(autouse=True)
def _no_clock(monkeypatch):     # titan patch 65 adds a date/time message; these tests count the other context messages
    monkeypatch.setattr("src.user_time.current_datetime_context_message", lambda now_utc=None: None)
    monkeypatch.setattr("src.agent_loop._backend_runtime_context_message", lambda: None)   # titan patch 66

MSGS = [{"role": "user", "content": "earlier question"}, {"role": "assistant", "content": "earlier answer"},
        {"role": "user", "content": "Fix the typo in line 2."}]


def mk(**kw):
    return T.Turn(endpoint_url="http://127.0.0.1:9/v1", model="m", messages=list(MSGS), **kw)


def run(gen):
    async def go():
        return [x async for x in gen]
    return asyncio.run(go())


def test_plan_mode_is_read_only_with_the_directive_first():
    t = mk(plan_mode=True)
    assert {"bash", "create_document", "write_file"} & t.disabled         # mutators are denied
    assert t.system_prompt().startswith(PLAN_MODE_DIRECTIVE)


def test_plan_mode_refuses_mcp_and_disabled_tools_without_running_them(monkeypatch):
    import src.tool_execution as TE

    async def boom(*a, **k):
        raise AssertionError("must not execute in plan mode")
    monkeypatch.setattr(TE, "execute_tool_block", boom)
    t = mk(plan_mode=True)
    for name in ("mcp__4d841633__br_click", sorted({"bash", "create_document", "write_file"} & t.disabled)[0]):
        out = run(t.run_tool(name, {}, 1))
        assert out[-1]["ok"] is False and out[-1]["text"].startswith("Plan mode:"), name
        types = [json.loads(c[6:])["type"] for c in out[:-1]]
        assert types == ["tool_start", "tool_output"], (name, types)   # a normal tool card with the plan-mode message as result


def test_normal_mode_is_unchanged():
    t = mk()
    assert PLAN_MODE_DIRECTIVE not in t.system_prompt() and "ACTIVE PLAN" not in t.system_prompt()
    assert t.history == T.Turn._history(MSGS)


def test_approved_plan_is_pinned():
    t = mk(approved_plan="- [x] step one\n- [ ] step two")
    p = t.system_prompt()
    assert "## ACTIVE PLAN" in p and p.rstrip().endswith("- [ ] step two")


def test_open_document_goes_next_to_the_request_with_line_numbers():
    doc = SimpleNamespace(id="d1", title="Notes", language="markdown", current_content="line one\nlien two")
    t = mk(active_document=doc)
    assert [m["role"] for m in t.history] == ["user", "assistant", "user", "user"]
    ctx = t.history[2]["content"]
    assert "ACTIVE DOCUMENT" in ctx and "1\tline one\n2\tlien two" in ctx and 'Title: "Notes"' in ctx
    assert t.history[3]["content"] == "Fix the typo in line 2."


def test_email_drafts_get_the_draft_block_not_line_numbers():   # titan patch 64 (was: left to Odysseus)
    doc = SimpleNamespace(id="e1", title="Re: hi", language="email", current_content="To: a@b.c\n---\nhi")
    ctx = mk(active_document=doc).history[2]["content"]
    assert "ACTIVE EMAIL DRAFT" in ctx and "1\tTo:" not in ctx


def test_uploaded_files_manifest_goes_next_to_the_request():
    t = mk(uploaded_files=[{"id": "u1", "name": "report.pdf", "mime": "application/pdf", "size": 1234,
                            "path": "/data/uploads/u1/report.pdf"}])
    assert [m["role"] for m in t.history] == ["user", "assistant", "user", "user"]
    assert "path=/data/uploads/u1/report.pdf" in t.history[2]["content"] and "read_file" in t.history[2]["content"]
    assert t.history[3]["content"] == "Fix the typo in line 2."
