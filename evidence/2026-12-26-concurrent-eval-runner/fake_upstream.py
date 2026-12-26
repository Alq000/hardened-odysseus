import json,time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class U(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(self,*a): pass
    def do_GET(self):
        b=b"vllm:prompt_tokens_total 1\n" if self.path=="/metrics" else json.dumps({"path":self.path}).encode()
        self.send_response(200); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        n=int(self.headers.get("Content-Length") or 0); req=json.loads(self.rfile.read(n))
        time.sleep(0.5)
        b=(f'data: {{"choices":[{{"delta":{{"content":"hi"}}}}]}}\n\ndata: {{"usage":{{"prompt_tokens":{req["n"]},"completion_tokens":3}},"path":"{self.path}"}}\n\ndata: [DONE]\n\n').encode()
        self.send_response(200); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
ThreadingHTTPServer(("127.0.0.1",18301),U).serve_forever()
