"""titan patch 70: autonomous but guarded web egress for the agent.

Before: after any web/mail/browser result entered the turn ("tainted"), Odysseus asked the user to approve the
first web_fetch (NETWORK_EGRESS), while br_open (the agent browser - it can carry data out in a URL just as well)
ran without any check at all.

Now web_fetch and br_open share one policy (applied in ToolRunSecurityContext.decision_for):

  always (tainted or not, even after a "allow the rest" approval): a URL that contains a secret is never fetched
     without the user's OK - known token formats (OpenAI/Anthropic/HF/GitHub/GitLab/Slack/AWS/Google keys, JWTs,
     private-key blocks, age secret keys, bearer strings, user:password@ in the URL) and the exact values of
     secret-looking environment variables of this process (plain, url-encoded or base64).
     web_search queries get the same secret check.
  tainted turn, the URL is checked for where it came from (provenance):
     - the exact URL appeared in the user's own messages or in an earlier tool result of this turn (a search hit,
       a link on a fetched page) -> runs without asking: the model only follows a link, it can't have packed
       data into it;
     - otherwise, if private data (mail, vault, chats, memory reads, the open email) entered this turn -> ask;
     - otherwise it runs without asking only if it is plain navigation (public host name, http(s), no credentials,
       <= 512 chars, query <= 300 chars, no opaque blob) AND its site is one the user named in this chat or on the
       trusted list (big reference/docs/news sites whose page owners can't read access logs; setting
       titan_web_trusted_domains adds more). A made-up URL on any other site could carry chat text in its path
       or query to whoever runs that site (an injected page can ask for exactly that), so it asks.
  Anything this module doesn't allow falls back to Odysseus's normal exact approval card. The setting
  titan_web_autonomy (default on; env TITAN_WEB_AUTONOMY=0) switches the provenance/plain-navigation allowance
  off (= old behaviour, plus the secret check and br_open checking).
"""
from __future__ import annotations

import base64
import ipaddress
import json
import os
import re
from typing import Any, Iterable
from urllib.parse import unquote, urlsplit

MAX_SEEN_URLS = 4000
MAX_URL_LEN = 512
MAX_QUERY_LEN = 300

_URL_RE = re.compile(r"https?://[^\s<>\"'`\)\]\}|\\^]+", re.I)
_TRAILING = ".,;:!?'\""

_SECRET_PATTERNS = [
    (re.compile(r"sk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_\-]{20,}"), "api key (sk-...)"),
    (re.compile(r"\bhf_[A-Za-z0-9]{30,}"), "Hugging Face token"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}"), "GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}"), "GitHub token"),
    (re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}"), "GitLab token"),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}"), "Slack token"),
    (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"), "AWS key id"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{35}"), "Google API key"),
    (re.compile(r"\bya29\.[0-9A-Za-z_\-]{20,}"), "Google OAuth token"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), "JWT"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"AGE-SECRET-KEY-1[0-9A-Z]{20,}"), "age secret key"),
    (re.compile(r"(?i)\bbearer[ +:=]+[A-Za-z0-9_\-\.=]{20,}"), "bearer token"),
    (re.compile(r"(?i)[?&](?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|password|passwd|pwd)=[^&#]{6,}"),
     "credential parameter"),
]
_SECRET_ENV_NAME = re.compile(r"(?i)(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|COOKIE)")
_LOCAL_SUFFIXES = (".local", ".lan", ".internal", ".home", ".home.arpa", ".localdomain", ".localhost", ".intranet",
                   ".corp", ".private")
