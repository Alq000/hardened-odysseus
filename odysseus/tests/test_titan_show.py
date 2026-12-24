"""titan patch 34 (src/titan_show.py) with stubbed Odysseus modules: marker parsing, workspace binding, file checks,
PDF -> upload + plain PDF document, text -> document."""
import hashlib, importlib.util, os, sys, types
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SID = "sess-1"
ENV = "c-" + hashlib.sha256(SID.encode()).hexdigest()[:12]


@pytest.fixture()
def ts(tmp_path, monkeypatch):
    calls = {"uploads": [], "pdfdocs": [], "rows": [], "active": []}

    class Handler:
        def save_upload(self, u, ip, owner=None):
            calls["uploads"].append((u.filename, u.file.read(), ip, owner))
            return {"id": "abc123.pdf"}
    stubs = {
        "src": types.ModuleType("src"),
        "src.tool_utils": types.SimpleNamespace(get_upload_handler=lambda: Handler()),
        "src.pdf_form_doc": types.SimpleNamespace(
            create_plain_pdf_document=lambda sid, uid, title: calls["pdfdocs"].append((sid, uid, title)) or "doc-pdf"),
        "src.agent_tools": types.ModuleType("src.agent_tools"),
        "src.agent_tools.document_tools": types.SimpleNamespace(set_active_document=calls["active"].append),
    }

    class Q:
        def filter(self, *a):
            return self
        def first(self):
            return types.SimpleNamespace(owner="king")

    class DB:
        def query(self, *a):
            return Q()
        def add(self, row):
            calls["rows"].append(row)
        def commit(self): pass
        def rollback(self): pass
        def close(self): pass

    class Col:
        def __eq__(self, o):
            return True
    Row = lambda **k: types.SimpleNamespace(**k)
    stubs["src.database"] = types.SimpleNamespace(SessionLocal=DB, Document=Row, DocumentVersion=Row,
                                                  Session=types.SimpleNamespace(id=Col()))
    for k, v in stubs.items():
        monkeypatch.setitem(sys.modules, k, v)
    spec = importlib.util.spec_from_file_location("titan_show", os.path.join(HERE, "..", "src", "titan_show.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "SHOW_ROOT", str(tmp_path))
    return m, tmp_path, calls


def put(tmp, env, name, data, rid="0123456789abcdef"):
    d = tmp / "files" / env / rid
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return f"Shown in the side panel: /work/{name}.\n[titan-show-file] files/{env}/{rid}/{name}"


def test_pdf_becomes_upload_and_pdf_document(ts):
    m, tmp, calls = ts
    r = m.import_shown(put(tmp, ENV, "report.pdf", b"%PDF-1.7 x"), SID, "king")
    assert r == {"doc_id": "doc-pdf", "title": "report.pdf", "language": "markdown"}
    assert calls["uploads"] == [("report.pdf", b"%PDF-1.7 x", "titan-show", "king")]
    assert calls["pdfdocs"] == [(SID, "abc123.pdf", "report.pdf")]


def test_text_and_csv_documents(ts):
    m, tmp, calls = ts
    r = m.import_shown(put(tmp, ENV, "notes.md", b"# Hi"), SID, "king")
    assert r["language"] == "markdown" and r["content"] == "# Hi" and calls["active"] == [r["doc_id"]]
    r = m.import_shown(put(tmp, ENV, "t.csv", b"a,b\n1,2", rid="1123456789abcdef"), SID, "king")
    assert r["content"].startswith("```csv\na,b")
    assert calls["rows"][0].owner == "king"


def test_other_chats_workspace_refused(ts):
    m, tmp, calls = ts
    other = "c-" + hashlib.sha256(b"sess-2").hexdigest()[:12]
    r = m.import_shown(put(tmp, other, "theirs.pdf", b"%PDF-1"), SID, "king")
    assert "another chat" in r["error"] and not calls["uploads"]


def test_bad_markers_and_files(ts, tmp_path):
    m, tmp, calls = ts
    assert m.import_shown("no marker here", SID, "king") is None
    assert m.import_shown(f"[titan-show-file] files/{ENV}/0123456789abcdef/../../etc/passwd", SID, "k") is None
    assert m.import_shown(f"[titan-show-file] files/{ENV}/0123456789abcdef/.hidden", SID, "k") is None
    (tmp_path / "secret.pdf").write_bytes(b"%PDF-secret")
    d = tmp / "files" / ENV / "2123456789abcdef"
    d.mkdir(parents=True)
    (d / "link.pdf").symlink_to(tmp_path / "secret.pdf")
    r = m.import_shown(f"[titan-show-file] files/{ENV}/2123456789abcdef/link.pdf", SID, "k")
    assert "could not open" in r["error"]
    assert "not a PDF" in m.import_shown(put(tmp, ENV, "fake.pdf", b"hello", rid="3123456789abcdef"), SID, "k")["error"]
    assert "UTF-8" in m.import_shown(put(tmp, ENV, "b.txt", b"\xff\xfe", rid="4123456789abcdef"), SID, "k")["error"]
    assert not calls["uploads"]


def test_marker_must_be_its_own_line(ts):
    m, tmp, _ = ts
    text = put(tmp, ENV, "a.md", b"x").replace("\n[titan", " [titan")
    assert m.import_shown(text, SID, "k") is None
