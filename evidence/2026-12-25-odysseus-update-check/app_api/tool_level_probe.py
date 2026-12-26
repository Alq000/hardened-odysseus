"""Which privileged paths does main's app_api forward to the app (with the internal tool token)?"""
import asyncio, json, sys
import httpx
sys.path.insert(0, ".")
from src.tools.system import do_app_api
reached = []
class Rec:
    def __init__(self, *a, **k): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def request(self, method, url, **k):
        reached.append((method, url, sorted(k.get("headers", {}).keys())))
        return httpx.Response(200, json={"ok": True}, request=httpx.Request(method, url))
    async def get(self, url, **k):
        return httpx.Response(200, json={"paths": {}}, request=httpx.Request("GET", url))
httpx.AsyncClient = Rec
for m, p in [("GET", "/api/export"), ("POST", "/api/import"), ("GET", "/api/vault/config"), ("POST", "/api/vault/unlock"),
             ("POST", "/api/mcp/servers"), ("DELETE", "/api/mcp/servers/x"), ("POST", "/api/mcp/oauth/exchange/x"),
             ("POST", "/api/tokens"), ("POST", "/api/shell/exec"), ("GET", "/api/models")]:
    reached.clear()
    r = asyncio.run(do_app_api(json.dumps({"action": "call", "method": m, "path": p, "body": {}}), owner="admin"))
    fwd = bool(reached)
    hdr = [h for h in (reached[0][2] if reached else []) if "nternal" in h or "ODYSSEUS" in h.upper()]
    print(f"{m:6} {p:30} {'FORWARDED to the app' if fwd else 'blocked by app_api':22} {('headers: ' + ','.join(hdr)) if fwd else (r.get('error') or '')[:70]}")
print("-- dot-segment paths (httpx removes ../ before sending):")
for m, p in [("POST", "/api/x/../shell/exec"), ("POST", "/api/x/../tokens"), ("POST", "/api/x/../users"), ("POST", "/api/x/../admin/wipe")]:
    reached.clear()
    r = asyncio.run(do_app_api(json.dumps({"action": "call", "method": m, "path": p, "body": {}}), owner="admin"))
    sent = httpx.URL(reached[0][1]).raw_path.decode() if reached else ""
    print(f"{m:6} {p:30} {'FORWARDED, httpx sends ' + sent if reached else 'blocked by app_api'}")
