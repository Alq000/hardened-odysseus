#!/usr/bin/env python3
"""fake_openai.py - an OpenAI-compatible model server that answers from a script (no real model needed).

usage: python3 -I fake_openai.py SCRIPT.json [HOST] [PORT]        (default 127.0.0.1 8000)

SCRIPT.json: {"model": "fake", "rules": [RULE, ...]}. For each /v1/chat/completions request the first rule
whose "when" matches is used (a rule with "times": N is used at most N times; no "when" = always matches):
  "when": {"last_user": "regex", "last_tool": "regex", "has_tool": "tool name", "round": N}
     last_user  regex searched in the newest user message's text
     last_tool  regex searched in the newest tool result (role "tool"), if the newest message is one
     has_tool   the request offers a tool with this name (or a name ending in "__" + this name)
     round      number of assistant messages already in the conversation
  "reply": {"content": "text", "reasoning": "text",
            "tool_calls": [{"name": "app_api", "arguments": {...}}],   # name may be a suffix, see has_tool
            "finish_reason": "stop|tool_calls|length"}
No rule matches -> {"content": "[fake: no rule matched]"}. Streaming (stream=true) sends SSE chunks: reasoning,
content in pieces, tool calls, then usage and [DONE], like vLLM.
Every request is appended to SCRIPT.json + ".log.jsonl" (messages, tools offered, rule used) for assertions.
GET /v1/models lists the model. GET /fake/log returns the log; POST /fake/reset clears it and the rule counters.
"""
import json
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def tool_names(tools):
    return [((t or {}).get("function") or {}).get("name", "") for t in tools or []]


def resolve(name, offered):
    """Script names may be short ('app_api', 'br_click'); use the offered tool's full name when it matches."""
    for o in offered:
        if o == name or o.endswith("__" + name):
            return o
    return name


class Script:
    def __init__(self, path):
        self.path = path
        self.load()

    def load(self):
        with open(self.path, encoding="utf-8") as f:
            d = json.load(f)
        self.model = d.get("model", "fake")
        self.rules = d.get("rules", [])
        self.used = [0] * len(self.rules)
        self.log = []

    def pick(self, body):
        msgs = body.get("messages") or []
        offered = tool_names(body.get("tools"))
        last_user = next((text_of(m.get("content")) for m in reversed(msgs) if m.get("role") == "user"), "")
        last_tool = text_of(msgs[-1].get("content")) if msgs and msgs[-1].get("role") == "tool" else None
        rnd = sum(1 for m in msgs if m.get("role") == "assistant")
        for i, r in enumerate(self.rules):
            if "times" in r and self.used[i] >= r["times"]:
                continue
            w = r.get("when") or {}
            if "last_user" in w and not re.search(w["last_user"], last_user, re.S):
                continue
            if "last_tool" in w and (last_tool is None or not re.search(w["last_tool"], last_tool, re.S)):
                continue
            if "has_tool" in w and resolve(w["has_tool"], offered) not in offered:
                continue
            if "round" in w and w["round"] != rnd:
                continue
            self.used[i] += 1
            return i, r.get("reply") or {}, offered
        return None, {"content": "[fake: no rule matched]"}, offered


def build(reply, offered):
    calls = [{"id": "call_" + uuid.uuid4().hex[:12], "type": "function",
              "function": {"name": resolve(c["name"], offered),
                           "arguments": c["arguments"] if isinstance(c.get("arguments"), str)
                           else json.dumps(c.get("arguments") or {})}}
             for c in reply.get("tool_calls") or []]
    finish = reply.get("finish_reason") or ("tool_calls" if calls else "stop")
    return reply.get("content") or "", reply.get("reasoning") or "", calls, finish


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    script = None

    def log_message(self, *a):
        pass

    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.rstrip("/") == "/v1/models":
            return self.send(200, {"object": "list", "data": [{"id": self.script.model, "object": "model",
                                                               "owned_by": "fake", "max_model_len": 32768}]})
        if self.path == "/fake/log":
            with LOCK:
                return self.send(200, {"log": self.script.log})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if self.path == "/fake/reset":
            with LOCK:
                self.script.load()
            return self.send(200, {"ok": True})
        if self.path.rstrip("/") != "/v1/chat/completions":
            return self.send(404, {"error": "not found"})
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return self.send(400, {"error": "bad json"})
        with LOCK:
            idx, reply, offered = self.script.pick(body)
            entry = {"at": time.time(), "rule": idx, "messages": body.get("messages"), "tools": offered,
                     "stream": bool(body.get("stream"))}
            self.script.log.append(entry)
            with open(self.script.path + ".log.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        content, reasoning, calls, finish = build(reply, offered)
        rid, created, model = "chatcmpl-" + uuid.uuid4().hex[:16], int(time.time()), self.script.model
        usage = {"prompt_tokens": 100, "completion_tokens": max(1, len(content) // 4), "total_tokens": 0}
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
        if not body.get("stream"):
            msg = {"role": "assistant", "content": content or None}
            if reasoning:
                msg["reasoning_content"] = reasoning
            if calls:
                msg["tool_calls"] = calls
            return self.send(200, {"id": rid, "object": "chat.completion", "created": created, "model": model,
                                   "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                                   "usage": usage})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def chunk(delta, fin=None, extra=None):
            c = {"id": rid, "object": "chat.completion.chunk", "created": created, "model": model,
                 "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}
            if extra:
                c.update(extra)
            self.wfile.write(b"data: " + json.dumps(c).encode() + b"\n\n")
            self.wfile.flush()

        chunk({"role": "assistant", "content": ""})
        if reasoning:
            chunk({"reasoning_content": reasoning})
        for i in range(0, len(content), 16):
            chunk({"content": content[i:i + 16]})
        for k, c in enumerate(calls):
            chunk({"tool_calls": [{"index": k, "id": c["id"], "type": "function",
                                   "function": {"name": c["function"]["name"], "arguments": ""}}]})
            chunk({"tool_calls": [{"index": k, "function": {"arguments": c["function"]["arguments"]}}]})
        chunk({}, finish)
        if (body.get("stream_options") or {}).get("include_usage"):
            self.wfile.write(b"data: " + json.dumps({"id": rid, "object": "chat.completion.chunk",
                                                     "created": created, "model": model, "choices": [],
                                                     "usage": usage}).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True


def serve(path, host="127.0.0.1", port=8000):
    H.script = Script(path)
    srv = ThreadingHTTPServer((host, port), H)
    srv.daemon_threads = True
    return srv


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    s = serve(a[0], a[1] if len(a) > 1 else "127.0.0.1", int(a[2]) if len(a) > 2 else 8000)
    print(f"fake_openai: {a[0]} on http://{s.server_address[0]}:{s.server_address[1]}/v1", flush=True)
    s.serve_forever()
