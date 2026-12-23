#!/usr/bin/env python3
"""Scripted OpenAI-compatible stub (TEST ONLY, runs in the cc sandbox, not on titan).
Lets the dev Odysseus run a real agent turn that calls the agent browser's br_* MCP tools without a GPU model.
Script per user turn: br_open <url> -> br_scroll -> final answer. The URL is the first http(s) URL in the user
message (default https://example.com). Logs every request to stdout."""
import json, re, sys, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "stub-browser-agent"

def find_tool(tools, suffix):
    for t in tools or []:
        n = (t.get("function") or {}).get("name", "")
        if n == suffix or n.endswith("__" + suffix):
            return n
    return None

def plan(body):
    msgs = body.get("messages", [])
    last_user = max((i for i, m in enumerate(msgs) if m.get("role") == "user"), default=-1)
    done = sum(1 for m in msgs[last_user + 1:] if m.get("role") == "tool")
    text = msgs[last_user].get("content") if last_user >= 0 else ""
    if isinstance(text, list):
        text = " ".join(p.get("text", "") for p in text if isinstance(p, dict))
    m = re.search(r"https?://\S+", text or "")
    url = m.group(0).rstrip(".,)") if m else "https://example.com"
    tools = body.get("tools")
    if not tools:                      # Odysseus's own side calls (chat title etc.), not the agent turn
        return {"text": "Agent browser test"}
    steps = [("br_open", {"url": url}), ("br_scroll", {"direction": "down", "pixels": 500})]
    if done < len(steps):
        name = find_tool(tools, steps[done][0])
        if name:
            return {"tool": name, "args": steps[done][1]}
        return {"text": "No br_* tools were offered to me. Tools seen: " +
                        ", ".join((t.get("function") or {}).get("name", "?") for t in tools or [])}
    return {"text": f"Done: I opened {url} in the agent browser and scrolled down. (stub model)"}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        print("GET", self.path, flush=True)
        if self.path.rstrip("/").endswith("/models"):
            return self._json(200, {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "stub"}]})
        self._json(404, {"error": "not found"})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        p = plan(body)
        print("POST", self.path, "stream=%s tools=%d ->" % (body.get("stream"), len(body.get("tools") or [])),
              json.dumps(p), flush=True)
        cid, now = "chatcmpl-" + uuid.uuid4().hex[:12], int(time.time())
        if "tool" in p:
            tc = {"index": 0, "id": "call_" + uuid.uuid4().hex[:10], "type": "function",
                  "function": {"name": p["tool"], "arguments": json.dumps(p["args"])}}
            delta, msg, fin = {"role": "assistant", "content": None, "tool_calls": [tc]}, \
                {"role": "assistant", "content": None, "tool_calls": [{k: v for k, v in tc.items() if k != "index"}]}, "tool_calls"
        else:
            delta, msg, fin = {"role": "assistant", "content": p["text"]}, {"role": "assistant", "content": p["text"]}, "stop"
        if not body.get("stream"):
            return self._json(200, {"id": cid, "object": "chat.completion", "created": now, "model": MODEL,
                                    "choices": [{"index": 0, "message": msg, "finish_reason": fin}],
                                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        for ch in ({"index": 0, "delta": delta, "finish_reason": None}, {"index": 0, "delta": {}, "finish_reason": fin}):
            self.wfile.write(b"data: " + json.dumps({"id": cid, "object": "chat.completion.chunk", "created": now,
                                                     "model": MODEL, "choices": [ch]}).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()

ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 8000), H).serve_forever()
