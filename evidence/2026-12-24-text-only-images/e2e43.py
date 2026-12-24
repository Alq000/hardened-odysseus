"""Patch 43 end-to-end (no GPU): real llm_core.stream_llm -> fake text-only vLLM (400 on images, like glm53)."""
import asyncio, json, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, sys.argv[1])
calls = []
VLLM_400 = b'{"error":{"message":"At most 0 image(s) may be provided in one prompt. (parameter=image)","type":"BadRequestError","param":"image","code":400}}'
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps({"data": [{"id": "GLM-test", "max_model_len": 32768}]}).encode())
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n))
        imgs = sum(1 for m in body["messages"] if isinstance(m.get("content"), list) for b in m["content"] if b.get("type") == "image_url")
        calls.append(imgs)
        if imgs:
            self.send_response(400); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(VLLM_400); return
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        self.wfile.write(b'data: {"choices":[{"index":0,"delta":{"content":"The image is red."},"finish_reason":null}]}\n\ndata: [DONE]\n\n')
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
from src import llm_core
IMG = {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}}
MSGS = [{"role": "system", "content": "SYSTEM"}, {"role": "user", "content": "make red.png and check it"},
        {"role": "user", "content": [{"type": "text", "text": "Visual evidence from ws_view_image:"}, IMG]}]
async def main():
    for turn in (1, 2):
        before = len(calls)
        out = [c async for c in llm_core.stream_llm(url, "GLM-test", MSGS, max_tokens=32)]
        text = "".join(out)
        print(f"turn {turn}: requests sent (images in each) = {calls[before:]}; error event: {'event: error' in text}; "
              f"answer has text: {'The image is red.' in text}")
    print("caller's message still has its image:", MSGS[2]["content"][1] is IMG)
asyncio.run(main())
