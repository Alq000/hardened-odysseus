"""Patch 41 end-to-end (no GPU): the real llm_core.stream_llm against a local fake OpenAI server that records the body."""
import asyncio, json, os, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, sys.argv[1])
bodies = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps({"data": [{"id": "qwen4-35b-a3b", "max_model_len": 32768}]}).encode())
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); bodies.append(json.loads(self.rfile.read(n)))
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        ch = {"choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": None}]}
        self.wfile.write(f"data: {json.dumps(ch)}\n\ndata: [DONE]\n\n".encode())
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
from src import llm_core, titan_thinking as T
async def one(decision):
    tok = T.CURRENT.set(decision)
    try:
        out = [c async for c in llm_core.stream_llm(url, "qwen4-35b-a3b", [{"role": "user", "content": "hi"}], max_tokens=64)]
    finally:
        T.CURRENT.reset(tok)
    return bodies[-1].get("thinking_token_budget", "<absent>"), any('"ok"' in c for c in out)
async def main():
    for d in (None, ("none", 0), ("short", 512), ("full", None)):
        print(f"decision={d!s:16} -> body thinking_token_budget={(await one(d))[0]!s:9} (reply streamed: {(await one(d))[1]})")
asyncio.run(main())
