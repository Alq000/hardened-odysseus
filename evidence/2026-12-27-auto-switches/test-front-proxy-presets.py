"""Test stand-in for the launcher's nginx: /__overlay/model/(state|switch) -> model_switch.py unix socket,
everything else -> dev Odysseus. Forwards Origin/X-Titan-Dial unchanged (like nginx proxy_pass)."""
import http.client, socket, sys, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
SOCK, PORT = sys.argv[1], int(sys.argv[2])
class UC(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.connect(SOCK)
class H(BaseHTTPRequestHandler):
    def _go(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or None
        m = re.fullmatch(r"/__overlay/model/(state|switch)", self.path)
        c = UC("x") if m else http.client.HTTPConnection("dev", 7101, timeout=30)
        path = "/" + m.group(1) if m else self.path
        hdr = {k: v for k, v in self.headers.items() if k.lower() not in ("connection", "accept-encoding")}
        if not m:
            hdr["Host"] = "dev:7101"
            if "Origin" in hdr: hdr["Origin"] = "http://dev:7101"   # dev allows only its own origins
        c.request(self.command, path, body, hdr); r = c.getresponse(); data = r.read()
        if self.path.startswith("/__overlay/gate/policy") and r.status == 200:   # simulate the new gate.py's presets field
            import json as _j; d = _j.loads(data); d.setdefault("presets", {"trusted": ["br_click","br_type","br_press","ws_install","ws_make_images","ws_make_video","ws_video"]}); data = _j.dumps(d).encode()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("transfer-encoding", "connection", "content-length"): self.send_header(k, v)
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    do_GET = do_POST = do_HEAD = _go
    def log_message(self, *a): pass
ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
