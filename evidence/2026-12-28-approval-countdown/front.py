"""Test front proxy: everything -> dev Odysseus, Origin rewritten to dev's own origin (dev allows only its own)."""
import http.client, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PORT = int(sys.argv[1])
class H(BaseHTTPRequestHandler):
    def _go(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or None
        hdr = {k: v for k, v in self.headers.items() if k.lower() not in ("connection", "accept-encoding")}
        hdr["Host"] = "dev:7101"
        if "Origin" in hdr: hdr["Origin"] = "http://dev:7101"
        c = http.client.HTTPConnection("dev", 7101, timeout=30); c.request(self.command, self.path, body, hdr)
        r = c.getresponse(); data = r.read(); self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("transfer-encoding", "connection", "content-length"): self.send_header(k, v)
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    do_GET = do_POST = do_HEAD = _go
    def log_message(self, *a): pass
ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