_PRIVATE_SOURCES = frozenset({"active email reader", "email writing style", "current chat uploaded files"})
_PRIVATE_MCP = frozenset({"mail_read", "mail_list"})
_EGRESS_TOOLS = frozenset({"web_fetch"})
_EGRESS_MCP = frozenset({"br_open"})
# 12-27 leak audit: tools whose arguments leave the machine in other ways (an install command can name any URL, typed
# text goes into a web page, a mail body goes to its recipient); their whole argument text gets the secret check too.
_CONTENT_EGRESS_MCP = frozenset({"ws_install", "br_type", "mail_send"})
# Sites where whoever wrote a page can't see who requested which URL (no per-request logs for page authors), so a
# URL the model makes up there can't carry data to an attacker. Deliberately NOT here: echo/request-bin services
# (httpbin), paste sites, reader proxies, link shorteners, user-hosted pages (github.io, readthedocs.io, netlify,
# vercel), Hugging Face (repo owners see download stats).
TRUSTED_DOMAINS = frozenset("""
wikipedia.org wikimedia.org wiktionary.org wikidata.org wikiquote.org wikibooks.org
python.org pypi.org github.com gitlab.com kernel.org archlinux.org debian.org ubuntu.com fedoraproject.org gnu.org
freedesktop.org nodejs.org npmjs.com deno.com deno.land rust-lang.org crates.io docs.rs go.dev golang.org
pytorch.org nvidia.com microsoft.com apple.com mozilla.org w3.org whatwg.org cppreference.com
rfc-editor.org ietf.org iana.org example.com example.org example.net arxiv.org
stackoverflow.com stackexchange.com superuser.com serverfault.com askubuntu.com ycombinator.com
britannica.com merriam-webster.com dictionary.com collinsdictionary.com
bbc.com bbc.co.uk reuters.com apnews.com theguardian.com nytimes.com
""".split())


def _short(name: Any) -> str:
    name = str(name or "")
    return name.rsplit("__", 1)[-1] if name.startswith("mcp__") else name


def is_egress_tool(name: Any) -> bool:
    """web_fetch and the agent browser's br_open: their decision depends on this module's run state"""
    name = str(name or "")
    return name in _EGRESS_TOOLS or (name.startswith("mcp__") and _short(name) in _EGRESS_MCP)


def autonomy_enabled() -> bool:
    env = os.getenv("TITAN_WEB_AUTONOMY")
    if env is not None:
        return env.strip().lower() not in {"0", "false", "no", "off"}
    try:
        from src.settings import get_setting
        return str(get_setting("titan_web_autonomy", True)).strip().lower() not in {"0", "false", "no", "off"}
    except Exception:  # noqa: BLE001
        return True


def _env_secrets() -> list[str]:
    out = []
    for k, v in os.environ.items():
        if v and len(v) >= 12 and _SECRET_ENV_NAME.search(k) and not v.startswith(("/", "http://", "https://")):
            out.append(v)
    return out


def find_secret(text: str) -> str | None:
    """Name of the first secret found in text (raw and url-decoded), or None. Never returns the secret itself."""
    if not text:
        return None
    variants = {text}
    try:
        variants.add(unquote(unquote(text)))
    except Exception:  # noqa: BLE001
        pass
    for t in variants:
        for rx, label in _SECRET_PATTERNS:
            if rx.search(t):
                return label
    for v in _env_secrets():
        forms = {v}
        try:
            forms.add(base64.b64encode(v.encode()).decode().rstrip("="))
            forms.add(base64.urlsafe_b64encode(v.encode()).decode().rstrip("="))
        except Exception:  # noqa: BLE001
            pass
        if any(f in t for f in forms for t in variants):
            return "value of a secret environment variable"
    return None


# titan patch 73: switches for what may run without asking AFTER web content entered the turn (setting
# titan_auto_after_web, comma list; empty = Odysseus asks as before). Secrets always ask (secret_reason runs first),
# API-token runs keep the strict policy, and "links" never applies once private data is in the turn or the URL is
# unusual (opaque data, long query, IP, credentials): it only drops the "site must be trusted or named by you" rule.
AFTER_WEB_GROUPS = {
    "links": ("web_fetch", "br_open"),
    "research": ("trigger_research",),
    "memory": ("manage_memory",),
    "documents": ("create_document", "update_document"),
    "chat_search": ("search_chats",),
}


def after_web_switches() -> set[str]:
    try:
        from src.settings import get_setting
        raw = get_setting("titan_auto_after_web", "") or ""
    except Exception:  # noqa: BLE001
        raw = ""
    if isinstance(raw, (list, tuple)):
        raw = ",".join(map(str, raw))
    return {g.strip() for g in str(raw).split(",") if g.strip() in AFTER_WEB_GROUPS}


