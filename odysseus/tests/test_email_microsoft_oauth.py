"""Microsoft (Outlook / Microsoft 365) OAuth2 for email accounts (titan patch).

Pins the real routes/helpers, like test_email_oauth.py does for Google:
- authorize: PKCE S256 challenge + an encrypted HttpOnly cookie bound to the
  signed state's nonce; tenant + scopes; refuses without MS_OAUTH_CLIENT_ID.
- callback: no cookie / wrong nonce / tampered state -> no token write;
  the code_verifier is sent; tokens stored encrypted; identity must match the
  configured mailbox; Outlook hosts auto-filled (SMTP 587 STARTTLS).
- refresh: rotated refresh token is stored; failure returns None.
- IMAP/SMTP use XOAUTH2 with the Microsoft token.
Outbound HTTP is mocked; the DB is in-memory SQLite.
"""
import base64
import hashlib
import json
import time
import unittest.mock as mock
import urllib.parse
from types import SimpleNamespace

import pytest


def _make_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from core.database import Base
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Factory = sessionmaker(bind=engine)
    return Factory(), Factory


def _make_account(session, account_id="acct-ms", owner="alice", **kw):
    from core.database import EmailAccount
    row = EmailAccount(id=account_id, owner=owner, name=kw.pop("name", "MIT"),
                       imap_host=kw.pop("imap_host", ""), smtp_host=kw.pop("smtp_host", ""),
                       imap_user=kw.pop("imap_user", ""), smtp_user=kw.pop("smtp_user", ""),
                       from_address=kw.pop("from_address", ""))
    for k, v in kw.items():
        setattr(row, k, v)
    session.add(row)
    session.commit()
    return row


def _endpoint(path):
    from routes.email_routes import setup_email_routes
    for route in setup_email_routes().routes:
        if route.path == path and "GET" in getattr(route, "methods", set()):
            return route.endpoint
    raise AssertionError(f"{path} not found")


class _Req:
    def __init__(self, cookies=None, scheme="http", host="127.0.0.1:7011"):
        self.headers = {"host": host}
        self.url = SimpleNamespace(scheme=scheme)
        self.cookies = cookies or {}


