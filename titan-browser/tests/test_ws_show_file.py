"""ws_show_file: copies a chat's file into SHOW/files/<env>/<rand>/ for Odysseus's side panel. No containers needed.
Run:  python3 -m pytest -q /work/titan-browser/tests/test_ws_show_file.py"""
import importlib.util, json, os, sys, time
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
    spec = importlib.util.spec_from_file_location("ws_mcp_show", os.path.join(FILES, "ws_mcp.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    env = m.env_id("chat-A")
    work = tmp_path / "work" / env
    work.mkdir(parents=True)
    return m, tmp_path, work, env


def show(m, path, sid="chat-A"):
    return m.call("ws_show_file", {"path": path, "_odysseus_session_id": sid})


def test_pdf_is_copied_with_marker_and_meta(ws):
    m, tmp, work, env = ws
    (work / "out").mkdir()
    (work / "out" / "Report 2026.pdf").write_bytes(b"%PDF-1.7\n...")
    text, failed = show(m, "/work/out/Report 2026.pdf")
    assert not failed, text
    marker = text.split("[titan-show-file] ")[1].strip()
    assert marker.startswith(f"files/{env}/") and marker.endswith("/Report_2026.pdf")
    copy = tmp / "show" / marker
    assert copy.read_bytes() == b"%PDF-1.7\n..." and oct(copy.stat().st_mode & 0o777) == "0o644"
    meta = json.load(open(copy.parent / "show.json"))
    assert meta["path"] == "/work/out/Report 2026.pdf" and meta["bytes"] == 12
    assert not list(copy.parent.glob("*.part"))


def test_text_kinds_ok_binary_and_fake_pdf_refused(ws):
    m, _, work, _ = ws
    (work / "a.md").write_text("# hi\n")
    (work / "b.csv").write_bytes(b"\xff\xfe\x00bin")
    (work / "c.pdf").write_text("not a pdf")
    (work / "d.exe").write_bytes(b"MZ")
    assert not show(m, "a.md")[1]
    assert "not UTF-8" in show(m, "b.csv")[0]
    assert "does not look like a PDF" in show(m, "c.pdf")[0]
    t, f = show(m, "d.exe")
    assert f and "expected" in t


def test_escapes_symlinks_and_other_chats_refused(ws):
    m, tmp, work, env = ws
    secret = tmp / "secret.pdf"
    secret.write_bytes(b"%PDF-secret")
    (work / "link.pdf").symlink_to(secret)
    other = tmp / "work" / m.env_id("chat-B")
    other.mkdir()
    (other / "theirs.pdf").write_bytes(b"%PDF-theirs")
    for p in ("../secret.pdf", "link.pdf", f"../{m.env_id('chat-B')}/theirs.pdf", "/etc/passwd.pdf"):
        t, f = show(m, p)
        assert f, (p, t)
    assert not (tmp / "show" / "files").exists() or not any((tmp / "show" / "files").rglob("*.pdf"))


def test_size_limit(ws, monkeypatch):
    m, _, work, _ = ws
    monkeypatch.setattr(m, "MAX_SHOW_BYTES", 100)
    (work / "big.txt").write_text("x" * 101)
    t, f = show(m, "big.txt")
    assert f and "at most" in t


def test_old_copies_pruned(ws):
    m, tmp, work, env = ws
    (work / "a.txt").write_text("a")
    first = show(m, "a.txt")[0].split("] ")[1].strip()
    d = tmp / "show" / first
    old = time.time() - 4 * 86400
    os.utime(d.parent, (old, old))
    show(m, "a.txt")
    assert not d.parent.exists()
