"""12-27 leak audit: br_type(secret=...) types a stored password only into a password field. In a text field the
value would appear in the next page listing (label = el.value) or a screenshot, so the model would see it."""
import asyncio, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "files"))
import br_server  # noqa: E402

class Loc:
    def __init__(self, is_pw): self.is_pw = is_pw
    async def evaluate(self, js): return self.is_pw
    async def fill(self, v): pass

class Keyboard:
    def __init__(self): self.typed = []
    async def type(self, t, delay=0): self.typed.append(t)
    async def press(self, k): pass

class Page:
    url = "https://example.com/login"
    def __init__(self): self.keyboard = Keyboard()
    class mouse:
        @staticmethod
        async def click(x, y): pass

def make(is_pw, monkeypatch):
    b = br_server.Browser.__new__(br_server.Browser)
    b.lock = asyncio.Lock(); b.activity = {}
    page = Page()
    async def page_for(sid, create=True): return page
    async def element(p, n): return Loc(is_pw), 1, 1
    async def describe(p, n, **k): return "page"
    b.page_for, b.element, b.describe = page_for, element, describe
    monkeypatch.setattr(br_server, "vault_load", lambda: [{"id": "pw-example-com-1", "site": "example.com", "password": "S3cret-xyz"}])
    monkeypatch.setattr(br_server, "site_rule", lambda u: (None, "example.com"))
    _real = asyncio.sleep
    monkeypatch.setattr(br_server.asyncio, "sleep", lambda s: _real(0))
    return b, page

def test_secret_into_text_field_refused(monkeypatch):
    b, page = make(False, monkeypatch)
    try:
        asyncio.run(b.tool("br_type", {"element": 3, "secret": "pw-example-com-1"}, "s"))
        raise AssertionError("typed a stored password into a text field")
    except ValueError as e:
        assert "not a password field" in str(e)
    assert page.keyboard.typed == []

def test_secret_into_password_field_typed(monkeypatch):
    b, page = make(True, monkeypatch)
    asyncio.run(b.tool("br_type", {"element": 3, "secret": "pw-example-com-1"}, "s"))
    assert page.keyboard.typed == ["S3cret-xyz"]

def test_plain_text_into_text_field_still_works(monkeypatch):
    b, page = make(False, monkeypatch)
    asyncio.run(b.tool("br_type", {"element": 3, "text": "hello"}, "s"))
    assert page.keyboard.typed == ["hello"]
