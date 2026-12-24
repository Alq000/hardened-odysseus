"""titan patch 47: the chat's workspace files (titan's /work for that chat), read-only, for the Files panel.

titan's launcher mounts the workspaces read-only at /titan-work; a chat's folder is c-<sha256(chat id)[:12]>, the
same name titan's workspace server (ws_mcp.py env_id) uses. Only the chat's owner can list or open its files;
paths are resolved and must stay inside that chat's folder (symlinks pointing out are refused). Pictures, PDFs,
video and plain text open in the browser (text always as text/plain, everything with nosniff); any other type is a
download, so a file the model wrote (HTML, SVG, ...) never runs on Odysseus's origin."""
import hashlib
import os
import stat

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from routes.session_routes import _verify_session_owner
from src.auth_helpers import require_chat_api_token_scope

ROOT = os.environ.get("TITAN_WORK_ROOT", "/titan-work")
MAX_ENTRIES = 1000
INLINE = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
          ".webp": "image/webp", ".pdf": "application/pdf", ".mp4": "video/mp4", ".webm": "video/webm"}
TEXT = {".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".sh", ".toml", ".yaml", ".yml", ".ini",
        ".c", ".h", ".cpp", ".rs", ".go", ".java", ".sql", ".tex", ".xml", ".html", ".css", ".svg"}


def chat_dir(session_id: str) -> str:
    return os.path.join(ROOT, "c-" + hashlib.sha256(str(session_id).encode()).hexdigest()[:12])


def resolve(session_id: str, rel: str) -> tuple[str, str]:
    """-> (base, absolute path inside it). rel may be '/work/x', 'x' or ''."""
    base = os.path.realpath(chat_dir(session_id))
    if not os.path.isdir(base):
        raise HTTPException(404, "This chat has no workspace files yet")
    r = str(rel or "")
    if r == "/work" or r.startswith("/work/"):
        r = r[len("/work"):]
    r = r.lstrip("/")
    if "\x00" in r:
        raise HTTPException(400, "bad path")
    p = os.path.realpath(os.path.join(base, r))
    if p != base and not p.startswith(base + os.sep):
        raise HTTPException(404, "not in this chat's workspace")
    return base, p


def shown(base: str, p: str) -> str:
    return "/work" + ("/" + os.path.relpath(p, base) if p != base else "")


def setup_titan_workspace_routes():
    router = APIRouter(prefix="/api/titan/workspace", tags=["titan"],
                       dependencies=[Depends(require_chat_api_token_scope)])

    @router.get("/status")
    async def status():
        return {"available": os.path.isdir(ROOT)}

    @router.get("/{session_id}/files")
    async def list_files(request: Request, session_id: str, path: str = ""):
        _verify_session_owner(request, session_id)
        if not os.path.isdir(ROOT):
            raise HTTPException(503, "Workspace files are not available here (titan's launcher mounts them)")
        base, p = resolve(session_id, path)
        if not os.path.isdir(p):
            raise HTTPException(404, "not a folder")
        out = []
        with os.scandir(p) as it:
            for e in it:
                if len(out) >= MAX_ENTRIES:
                    break
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISLNK(st.st_mode):
                    continue                       # never follow links in a workspace the model controls
                is_dir = stat.S_ISDIR(st.st_mode)
                if not is_dir and not stat.S_ISREG(st.st_mode):
                    continue
                ext = os.path.splitext(e.name)[1].lower()
                out.append({"name": e.name, "path": shown(base, os.path.join(p, e.name)), "dir": is_dir,
                            "size": None if is_dir else st.st_size, "mtime": int(st.st_mtime),
                            "opens": (not is_dir) and (ext in INLINE or ext in TEXT)})
        out.sort(key=lambda x: (not x["dir"], x["name"].lower()))
        return {"path": shown(base, p), "parent": None if p == base else shown(base, os.path.dirname(p)),
                "entries": out, "truncated": len(out) >= MAX_ENTRIES}

    @router.get("/{session_id}/file")
    async def get_file(request: Request, session_id: str, path: str, download: int = 0):
        _verify_session_owner(request, session_id)
        if not os.path.isdir(ROOT):
            raise HTTPException(503, "Workspace files are not available here")
        base, p = resolve(session_id, path)
        # open first, then check what was opened: the model controls the workspace and could swap a checked file
        # for a symlink in between (O_NOFOLLOW + the descriptor's real path, as titan's ws_mcp does)
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
        except PermissionError:
            raise HTTPException(403, "this file is not readable from Odysseus (made private inside the workspace)")
        except OSError:
            raise HTTPException(404, "no such file")
        try:
            st = os.fstat(fd)
            real = os.path.realpath(f"/proc/self/fd/{fd}")
            if not stat.S_ISREG(st.st_mode) or not real.startswith(base + os.sep):
                raise HTTPException(404, "not a file in this chat's workspace")
        except BaseException:
            os.close(fd)
            raise
        name = os.path.basename(p)
        ext = os.path.splitext(name)[1].lower()
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "Content-Length": str(st.st_size),
                   "Content-Security-Policy": "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"}
        from urllib.parse import quote
        disp = "inline"
        if not download and ext in INLINE:
            media = INLINE[ext]
            if ext == ".pdf":
                headers.pop("Content-Security-Policy")   # the browser's PDF viewer needs its own scripts
        elif not download and ext in TEXT:
            media = "text/plain; charset=utf-8"
        else:
            media, disp = "application/octet-stream", "attachment"
        headers["Content-Disposition"] = f"{disp}; filename*=utf-8''{quote(name)}"

        def chunks(f=os.fdopen(fd, "rb")):
            with f:
                while True:
                    b = f.read(1 << 20)
                    if not b:
                        break
                    yield b
        return StreamingResponse(chunks(), media_type=media, headers=headers)

    return router
