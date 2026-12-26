"""titan patch 52: app_api refuses vault/export/import/MCP mutations and ../ or encoded tricks around its blocklist."""
import asyncio
import json

import httpx
import pytest

from src.tools import system as S


class Rec:
    sent = []

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def request(self, method, url, **k):
        Rec.sent.append((method, httpx.URL(url).raw_path.decode()))
        return httpx.Response(200, json={"ok": True}, request=httpx.Request(method, url))


def call(monkeypatch, method, path):
    Rec.sent = []
    monkeypatch.setattr(httpx, "AsyncClient", Rec)
    r = asyncio.run(S.do_app_api(json.dumps({"action": "call", "method": method, "path": path, "body": {}}), owner="admin"))
    return r, list(Rec.sent)


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/export"), ("POST", "/api/import"), ("GET", "/api/vault/config"), ("POST", "/api/vault/unlock"),
    ("POST", "/api/mcp/servers"), ("DELETE", "/api/mcp/servers/x"), ("PATCH", "/api/mcp/servers/x"),
    ("POST", "/api/mcp/oauth/exchange/x"),
    ("POST", "/api/x/../tokens"), ("GET", "/api/x/../users"), ("DELETE", "/api/x/../admin/wipe/chats"),
    ("GET", "/api/x/../export"), ("POST", "/api/./shell/exec"), ("GET", "/API/Tokens"), ("GET", "//api/tokens"),
    ("GET", "/api/%2e%2e/api/tokens"), ("GET", "/api/x/%2e%2e/tokens"), ("GET", "/api\\tokens"),
])
def test_privileged_paths_never_reach_the_app(monkeypatch, method, path):
    r, sent = call(monkeypatch, method, path)
    assert sent == [] and r["exit_code"] == 1, (r, sent)


@pytest.mark.parametrize("method,path", [("GET", "/api/gallery/library"), ("GET", "/api/mcp/servers"),
                                         ("GET", "/api/cookbook/gpus")])
def test_ordinary_paths_still_work(monkeypatch, method, path):
    r, sent = call(monkeypatch, method, path)
    assert r["exit_code"] == 0 and sent == [(method, path)], (r, sent)
