"""A workspace tool call without a required argument says which one is missing (12-27: ws_write_file without "path"
answered only "error: 'path'"; the model retried the same call and the loop breaker ended the turn).
Run: python3 -m pytest -q tests/test_ws_missing_args.py"""
import importlib.util, os, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("WS_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("WS_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("WS_SHOW", str(tmp_path / "show"))
    monkeypatch.setenv("WS_PODMAN", os.path.join(HERE, "fake_podman.py"))
    monkeypatch.setattr(sys, "argv", ["ws_mcp.py", str(tmp_path / "ws.sock")])
    spec = importlib.util.spec_from_file_location("ws_mcp_missing", os.path.join(FILES, "ws_mcp.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    called = []
    monkeypatch.setattr(m, "call", lambda name, args: called.append((name, args)) or ("done", False))
    return m, called


def tool_call(m, name, args):
    r = m.handle({"id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})["result"]
    return r["content"][0]["text"], r["isError"]


def test_missing_path_is_named_and_the_tool_is_not_run(ws):
    m, called = ws
    text, err = tool_call(m, "ws_write_file", {"content": "<html></html>"})
    assert err and "path" in text and "ws_write_file" in text and called == []


def test_complete_call_runs(ws):
    m, called = ws
    assert tool_call(m, "ws_write_file", {"path": "a.html", "content": "x"}) == ("done", False)
    assert called == [("ws_write_file", {"path": "a.html", "content": "x"})]


def test_every_tool_schema_lists_only_known_properties_as_required(ws):
    m, _ = ws
    for t in m.TOOLS:
        s = t.get("inputSchema") or {}
        assert set(s.get("required") or ()) <= set((s.get("properties") or {}).keys()), t["name"]
