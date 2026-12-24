"""titan patch 34: files the model shows with titan's ws_show_file tool open in the side panel.

titan's workspace server copies the file to /titan-show/files/<env>/<random>/<name> (mounted read-only here) and
puts a marker line in the tool output. This module checks the marker belongs to THIS chat's workspace (env id =
"c-" + sha256(session id)[:12], the same rule as the workspace server), stores the file as an upload of the chat's
owner, and creates a document: PDFs open in the PDF viewer, text kinds as an editable document."""
import hashlib
import io
import logging
import os
import re
import stat
import uuid

logger = logging.getLogger(__name__)

SHOW_ROOT = "/titan-show"
MAX_BYTES = 20 << 20
_MARK = re.compile(r"^\[titan-show-file\] (files/(c-[0-9a-f]{12}|scratch)/([0-9a-f]{16})/([A-Za-z0-9_][A-Za-z0-9._-]{0,99}))$",
                   re.M)
_LANG = {".md": "markdown", ".txt": "text", ".csv": "csv", ".json": "json"}


def env_for(session_id):
    return "c-" + hashlib.sha256(str(session_id).encode()).hexdigest()[:12] if session_id else "scratch"


def _read_checked(rel):
    root = os.path.realpath(os.path.join(SHOW_ROOT, "files"))
    path = os.path.join(SHOW_ROOT, rel)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        real = os.path.realpath(f"/proc/self/fd/{fd}")
        if not stat.S_ISREG(st.st_mode) or not real.startswith(root + os.sep) or st.st_size > MAX_BYTES:
            raise ValueError("not a shown file")
        with os.fdopen(fd, "rb") as f:
            fd = None
            return f.read(MAX_BYTES + 1)
    finally:
        if fd is not None:
            os.close(fd)


def import_shown(output_text, session_id, owner, title=None):
    """Marker -> {"doc_id", "title", "language"} or {"error"}; None when there is no marker."""
    m = _MARK.search(output_text or "")
    if not m:
        return None
    rel, env, _rid, name = m.groups()
    if env != env_for(session_id):
        logger.warning("titan_show: marker for another workspace ignored (%s)", env)
        return {"error": "that file belongs to another chat's workspace"}
    try:
        data = _read_checked(rel)
    except (OSError, ValueError) as e:
        return {"error": f"could not open the shown file: {e}"}
    ext = os.path.splitext(name)[1].lower()
    title = (title or name)[:120]
    if ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            return {"error": "not a PDF"}
        from starlette.datastructures import UploadFile
        from src.tool_utils import get_upload_handler
        from src.pdf_form_doc import create_plain_pdf_document
        handler = get_upload_handler()
        if handler is None:
            return {"error": "uploads are not available"}
        try:
            up = handler.save_upload(UploadFile(file=io.BytesIO(data), filename=name), "titan-show", owner=owner)
        except Exception as e:  # noqa: BLE001 - HTTPException (size/type) or I/O
            return {"error": f"could not store the PDF: {getattr(e, 'detail', e)}"}
        doc_id = create_plain_pdf_document(session_id, up["id"], title)
        return {"doc_id": doc_id, "title": title, "language": "markdown"} if doc_id else {"error": "could not create the document"}
    if ext not in _LANG:
        return {"error": "unsupported file type"}
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return {"error": "not UTF-8 text"}
    lang = _LANG[ext]
    if lang == "csv" or lang == "json":
        text = f"```{lang}\n{text}\n```\n"
        lang = "markdown"
    from src.database import SessionLocal, Document, DocumentVersion, Session as DbSession
    from src.agent_tools.document_tools import set_active_document
    db = SessionLocal()
    try:
        sess = db.query(DbSession).filter(DbSession.id == session_id).first()
        doc_id = str(uuid.uuid4())
        db.add(Document(id=doc_id, session_id=session_id, title=title, language=lang, current_content=text,
                        version_count=1, is_active=True, owner=sess.owner if sess else owner))
        db.add(DocumentVersion(id=str(uuid.uuid4()), document_id=doc_id, version_number=1, content=text,
                               summary="Shown from the workspace", source="upload"))
        db.commit()
        set_active_document(doc_id)
        return {"doc_id": doc_id, "title": title, "language": lang, "content": text}
    except Exception as e:  # noqa: BLE001
        db.rollback()
        logger.error("titan_show: document creation failed: %s", e)
        return {"error": "could not create the document"}
    finally:
        db.close()
