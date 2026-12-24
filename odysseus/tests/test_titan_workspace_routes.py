"""titan patch 47 (routes/titan_workspace_routes.py): the chat's workspace files, read-only."""
import hashlib, importlib, os
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TITAN_WORK_ROOT", str(tmp_path / "work"))
    import routes.titan_workspace_routes as W
    W = importlib.reload(W)
    owners = {"chat-A": True}
    def verify(request, sid, session_manager=None):
        if not owners.get(sid):
            raise HTTPException(404, "Session not found")
    monkeypatch.setattr(W, "_verify_session_owner", verify)
    app = FastAPI()
    app.dependency_overrides = {}
    r = W.setup_titan_workspace_routes()
    r.dependencies = []
    app.include_router(r)
    d = tmp_path / "work" / ("c-" + hashlib.sha256(b"chat-A").hexdigest()[:12])
    (d / "out").mkdir(parents=True)
    (d / "out" / "plot.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (d / "notes.md").write_text("# hi")
    (d / "page.html").write_text("<script>alert(1)</script>")
    (d / "data.bin").write_bytes(b"\0\1")
    (tmp_path / "secret.txt").write_text("nope")
    os.symlink(tmp_path / "secret.txt", d / "link.txt")
    other = tmp_path / "work" / ("c-" + hashlib.sha256(b"chat-B").hexdigest()[:12])
    other.mkdir()
    (other / "theirs.txt").write_text("B")
    owners["chat-B"] = False
    return TestClient(app), d


def test_list_root_and_subfolder(client):
    c, d = client
    j = c.get("/api/titan/workspace/chat-A/files").json()
    assert j["path"] == "/work" and j["parent"] is None
    names = [e["name"] for e in j["entries"]]
    assert names[0] == "out" and "link.txt" not in names                     # folders first, links hidden
    j = c.get("/api/titan/workspace/chat-A/files", params={"path": "/work/out"}).json()
    assert j["parent"] == "/work" and j["entries"][0]["path"] == "/work/out/plot.png"


@pytest.mark.parametrize("p", ["../", "/work/../..", "/work/link.txt", "../c-x/theirs.txt"])
def test_escapes_refused(client, p):
    c, _ = client
    assert c.get("/api/titan/workspace/chat-A/file", params={"path": p}).status_code in (404, 400)


def test_other_owner_refused(client):
    c, _ = client
    assert c.get("/api/titan/workspace/chat-B/files").status_code == 404
    assert c.get("/api/titan/workspace/chat-B/file", params={"path": "theirs.txt"}).status_code == 404


def test_types(client):
    c, _ = client
    r = c.get("/api/titan/workspace/chat-A/file", params={"path": "/work/out/plot.png"})
    assert r.headers["content-type"] == "image/png" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"].startswith("inline")
    r = c.get("/api/titan/workspace/chat-A/file", params={"path": "page.html"})
    assert r.headers["content-type"].startswith("text/plain")                 # HTML never renders
    assert "default-src 'none'" in r.headers["content-security-policy"]
    r = c.get("/api/titan/workspace/chat-A/file", params={"path": "data.bin"})
    assert r.headers["content-type"] == "application/octet-stream" and r.headers["content-disposition"].startswith("attachment")
    r = c.get("/api/titan/workspace/chat-A/file", params={"path": "notes.md", "download": 1})
    assert r.headers["content-disposition"].startswith("attachment") and r.text == "# hi"


def test_no_mount_is_503(tmp_path, monkeypatch, client):
    c, _ = client
    import routes.titan_workspace_routes as W
    monkeypatch.setattr(W, "ROOT", str(tmp_path / "missing"))
    assert c.get("/api/titan/workspace/chat-A/files").status_code == 503
    assert c.get("/api/titan/workspace/status").json() == {"available": False}


def test_status_available(client):
    c, _ = client
    assert c.get("/api/titan/workspace/status").json() == {"available": True}


def test_swapped_symlink_is_not_followed(client, tmp_path, monkeypatch):
    """A file replaced by a symlink after the path check must not be served (O_NOFOLLOW + fd check)."""
    c, d = client
    import routes.titan_workspace_routes as W
    real_resolve = W.resolve
    def racing(sid, rel):
        base, p = real_resolve(sid, rel)
        os.remove(p); os.symlink(tmp_path / "secret.txt", p)        # the swap, right after the check
        return base, p
    monkeypatch.setattr(W, "resolve", racing)
    r = c.get("/api/titan/workspace/chat-A/file", params={"path": "notes.md"})
    assert r.status_code == 404 and "nope" not in r.text


def test_swap_after_last_check_is_not_followed(client, tmp_path, monkeypatch):
    """The swap at the latest possible moment before the file is opened (after any stat/access check)."""
    c, d = client
    real_access = os.access
    def racing_access(path, mode, *a, **k):
        ok = real_access(path, mode, *a, **k)
        if str(path).endswith("notes.md") and os.path.isfile(path) and not os.path.islink(path):
            os.remove(path); os.symlink(tmp_path / "secret.txt", path)
        return ok
    monkeypatch.setattr(os, "access", racing_access)
    r = c.get("/api/titan/workspace/chat-A/file", params={"path": "notes.md"})
    assert "nope" not in r.text
