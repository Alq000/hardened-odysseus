"""titan patch 46: the agent browser's tools and mail reads are not "unverified external effects"; mail_send is."""
import pytest
from tests.test_effect_verification_adapters import act, journal_for, store  # noqa: F401  (store = fixture)
from src.agent_runtime import effect_adapters as adapters
from src.agent_runtime import effects as fx
from src.agent_runtime.resources import ExternalResource
from src.agent_runtime.remote_resources import BoundBackendOperation


def run(store, monkeypatch, bare):
    tool = f"mcp__titanbr__{bare}"
    remote = ExternalResource("mcp", "endpoint", "titanbr", tool, "inc-1")
    bound = BoundBackendOperation(remote, "request", "alice", "thread", tool, "{}")
    journal = journal_for(store)
    act(journal, monkeypatch, adapters.DispatchCapture(backend=bound), tool,
        result={"output": "ok", "exit_code": 0})
    claims = journal.effects.history().claims
    return bool(claims) and claims[0].external


@pytest.mark.parametrize("bare", ["br_open", "br_read", "br_scroll", "br_click", "br_type", "mail_read"])
def test_browser_and_mail_reads_are_not_external(store, monkeypatch, bare):
    assert not run(store, monkeypatch, bare)


def test_mail_send_still_is(store, monkeypatch):
    assert run(store, monkeypatch, "mail_send")
