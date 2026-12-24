"""Patch 44 end-to-end (no GPU): the real tool lists of round 1 and round 2 of a qwen4 baseline task, sent through
the real llm_core.stream_llm to a fake OpenAI server; are the tool blocks byte-identical?"""
import asyncio, json, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, sys.argv[1])
raw = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps({"data": [{"id": "qwen4-35b-a3b", "max_model_len": 32768}]}).encode())
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); raw.append(self.rfile.read(n))
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        self.wfile.write(b'data: {"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":null}]}\n\ndata: [DONE]\n\n')
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
from src import llm_core
D = sys.argv[2]
rounds = [json.load(open(f"{D}/{f}"))["request"]["tools"] for f in ("000140.json", "000150.json")]
async def main():
    blocks = []
    for tools in rounds:
        [c async for c in llm_core.stream_llm(url, "qwen4-35b-a3b", [{"role": "user", "content": "hi"}], tools=tools, max_tokens=8)]
        sent = json.loads(raw[-1])["tools"]
        blocks.append(json.dumps(sent, ensure_ascii=False))   # how the chat template's tojson sees it
        print(f"  first 4 tools sent: {[t['function']['name'].split('__')[-1] for t in sent[:4]]}")
    same = blocks[0] == blocks[1]
    pre = next((i for i, (a, b) in enumerate(zip(*blocks)) if a != b), min(map(len, blocks)))
    print(f"tool blocks byte-identical: {same}; common prefix {pre} of {len(blocks[0])} chars")
asyncio.run(main())
