"""titan patch 64: the alternative agent loops get the email context Odysseus's own loop gives the model: the email
open in the reader (so "reply to this" targets it), an email draft or a form-backed PDF open in the editor (with their
own rules), and the saved writing styles when the turn writes email (style text as untrusted data, the fixed identity
rules in the system prompt)."""
from types import SimpleNamespace

import pytest

from src.titan_harness import turn as T


@pytest.fixture(autouse=True)
def _no_clock(monkeypatch):     # titan patch 65 adds a date/time message; these tests count the other context messages
    monkeypatch.setattr("src.user_time.current_datetime_context_message", lambda now_utc=None: None)
    monkeypatch.setattr("src.agent_loop._backend_runtime_context_message", lambda: None)   # titan patch 66

PDF = "<!-- pdf_form_source upload_id=u9 -->\n## Page 1\n- **Name:**  <!-- field=name type=text -->"


@pytest.fixture()
def env(monkeypatch):
    settings = {"email_writing_style": "", "document_writing_style": "", "email_writing_styles_by_account": {}}
    monkeypatch.setattr("src.settings.load_settings", lambda: settings)
    monkeypatch.setattr("routes.prefs_routes._load_for_user", lambda owner=None: {"skills_enabled": False})
    monkeypatch.setattr("src.integrations.get_integrations_prompt", lambda: "")
    monkeypatch.setattr("src.pdf_form_doc.find_source_upload_id", lambda raw: "u9" if "pdf_form_source" in raw else None)
    return settings


def mk(request="Reply and say thanks, I will be there.", **kw):
    msgs = [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "ok"},
            {"role": "user", "content": request}]
    return T.Turn(endpoint_url="http://127.0.0.1:9/v1", model="m", messages=msgs, owner="u", **kw)


EMAIL = {"uid": "4711", "folder": "INBOX", "account": "work", "subject": "Dinner Friday?", "from": "Ana <ana@x.org>",
         "body_preview": "Are you coming on Friday at 7?"}


def test_open_email_goes_next_to_the_request_as_untrusted_data(env):
    t = mk(active_email=dict(EMAIL))
    assert [m["role"] for m in t.history] == ["user", "assistant", "user", "user"]
    ctx = t.history[2]["content"]
    assert "UNTRUSTED" in ctx and "ACTIVE EMAIL OPEN" in ctx and "UID: 4711" in ctx and "Ana <ana@x.org>" in ctx
    assert "Are you coming on Friday at 7?" in ctx and 'uid="4711"' in ctx and 'account="work"' in ctx
    assert "draft_email_reply" in ctx
    assert t.history[3]["content"].startswith("Reply and say thanks")
    assert "Dinner Friday" not in t.system_prompt()                  # mail content never in the trusted prompt


def test_no_email_no_uid_nothing_added(env):
    assert len(mk(request="What is 2+2?").history) == 3
    assert len(mk(request="What is 2+2?", active_email={"uid": ""}).history) == 3


def test_email_draft_in_the_editor_wins_over_the_reader(env):
    draft = SimpleNamespace(id="e1", title="Re: Dinner Friday?", language="email",
                            current_content="To: ana@x.org\nSubject: Re: Dinner Friday?\n---\n\n"
                                            "---------- Previous message ----------\nAre you coming?")
    t = mk(active_document=draft, active_email=dict(EMAIL))
    ctx = [m["content"] for m in t.history[:-1] if "ACTIVE" in m["content"]]
    assert len(ctx) == 1 and "ACTIVE EMAIL DRAFT" in ctx[0] and "update_document" in ctx[0]
    assert "To: ana@x.org" in ctx[0] and "UNTRUSTED" in ctx[0]


def test_headers_alone_make_a_draft(env):
    doc = SimpleNamespace(id="d", title="untitled", language="markdown", current_content="To: a@b.c\nSubject: hi\n---\nyo")
    assert "ACTIVE EMAIL DRAFT" in mk(active_document=doc).history[2]["content"]


def test_form_backed_pdf_gets_form_mode(env):
    doc = SimpleNamespace(id="f", title="Tax form", language="markdown", current_content=PDF)
    ctx = mk(request="Fill in my name: Bo", active_document=doc).history[2]["content"]
    assert "ACTIVE PDF FORM" in ctx and "field=name" in ctx and "NEVER invent values" in ctx
    assert "1\t<!--" not in ctx                                       # no line numbers in form mode


def test_writing_style_only_for_email_turns_and_only_when_saved(env):
    assert not any("WRITING STYLE" in m["content"] for m in mk(active_email=dict(EMAIL)).history)   # none saved
    env.update(email_writing_style="Hiya X,\n...\nBest,\nSam", email_writing_styles_by_account={"work": "Dear X, -- Sam W."})
    t = mk(active_email=dict(EMAIL))
    st = [m["content"] for m in t.history if "EMAIL CONVENTIONS" in m["content"]]
    assert len(st) == 1 and "Dear X, -- Sam W." in st[0] and "UNTRUSTED" in st[0]   # the account's own style wins
    rules = [m["content"] for m in t.history if T.Turn.EMAIL_RULES in m["content"]]
    assert len(rules) == 1 and "UNTRUSTED" not in rules[0]           # fixed rules: plain text, next to the request
    plain = mk(request="What is 2+2?")
    assert len(plain.history) == 3
    assert t.system_prompt() == plain.system_prompt()               # system prompt unchanged: prefix cache kept
    assert len(mk(request="Reply in German: how are you?").history) == 3   # "reply" alone is not an email turn
    t = mk(request="Write an email to my landlord about the heating.")
    assert any("Hiya X" in m["content"] for m in t.history) and any(T.Turn.EMAIL_RULES in m["content"] for m in t.history)


def test_plain_document_is_unchanged(env):
    doc = SimpleNamespace(id="d1", title="Notes", language="markdown", current_content="line one\nlien two")
    ctx = mk(request="Fix the typo.", active_document=doc).history[2]["content"]
    assert ctx.count("ACTIVE DOCUMENT") == 1 and "1\tline one\n2\tlien two" in ctx