def normalize(url: str) -> str:
    url = str(url or "").strip().rstrip(_TRAILING)
    try:
        p = urlsplit(url)
    except ValueError:
        return url
    path = p.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    q = f"?{p.query}" if p.query else ""
    return f"{p.scheme.lower()}://{(p.netloc or '').lower()}{path}{q}"


def urls_in(value: Any, limit: int = 400) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, str):
        try:
            value = json.dumps(value, ensure_ascii=False, default=str)
        except Exception:  # noqa: BLE001
            value = str(value)
    value = value.replace("\\/", "/")
    return [normalize(m.group(0)) for m in _URL_RE.finditer(value[:2_000_000])][:limit]


def tool_urls(tool_name: Any, content: Any) -> list[str]:
    """The URL(s) a web_fetch / br_open call would open ([] if it names none)."""
    payload: Any = content
    raw = content.strip() if isinstance(content, str) else ""
    if isinstance(payload, str):
        try:
            payload = json.loads(raw) if raw.startswith("{") else None
        except ValueError:
            payload = None
    out = []
    if isinstance(payload, dict):
        if isinstance(payload.get("urls"), list):
            for item in payload["urls"]:
                out.append(str((item.get("url") if isinstance(item, dict) else item) or "").strip())
        elif payload.get("url"):
            out.append(str(payload["url"]).strip())
    elif raw:
        out.append(raw.split("\n", 1)[0].strip())
    return [u for u in out if u]


def _host_problem(host: str) -> str | None:
    host = (host or "").strip(".").lower()
    if not host:
        return "no host"
    try:
        ipaddress.ip_address(host.strip("[]"))
        return "IP address instead of a host name"
    except ValueError:
        pass
    if host == "localhost" or host.endswith(_LOCAL_SUFFIXES):
        return "local network name"
    if "." not in host:
        return "single-label host name"
    if not re.fullmatch(r"[a-z0-9.\-]+", host):
        return "unusual host name"
    return None


def _opaque(text: str) -> bool:
    for run in re.findall(r"[A-Za-z0-9]+", text):
        if len(run) >= 40:
            return True
        if len(run) >= 24 and re.search(r"[A-Za-z]", run) and re.search(r"[0-9]", run):
            return True
    return False


def _trusted_domains() -> set[str]:
    out = set(TRUSTED_DOMAINS)
    try:
        from src.settings import get_setting
        extra = get_setting("titan_web_trusted_domains", "") or ""
    except Exception:  # noqa: BLE001
        extra = ""
    if isinstance(extra, (list, tuple)):
        extra = " ".join(map(str, extra))
    out.update(d.strip().lower().lstrip(".") for d in re.split(r"[\s,]+", str(extra)) if d.strip())
    return out


def _on(host: str, domains: Iterable[str]) -> bool:
    host = (host or "").lower().strip(".")
    return any(host == d or host.endswith("." + d) for d in domains)


def plain_navigation_problem(url: str) -> str | None:
    """None if the URL looks like ordinary navigation to a public site, else the reason it doesn't."""
    if len(url) > MAX_URL_LEN:
        return "very long URL"
    try:
        p = urlsplit(url)
    except ValueError:
        return "unparseable URL"
    if p.scheme.lower() not in {"http", "https"}:
        return "not http(s)"
    if p.username or p.password or "@" in (p.netloc or ""):
        return "credentials in the URL"
    hp = _host_problem(p.hostname or "")
    if hp:
        return hp
    if len(p.query) > MAX_QUERY_LEN:
        return "long query string"
    decoded = unquote(unquote(f"{p.path}?{p.query}"))
    if _opaque(decoded) or _opaque(p.hostname or ""):
        return "opaque data in the URL"
    return None


