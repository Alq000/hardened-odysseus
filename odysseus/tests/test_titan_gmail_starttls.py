"""titan patch 39: a Gmail account connected via Google OAuth gets STARTTLS for smtp.gmail.com:587."""
from unittest import mock
import pytest
from tests.test_email_oauth import _make_db, _make_account, _callback_endpoint, _FakeRequest, _location


@pytest.mark.asyncio
async def test_google_callback_sets_starttls_for_587():
    from routes.email_helpers import make_oauth_state, _smtp_security_mode
    from core.database import EmailAccount
    db, Factory = _make_db()
    row = _make_account(db, account_id="acct-g", owner="alice", imap_host="", smtp_host="", smtp_port=None,
                       imap_user="alice@gmail.com", smtp_user="alice@gmail.com")
    assert row.smtp_security == "ssl"          # the column default the bug came from
    db.close()
    tok = mock.MagicMock(); tok.raise_for_status = mock.MagicMock()
    tok.json.return_value = {"access_token": "ya29.x", "refresh_token": "1//y", "expires_in": 3600}
    info = mock.MagicMock(); info.is_success = True; info.json.return_value = {"email": "alice@gmail.com", "name": "A"}
    with mock.patch("httpx.post", return_value=tok), mock.patch("httpx.get", return_value=info), \
         mock.patch("core.database.SessionLocal", Factory):
        resp = await _callback_endpoint()(code="4/c", state=make_oauth_state("acct-g", "alice"), error=None,
                                          request=_FakeRequest())
    assert "email_oauth_success=1" in _location(resp)
    v = Factory(); t = v.query(EmailAccount).filter(EmailAccount.id == "acct-g").first(); v.close()
    assert (t.smtp_host, t.smtp_port, t.smtp_security) == ("smtp.gmail.com", 587, "starttls")
    assert _smtp_security_mode({"smtp_security": t.smtp_security, "smtp_port": t.smtp_port}) == "starttls"


@pytest.mark.asyncio
async def test_existing_smtp_settings_are_left_alone():
    from routes.email_helpers import make_oauth_state
    from core.database import EmailAccount
    db, Factory = _make_db()
    _make_account(db, account_id="acct-h", owner="alice", smtp_host="smtp.gmail.com", smtp_port=465, smtp_security="ssl",
                  imap_user="alice@gmail.com", smtp_user="alice@gmail.com")
    db.close()
    tok = mock.MagicMock(); tok.raise_for_status = mock.MagicMock()
    tok.json.return_value = {"access_token": "ya29.x", "refresh_token": "1//y", "expires_in": 3600}
    info = mock.MagicMock(); info.is_success = True; info.json.return_value = {"email": "alice@gmail.com"}
    with mock.patch("httpx.post", return_value=tok), mock.patch("httpx.get", return_value=info), \
         mock.patch("core.database.SessionLocal", Factory):
        await _callback_endpoint()(code="4/c", state=make_oauth_state("acct-h", "alice"), error=None, request=_FakeRequest())
    v = Factory(); t = v.query(EmailAccount).filter(EmailAccount.id == "acct-h").first(); v.close()
    assert (t.smtp_port, t.smtp_security) == (465, "ssl")
