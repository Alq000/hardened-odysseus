"""ws_edit_file: exact old->new replacement inside the chat's container. The container is simulated: run_in runs
the same argv locally with /work mapped to a temp dir.  Run: python3 -m pytest -q tests/test_ws_edit_file.py"""
import importlib.util, json, os, subprocess, sys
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
    spec = importlib.util.spec_from_file_location("ws_mcp_edit", os.path.join(FILES, "ws_mcp.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    root = tmp_path / "root"
    root.mkdir()

    def fake_run_in(env, argv, timeout, stdin=None, track=False):
        # the container's /work is `root`: rewrite the path in the JSON payload
        data = json.loads(stdin)
        data["p"] = str(root) + data["p"][len("/work"):]
        r = subprocess.run(argv, input=json.dumps(data).encode(), capture_output=True, timeout=30)
        text = (r.stdout + r.stderr).decode().replace(str(root), "/work")
        return f"[exit code {r.returncode}]\n" + text, r.returncode != 0
    monkeypatch.setattr(m, "run_in", fake_run_in)
    return m, root


def edit(m, **a):
    return m.call("ws_edit_file", dict(a, _odysseus_session_id="chat-A"))


def test_single_replace_keeps_rest_and_mode(ws):
    m, root = ws
    f = root / "duration.py"
    f.write_text("def f(s):\n    return s.strip()\n\nprint(f(' x '))\n")
    os.chmod(f, 0o755)
    out, failed = edit(m, path="/work/duration.py", old_text="    return s.strip()\n", new_text="    return s.split()\n")
    assert not failed and out == "replaced 1 occurrence in /work/duration.py"
    assert f.read_text() == "def f(s):\n    return s.split()\n\nprint(f(' x '))\n"
    assert oct(os.stat(f).st_mode & 0o777) == "0o755"
    assert not (root / "duration.py.ws-edit.tmp").exists()


def test_ambiguous_and_replace_all(ws):
    m, root = ws
    f = root / "a.txt"; f.write_text("x=1\nx=1\n")
    out, failed = edit(m, path="a.txt", old_text="x=1", new_text="x=2")
    assert failed and "occurs 2 times" in out and f.read_text() == "x=1\nx=1\n"
    out, failed = edit(m, path="a.txt", old_text="x=1", new_text="x=2", replace_all=True)
    assert not failed and "replaced 2 occurrences" in out and f.read_text() == "x=2\nx=2\n"


def test_not_found_missing_empty_crlf(ws):
    m, root = ws
    (root / "b.txt").write_text("hello\r\nworld\r\n", newline="")
    out, failed = edit(m, path="b.txt", old_text="hello\nworld", new_text="z")
    assert failed and "not found" in out and "CRLF" in out
    out, failed = edit(m, path="nope.py", old_text="a", new_text="b")
    assert failed and "does not exist" in out
    out, failed = edit(m, path="b.txt", old_text="", new_text="b")
    assert failed and "empty" in out
    assert (root / "b.txt").read_bytes() == b"hello\r\nworld\r\n"


def test_binary_and_escape(ws):
    m, root = ws
    (root / "img.bin").write_bytes(b"\xff\xfe\x00\x81")
    out, failed = edit(m, path="img.bin", old_text="a", new_text="b")
    assert failed and "UTF-8" in out
    with pytest.raises(ValueError):
        edit(m, path="../etc/passwd", old_text="a", new_text="b")


def test_listed_in_tools(ws):
    m, _ = ws
    t = [x for x in m.TOOLS if x["name"] == "ws_edit_file"][0]
    assert t["inputSchema"]["required"] == ["path", "old_text", "new_text"]