class EgressState:
    """Per-run memory: URLs the user wrote or tool results showed, and whether private data entered the run."""

    def __init__(self) -> None:
        self.seen: set[str] = set()
        self.user_hosts: set[str] = set()
        self.private_seen = False
        self.private_sources: list[str] = []

    def _add(self, urls: Iterable[str]) -> None:
        for u in urls:
            if len(self.seen) >= MAX_SEEN_URLS:
                return
            self.seen.add(u)

    def observe_messages(self, messages: Iterable[dict]) -> None:
        for m in messages or ():
            if not isinstance(m, dict):
                continue
            meta = m.get("metadata") if isinstance(m.get("metadata"), dict) else {}
            src = str(meta.get("source") or "").strip().casefold()
            if src in _PRIVATE_SOURCES:
                self._private(src)
            if m.get("role") == "user" and meta.get("trusted") is not False:
                urls = urls_in(m.get("content"))
                self._add(urls)
                for u in urls:
                    try:
                        h = (urlsplit(u).hostname or "").lower()
                    except ValueError:
                        h = ""
                    if h and not _host_problem(h):
                        self.user_hosts.add(h)

    def _private(self, src: str) -> None:
        self.private_seen = True
        if src not in self.private_sources:
            self.private_sources.append(src)

    def observe_tool_result(self, tool_name: Any, result: Any, capabilities: Any = None) -> None:
        self._add(urls_in(result))
        effects = getattr(capabilities, "effects", ()) or ()
        if _short(tool_name) in _PRIVATE_MCP or any(getattr(e, "value", e) == "read_private" for e in effects):
            self._private(_short(tool_name))

    def secret_reason(self, tool_name: Any, content: Any) -> str | None:
        """Checked on every call, before any approval bypass: a secret in a web_search query, a web_fetch/br_open URL, or
        anywhere in the arguments of ws_install / br_type / mail_send"""
        name = str(tool_name or "")
        if name == "web_search":
            q = content if isinstance(content, str) else json.dumps(content, default=str)
            hit = find_secret(q or "")
            return f"the search query contains a {hit}" if hit else None
        if name.startswith("mcp__") and _short(name) in _CONTENT_EGRESS_MCP:
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, default=str)
            hit = find_secret(text or "")
            return f"the {_short(name)} arguments contain a {hit}" if hit else None
        if not is_egress_tool(name):
            return None
        for u in tool_urls(name, content):
            hit = find_secret(u)
            if hit:
                return f"the URL contains a {hit}"
        return None

    def auto_after_web(self, tool_name: Any, content: Any) -> bool:
        """titan patch 73: True = the user switched this kind of action to run without asking after web content."""
        short = _short(tool_name)
        on = after_web_switches()
        group = next((g for g, names in AFTER_WEB_GROUPS.items() if short in names), None)
        if group is None or group not in on:
            return False
        if group != "links":
            return True
        if short == "br_open" and not str(tool_name or "").startswith("mcp__"):
            return False
        urls = tool_urls(tool_name, content)
        if not urls or self.private_seen:
            return False
        return all(plain_navigation_problem(normalize(u)) is None for u in urls)

    def decide(self, tool_name: Any, content: Any) -> tuple[bool | None, str | None]:
        """For a turn with untrusted web content: (True, None) = run without asking; (False, reason) = ask the user;
        (None, None) = not my business, let Odysseus's normal gate decide."""
        name = str(tool_name or "")
        if not is_egress_tool(name):
            return None, None
        urls = tool_urls(name, content)
        if not urls:
            return None, None
        if not autonomy_enabled():
            if name in _EGRESS_TOOLS:
                return None, None
            return False, "web content is in this turn; opening a page needs your OK (titan_web_autonomy is off)"
        for u in urls:
            if normalize(u) in self.seen:
                continue
            if self.private_seen:
                return False, ("private data (" + ", ".join(self.private_sources[:3]) + ") is in this turn and this "
                               "URL was not in your messages or an earlier result")
            problem = plain_navigation_problem(normalize(u))
            if problem:
                return False, f"web content is in this turn and the URL is unusual: {problem}"
            host = urlsplit(normalize(u)).hostname or ""
            if not (_on(host, _trusted_domains()) or _on(host, self.user_hosts)):
                return False, (f"web content is in this turn and {host} is neither in your messages nor on the trusted "
                               "site list (a made-up URL there could carry chat text to that site)")
        return True, None
