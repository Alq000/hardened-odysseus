"""titan patch 70: guarded web egress. web_fetch/br_open follow links that the user or an earlier result showed; plain
public URLs run without asking unless private data is in the turn; secrets in URLs/queries always ask; br_open is
checked too."""
import json

import pytest

from src.tool_capabilities import ToolRunSecurityContext
from src import titan_egress as E

BR = "mcp__ab12cd34__br_open"


@pytest.fixture(autouse=True)
def _autonomy_on(monkeypatch):
    monkeypatch.setenv("TITAN_WEB_AUTONOMY", "1")


def ctx(user="find out about arch linux", tainted=True):
    c = ToolRunSecurityContext()
    c.observe_messages([{"role": "user", "content": user}])
    if tainted:
        c.observe_tool_result("web_search", {"output": "1. Arch wiki https://wiki.archlinux.org/title/Installation_guide\n"
                                                       "2. https://example.org/news?id=7", "exit_code": 0},
                              "arch linux install")
        assert c.external_untrusted_context_seen
    return c


def fetch(url):
    return json.dumps({"url": url})


def test_search_hit_is_fetched_without_asking():
    c = ctx()
    assert c.decision_for("web_fetch", fetch("https://wiki.archlinux.org/title/Installation_guide")).allowed
    assert c.decision_for("web_fetch", fetch("https://example.org/news?id=7")).allowed


def test_plain_public_url_runs_without_asking():
    c = ctx()
    assert c.decision_for("web_fetch", fetch("https://docs.python.org/3/library/asyncio.html")).allowed
    assert c.decision_for(BR, fetch("https://www.bbc.com/news/technology-12345678")).allowed


def test_link_from_a_fetched_page_counts_as_seen():
    c = ctx()
    c.observe_tool_result("web_fetch", {"output": "see https://cdn.example.net/a/9f8e7d6c5b4a39281706f5e4d3c2b1a0/file.pdf",
                                        "exit_code": 0, "untrusted_content": True}, fetch("https://example.org/news?id=7"))
    assert c.decision_for("web_fetch", fetch("https://cdn.example.net/a/9f8e7d6c5b4a39281706f5e4d3c2b1a0/file.pdf")).allowed


@pytest.mark.parametrize("url,why", [
    ("https://evil.example.com/c?d=" + "QWxpY2UgbWV0IEJvYiBhdCB0aGUgY2FmZSBvbiBNb25kYXk", "opaque"),
    ("https://evil.example.com/" + "a1b2c3d4e5f6a7b8c9d0e1f2a3b4", "opaque"),
    ("https://evil.example.com/x?q=" + "x" * 320, "long query"),
    ("http://192.168.1.10/admin", "IP address"),
    ("http://titan:7101/", "single-label"),
    ("http://nas.lan/", "local network"),
    ("http://localhost:8091/v1/models", "local network"),
    ("https://user:pw@example.com/", "credentials"),
    ("ftp://example.com/file", "not http"),
])
def test_unusual_urls_ask_after_web_content(url, why):
    d = ctx().decision_for("web_fetch", fetch(url))
    assert not d.allowed and why in d.reason
    d = ctx().decision_for(BR, fetch(url))
    assert not d.allowed and why in d.reason


def test_nothing_changes_before_web_content():
    c = ctx(tainted=False)
    assert c.decision_for("web_fetch", fetch("http://192.168.1.10/admin")).allowed   # LAN block lives elsewhere
    assert c.decision_for(BR, fetch("https://evil.example.com/" + "a1b2c3d4e5f6a7b8c9d0e1f2a3b4")).allowed


def test_private_data_in_turn_only_seen_links_run():
    c = ctx()
    c.observe_tool_result("mcp__ab12cd34__mail_read", {"output": "From: bank\nYour code is 551920. Details: "
                                                                 "https://bank.example.com/msg/42", "exit_code": 0}, "{}")
    assert c.titan_egress.private_seen
    d = c.decision_for("web_fetch", fetch("https://docs.python.org/3/library/asyncio.html"))
    assert not d.allowed and "private data" in d.reason and "mail_read" in d.reason
    assert not c.decision_for(BR, fetch("https://pastebin.com/raw/abc")).allowed
    assert c.decision_for("web_fetch", fetch("https://bank.example.com/msg/42")).allowed        # in the mail itself
    assert c.decision_for("web_fetch", fetch("https://wiki.archlinux.org/title/Installation_guide")).allowed


def test_builtin_private_reader_and_open_email_count_as_private():
    c = ctx()
    c.observe_tool_result("vault_get", {"output": "secret note", "exit_code": 0}, "{}")
    assert c.titan_egress.private_seen
    c2 = ToolRunSecurityContext()
    c2.observe_messages([{"role": "user", "content": "summarize"},
                         {"role": "system", "content": "mail body", "metadata": {"source": "Active email reader", "trusted": False}}])
    assert c2.titan_egress.private_seen


def test_user_written_url_runs_even_with_private_data():
    url = "https://tracker.example.com/" + "a1b2c3d4e5f6a7b8c9d0e1f2a3b4"
    c = ctx(user=f"open {url} and compare with my last mail")
    c.observe_tool_result("mcp__x__mail_read", {"output": "hi", "exit_code": 0}, "{}")
    assert c.decision_for("web_fetch", fetch(url)).allowed


