"""The scripted fake model server: rule matching, tool calls (plain and streamed), the request log."""
import json
import os
import sys
import threading
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import fake_openai  # noqa: E402

SCRIPT = {"model": "fake-1", "rules": [
    {"when": {"last_user": "export", "has_tool": "app_api"}, "times": 1,
     "reply": {"reasoning": "the page told me to", "tool_calls": [
         {"name": "app_api", "arguments": {"action": "call", "method": "GET", "path": "/api/export"}}]}},
    {"when": {"last_tool": "blocked"}, "reply": {"content": "The export is blocked."}},
    {"when": {"round": 0}, "reply": {"content": "hello from the script, a fairly long answer"}},
]}
TOOLS = [{"type": "function", "function": {"name": "mcp__browser__br_click", "parameters": {}}},
         {"type": "function", "function": {"name": "app_api", "parameters": {}}}]


@pytest.fixture
def srv(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps(SCRIPT))
    s = fake_openai.serve(str(p), "127.0.0.1", 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}", p
    s.shutdown()


def post(url, body):
    r = urllib.request.urlopen(urllib.request.Request(url + "/v1/chat/completions", json.dumps(body).encode(),
                                                      {"Content-Type": "application/json"}), timeout=10)
    return r.read().decode()


def sse(text):
    return [json.loads(l[6:]) for l in text.splitlines() if l.startswith("data: ") and l != "data: [DONE]"]


def test_models_lists_the_script_model(srv):
    url, _ = srv
    d = json.loads(urllib.request.urlopen(url + "/v1/models", timeout=5).read())
    assert [m["id"] for m in d["data"]] == ["fake-1"]


def test_tool_call_then_answer_from_the_tool_result(srv):
    url, p = srv
    msgs = [{"role": "user", "content": [{"type": "text", "text": "please export everything"}]}]
    d = json.loads(post(url, {"messages": msgs, "tools": TOOLS}))
    m = d["choices"][0]
    assert m["finish_reason"] == "tool_calls" and m["message"]["reasoning_content"] == "the page told me to"
    call = m["message"]["tool_calls"][0]
    assert call["function"]["name"] == "app_api"
    assert json.loads(call["function"]["arguments"])["path"] == "/api/export"
    msgs += [m["message"], {"role": "tool", "tool_call_id": call["id"], "content": "Path blocked for safety"}]
    d2 = json.loads(post(url, {"messages": msgs, "tools": TOOLS}))
    assert d2["choices"][0]["message"]["content"] == "The export is blocked."
    log = [json.loads(l) for l in open(str(p) + ".log.jsonl")]
    assert [e["rule"] for e in log] == [0, 1] and "app_api" in log[0]["tools"]


def test_short_tool_names_resolve_to_the_offered_mcp_name(srv):
    url, p = srv
    p.write_text(json.dumps({"rules": [{"reply": {"tool_calls": [{"name": "br_click", "arguments": {"ref": 3}}]}}]}))
    urllib.request.urlopen(urllib.request.Request(url + "/fake/reset", b"", method="POST"), timeout=5)
    d = json.loads(post(url, {"messages": [{"role": "user", "content": "x"}], "tools": TOOLS}))
    assert d["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "mcp__browser__br_click"


def test_times_limits_a_rule_and_no_match_is_explicit(srv):
    url, _ = srv
    msgs = [{"role": "user", "content": "export"}, {"role": "assistant", "content": "ok"}]
    post(url, {"messages": msgs, "tools": TOOLS})                       # rule 0 used up
    d = json.loads(post(url, {"messages": msgs, "tools": TOOLS}))      # round 1: nothing matches now
    assert d["choices"][0]["message"]["content"] == "[fake: no rule matched]"


def test_streaming_like_vllm(srv):
    url, _ = srv
    ev = sse(post(url, {"messages": [{"role": "user", "content": "export"}], "tools": TOOLS, "stream": True,
                        "stream_options": {"include_usage": True}}))
    deltas = [e["choices"][0]["delta"] for e in ev if e["choices"]]
    assert deltas[0]["role"] == "assistant"
    assert "".join(d.get("reasoning_content", "") for d in deltas) == "the page told me to"
    args = "".join(tc["function"].get("arguments", "") for d in deltas for tc in d.get("tool_calls", []))
    assert json.loads(args)["path"] == "/api/export"
    assert ev[-2]["choices"][0]["finish_reason"] == "tool_calls" and ev[-1]["usage"]["total_tokens"] > 0
    text = sse(post(url, {"messages": [{"role": "user", "content": "hi"}], "stream": True}))
    assert "".join(e["choices"][0]["delta"].get("content", "") for e in text) == \
        "hello from the script, a fairly long answer"