def _id_token(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.sig"


def _cookie_from(resp):
    raw = resp.headers["set-cookie"]
    name, _, rest = raw.partition("=")
    return name, rest.split(";", 1)[0], raw


async def _authorize(monkeypatch, account_id="acct-ms"):
    monkeypatch.setenv("MS_OAUTH_CLIENT_ID", "00000000-0000-0000-0000-000000000001")
    monkeypatch.delenv("MS_OAUTH_REDIRECT_URI", raising=False)
    monkeypatch.delenv("MS_OAUTH_TENANT", raising=False)
    return await _endpoint("/api/email/oauth/microsoft/authorize")(account_id=account_id, request=_Req(), owner="")


# ── authorize ──

@pytest.mark.asyncio
async def test_authorize_sends_pkce_challenge_scopes_and_sets_bound_cookie(monkeypatch):
    from routes.email_helpers import verify_oauth_state
    from src.secret_storage import decrypt
    resp = await _authorize(monkeypatch)
    loc = urllib.parse.urlparse(resp.headers["location"])
    q = urllib.parse.parse_qs(loc.query)
    assert loc.netloc == "login.microsoftonline.com" and loc.path == "/common/oauth2/v2.0/authorize"
    assert q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == ["http://127.0.0.1:7011/api/email/oauth/microsoft/callback"]
    assert "https://outlook.office.com/IMAP.AccessAsUser.All" in q["scope"][0]
    assert "https://outlook.office.com/SMTP.Send" in q["scope"][0] and "offline_access" in q["scope"][0]
    name, value, raw = _cookie_from(resp)
    assert name == "odysseus_ms_oauth"
    assert "HttpOnly" in raw and "Path=/api/email/oauth/microsoft/callback" in raw and "samesite=lax" in raw.lower()
    pk = json.loads(decrypt(urllib.parse.unquote(value).strip('"')))
    assert pk["n"] == verify_oauth_state(q["state"][0])["n"]
    want = base64.urlsafe_b64encode(hashlib.sha256(pk["v"].encode()).digest()).decode().rstrip("=")
    assert q["code_challenge"] == [want]
    assert pk["v"] not in resp.headers["location"], "the verifier must never travel in the URL"


@pytest.mark.asyncio
async def test_authorize_without_client_id_refuses(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.delenv("MS_OAUTH_CLIENT_ID", raising=False)
    with pytest.raises(HTTPException) as e:
        await _endpoint("/api/email/oauth/microsoft/authorize")(account_id="a", request=_Req(), owner="")
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_tenant_env_is_used_and_garbage_falls_back(monkeypatch):
    from routes.email_helpers import ms_oauth_url
    monkeypatch.setenv("MS_OAUTH_TENANT", "mit.edu")
    assert ms_oauth_url("token") == "https://login.microsoftonline.com/mit.edu/oauth2/v2.0/token"
    monkeypatch.setenv("MS_OAUTH_TENANT", "evil.com/../x?y")
    assert ms_oauth_url("token") == "https://login.microsoftonline.com/common/oauth2/v2.0/token"


# ── callback ──

async def _flow(monkeypatch, Factory, claims, account_id="acct-ms", cookie_override=None, token_json=None):
    resp = await _authorize(monkeypatch, account_id)
    state = urllib.parse.parse_qs(urllib.parse.urlparse(resp.headers["location"]).query)["state"][0]
    name, value, _ = _cookie_from(resp)
    cookies = {name: urllib.parse.unquote(value).strip('"')} if cookie_override is None else cookie_override
    tok = mock.MagicMock()
    tok.raise_for_status = mock.MagicMock()
    tok.json.return_value = token_json or {"access_token": "eyJ.access", "refresh_token": "M.refresh",
                                           "expires_in": 3600, "id_token": _id_token(claims)}
    with mock.patch("httpx.post", return_value=tok) as post, mock.patch("core.database.SessionLocal", Factory):
        out = await _endpoint("/api/email/oauth/microsoft/callback")(code="c0de", state=state, error=None,
                                                                    request=_Req(cookies=cookies))
    return out, post


@pytest.mark.asyncio
async def test_callback_writes_encrypted_tokens_and_fills_outlook_hosts(monkeypatch):
    from core.database import EmailAccount
    from src.secret_storage import decrypt
    db, Factory = _make_db()
    _make_account(db)
    _make_account(db, account_id="other")
    db.close()
    resp, post = await _flow(monkeypatch, Factory, {"preferred_username": "Kerb@MIT.EDU"})
    loc = resp.headers["location"]
    assert "email_oauth_success=1" in loc and "email_oauth_provider=microsoft" in loc
    sent = post.call_args.kwargs["data"]
    assert sent["grant_type"] == "authorization_code" and sent["code"] == "c0de" and sent["code_verifier"]
    assert "client_secret" not in sent
    v = Factory()
    row, other = v.get(EmailAccount, "acct-ms"), v.get(EmailAccount, "other")
    assert row.oauth_provider == "microsoft"
    assert row.oauth_access_token != "eyJ.access" and decrypt(row.oauth_access_token) == "eyJ.access"
    assert decrypt(row.oauth_refresh_token) == "M.refresh"
    assert (row.imap_host, row.imap_port, row.imap_starttls) == ("outlook.office365.com", 993, False)
    assert (row.smtp_host, row.smtp_port, row.smtp_security) == ("smtp.office365.com", 587, "starttls")
    assert row.imap_user == row.smtp_user == row.from_address == "Kerb@MIT.EDU"
    assert other.oauth_access_token is None
    assert "delete" in resp.headers.get("set-cookie", "").lower() or 'odysseus_ms_oauth=""' in resp.headers.get("set-cookie", "")


@pytest.mark.asyncio
async def test_callback_without_pkce_cookie_writes_nothing(monkeypatch):
    from core.database import EmailAccount
    db, Factory = _make_db()
    _make_account(db)
    db.close()
    resp, post = await _flow(monkeypatch, Factory, {"email": "a@b.c"}, cookie_override={})
    assert "email_oauth_error=invalid_state" in resp.headers["location"]
    post.assert_not_called()
    assert Factory().get(EmailAccount, "acct-ms").oauth_provider is None


@pytest.mark.asyncio
async def test_callback_with_cookie_from_another_flow_writes_nothing(monkeypatch):
    from src.secret_storage import encrypt
    db, Factory = _make_db()
    _make_account(db)
    db.close()
    foreign = {"odysseus_ms_oauth": encrypt(json.dumps({"n": "someone-elses-nonce", "v": "x" * 64}))}
    resp, post = await _flow(monkeypatch, Factory, {"email": "a@b.c"}, cookie_override=foreign)
    assert "email_oauth_error=invalid_state" in resp.headers["location"]
    post.assert_not_called()


@pytest.mark.asyncio
async def test_callback_rejects_a_different_mailbox(monkeypatch):
    from core.database import EmailAccount
    db, Factory = _make_db()
    _make_account(db, imap_user="kerb@mit.edu", smtp_user="kerb@mit.edu")
    db.close()
    resp, _ = await _flow(monkeypatch, Factory, {"preferred_username": "someone@outlook.com"})
    assert "identity_verification_failed" in resp.headers["location"]
    assert Factory().get(EmailAccount, "acct-ms").oauth_access_token is None


@pytest.mark.asyncio
async def test_callback_requires_an_identity_and_a_refresh_token(monkeypatch):
    db, Factory = _make_db()
    _make_account(db)
    db.close()
    resp, _ = await _flow(monkeypatch, Factory, {"name": "no address"})
    assert "identity_verification_failed" in resp.headers["location"]
    resp, _ = await _flow(monkeypatch, Factory, {}, token_json={"access_token": "a", "expires_in": 3600})
    assert "token_exchange_failed" in resp.headers["location"]


@pytest.mark.asyncio
async def test_callback_tampered_state_rejected(monkeypatch):
    resp = await _endpoint("/api/email/oauth/microsoft/callback")(code="c", state="garbage", error=None, request=_Req())
    assert "email_oauth_error=invalid_state" in resp.headers["location"]


# ── refresh + XOAUTH2 use ──

def test_refresh_stores_rotated_refresh_token(monkeypatch):
    from core.database import EmailAccount
    from routes.email_helpers import _refresh_microsoft_token
    from src.secret_storage import encrypt, decrypt
    monkeypatch.setenv("MS_OAUTH_CLIENT_ID", "cid")
    db, Factory = _make_db()
    _make_account(db, oauth_provider="microsoft", oauth_refresh_token=encrypt("old-rt"))
    db.close()
    r = mock.MagicMock()
    r.raise_for_status = mock.MagicMock()
    r.json.return_value = {"access_token": "new-at", "refresh_token": "new-rt", "expires_in": 3600}
    with mock.patch("httpx.post", return_value=r) as post, mock.patch("core.database.SessionLocal", Factory):
        assert _refresh_microsoft_token("acct-ms") == "new-at"
    assert post.call_args.kwargs["data"]["refresh_token"] == "old-rt"
    row = Factory().get(EmailAccount, "acct-ms")
    assert decrypt(row.oauth_refresh_token) == "new-rt" and decrypt(row.oauth_access_token) == "new-at"


def test_refresh_failure_returns_none(monkeypatch):
    from routes.email_helpers import _refresh_microsoft_token
    from src.secret_storage import encrypt
    monkeypatch.setenv("MS_OAUTH_CLIENT_ID", "cid")
    db, Factory = _make_db()
    _make_account(db, oauth_provider="microsoft", oauth_refresh_token=encrypt("rt"))
    db.close()
    with mock.patch("httpx.post", side_effect=RuntimeError("400 invalid_grant")), \
         mock.patch("core.database.SessionLocal", Factory):
        assert _refresh_microsoft_token("acct-ms") is None


def test_imap_and_smtp_use_xoauth2_with_microsoft_token():
    from routes.email_helpers import _imap_connect, _send_smtp_message
    from src.secret_storage import encrypt
    cfg = {"imap_host": "outlook.office365.com", "imap_port": 993, "imap_starttls": False,
           "imap_user": "kerb@mit.edu", "imap_password": "", "oauth_provider": "microsoft",
           "account_id": "acct-ms", "oauth_access_token": encrypt("ms-at"),
           "oauth_token_expiry": str(int(time.time()) + 3600)}
    conn = mock.MagicMock()
    with mock.patch("routes.email_helpers._open_imap_connection", return_value=conn), \
         mock.patch("routes.email_helpers._get_email_config", return_value=cfg):
        _imap_connect("acct-ms", owner="alice")
    mech, cb = conn.authenticate.call_args[0]
    assert mech == "XOAUTH2" and cb(b"") == b"user=kerb@mit.edu\x01auth=Bearer ms-at\x01\x01"
    conn.login.assert_not_called()

    smtp = mock.MagicMock()
    smtp.__enter__ = mock.MagicMock(return_value=smtp)
    smtp.__exit__ = mock.MagicMock(return_value=False)
    scfg = dict(cfg, smtp_host="smtp.office365.com", smtp_port=587, smtp_security="starttls", smtp_user="kerb@mit.edu")
    with mock.patch("routes.email_helpers._PolicySMTP", return_value=smtp):
        _send_smtp_message(scfg, "kerb@mit.edu", ["x@y.z"], "Subject: t\r\n\r\nhi")
    smtp.starttls.assert_called_once()
    assert smtp.auth.call_args[0][0] == "XOAUTH2"
    assert smtp.auth.call_args[0][1]() == "user=kerb@mit.edu\x01auth=Bearer ms-at\x01\x01"
    smtp.login.assert_not_called()


def test_expired_token_without_client_id_gives_reconnect_error(monkeypatch):
    from routes.email_helpers import _get_valid_oauth_token
    monkeypatch.delenv("MS_OAUTH_CLIENT_ID", raising=False)
    with pytest.raises(RuntimeError, match="Microsoft OAuth token unavailable"):
        _get_valid_oauth_token({"oauth_provider": "microsoft", "account_id": "x", "oauth_token_expiry": "1"})
