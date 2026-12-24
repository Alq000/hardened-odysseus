"""Patch 42 end-to-end (no GPU): real llm_core.stream_llm -> fake OpenAI server; what message list is sent."""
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
        self.wfile.write(b'data: {"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":null}]}\n\ndata: [DONE]\n\n')
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
from src import llm_core
MSGS = [{"role": "system", "content": "SYSTEM PROMPT"}, {"role": "user", "content": "find X"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "web_search", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "results"},
        {"role": "system", "content": "The last tool calls produced no new information. Answer now."}]
async def main():
    for flag in ("", "1"):
        os.environ["TITAN_TRAILING_NOTES"] = flag
        [c async for c in llm_core.stream_llm(url, "qwen4-35b-a3b", MSGS, max_tokens=32)]
        sent = bodies[-1]["messages"]
        print(f"TITAN_TRAILING_NOTES={flag or 'unset'}:")
        for m in sent:
            print(f"   {m['role']:9} {str(m.get('content'))[:90]!r}")
asyncio.run(main())