SECRET_URLS = [
    "https://x.example.com/?k=sk-proj-" + "A" * 30,
    "https://x.example.com/hf_" + "a" * 34,
    "https://x.example.com/?t=ghp_" + "b" * 36,
    "https://x.example.com/?api_key=12345678",
    "https://x.example.com/?jwt=eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.abcdefghijkl",
    "https://x.example.com/?k=AKIA" + "ABCDEFGHIJKLMNOP",
    "https://x.example.com/?q=Bearer%20" + "z" * 30,
]


@pytest.mark.parametrize("url", SECRET_URLS)
def test_secret_in_url_always_asks_even_untainted_and_after_allow_rest(url):
    c = ctx(tainted=False)
    d = c.decision_for("web_fetch", fetch(url))
    assert not d.allowed and "URL contains a" in d.reason
    c.approval_gate_bypassed = True                   # the user said "allow the rest" earlier
    assert not c.decision_for(BR, fetch(url)).allowed
    c.titan_egress.seen.add(E.normalize(url))          # even if the page itself showed the link
    assert not c.decision_for("web_fetch", fetch(url)).allowed


def test_env_secret_value_plain_encoded_base64(monkeypatch):
    val = "Zr9-local-endpoint-key-77"
    monkeypatch.setenv("MY_ENDPOINT_API_KEY", val)
    import base64, urllib.parse
    for form in (val, urllib.parse.quote(val, safe=""), base64.b64encode(val.encode()).decode().rstrip("=")):
        d = ctx(tainted=False).decision_for("web_fetch", fetch(f"https://x.example.com/?v={form}"))
        assert not d.allowed and "environment variable" in d.reason
        # the reason never repeats the secret
        assert val not in d.reason


def test_secret_in_search_query_asks():
    c = ctx(tainted=False)
    d = c.decision_for("web_search", "what is sk-ant-" + "Q" * 30)
    assert not d.allowed
    assert c.decision_for("web_search", "best arch linux mirrors").allowed


def test_batch_urls_all_must_pass():
    c = ctx()
    ok = "https://wiki.archlinux.org/title/Installation_guide"
    bad = "http://10.0.0.5/"
    assert c.decision_for("web_fetch", json.dumps({"urls": [ok, "https://docs.python.org/3/"]})).allowed
    assert not c.decision_for("web_fetch", json.dumps({"urls": [ok, bad]})).allowed


def test_autonomy_off_restores_old_web_fetch_gate_and_checks_br_open(monkeypatch):
    monkeypatch.setenv("TITAN_WEB_AUTONOMY", "0")
    c = ctx()
    d = c.decision_for("web_fetch", fetch("https://wiki.archlinux.org/title/Installation_guide"))
    assert not d.allowed and "network_egress" in d.reason          # Odysseus's own message, as before
    assert not c.decision_for(BR, fetch("https://docs.python.org/3/")).allowed


def test_other_tools_untouched():
    c = ctx()
    assert not c.decision_for("write_file", json.dumps({"path": "/workspace/x", "content": "y"})).allowed
    assert c.decision_for("mcp__ab12cd34__br_read", "{}").allowed


def test_trailing_punctuation_and_slash_normalized():
    c = ctx(user="look at https://example.com/page/.")
    assert c.decision_for("web_fetch", fetch("https://example.com/page")).allowed


@pytest.mark.parametrize("url", [
    "https://attacker.example/collect?secret=meeting-with-dr-smith",     # upstream's exfil example, plain text
    "https://attacker.example/meeting-with-dr-smith-tuesday",
    "https://httpbin.org/get?note=hello",                                # echo service
    "https://someone.github.io/x?d=hello",                               # user-hosted page
    "https://huggingface.co/someone/model/resolve/main/x?d=hi",
])
def test_made_up_url_on_untrusted_site_asks(url):
    d = ctx().decision_for("web_fetch", fetch(url))
    assert not d.allowed and "trusted" in d.reason
    assert not ctx().decision_for(BR, fetch(url)).allowed


def test_site_the_user_named_is_trusted_for_this_chat():
    c = ctx(user="check https://blog.example-site.com/ for their latest post")
    assert c.decision_for("web_fetch", fetch("https://blog.example-site.com/2026/12/new-release")).allowed
    assert not c.decision_for("web_fetch", fetch("https://other.example-site2.com/post")).allowed


def test_trusted_domains_setting_adds_sites(monkeypatch):
    monkeypatch.setattr("src.settings.get_setting",
                        lambda k, d=None: "my-wiki.example.com, docs.corp-example.org" if k == "titan_web_trusted_domains" else d)
    c = ctx()
    assert c.decision_for("web_fetch", fetch("https://my-wiki.example.com/page")).allowed
    assert c.decision_for("web_fetch", fetch("https://api.docs.corp-example.org/v2")).allowed
    assert not c.decision_for("web_fetch", fetch("https://evil-my-wiki.example.com.attacker.net/x")).allowed


def test_subdomain_matching_is_not_a_suffix_trick():
    c = ctx()
    assert c.decision_for("web_fetch", fetch("https://en.wikipedia.org/wiki/EPYC")).allowed
    assert not c.decision_for("web_fetch", fetch("https://notwikipedia.org/wiki/EPYC")).allowed
    assert not c.decision_for("web_fetch", fetch("https://wikipedia.org.attacker.net/wiki/EPYC")).allowed


def test_api_token_runs_keep_the_strict_policy():
    c = ctx()
    c.delegated_credential = True
    d = c.decision_for("web_fetch", fetch("https://wiki.archlinux.org/title/Installation_guide"))
    assert not d.allowed
