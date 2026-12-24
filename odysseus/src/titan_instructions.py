"""titan patch 13: the user's standing instructions (memory category "instruction").

Kept apart from memory.json on purpose: only the memory page itself (the routes in
routes/memory/memory_routes.py, with the page's own header) writes this file. The agent's
manage_memory tool, memory extraction, imports and API tokens never reach it.
"""
import json
import os
import threading
import time
import uuid

_LOCK = threading.Lock()
PREFIX = "ins_"
UI_HEADER = "x-odysseus-instructions"


def _path(memory_manager):
    return os.path.join(os.path.dirname(os.path.abspath(memory_manager.memory_file)), "instructions.json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    if not isinstance(data, list):
        raise RuntimeError(f"{path} is not a list")
    return [e for e in data if isinstance(e, dict) and str(e.get("id", "")).startswith(PREFIX)]


def _write(path, entries):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _mine(entry, owner):
    return owner is None or entry.get("owner") == owner          # owner None = auth disabled (as memories)


def load(memory_manager, owner):
    with _LOCK:
        return [dict(e) for e in _read(_path(memory_manager)) if _mine(e, owner)]


def get(memory_manager, entry_id, owner):
    return next((e for e in load(memory_manager, owner) if e["id"] == entry_id), None)


def add(memory_manager, text, owner):
    text = str(text or "").strip()
    if not text:
        raise ValueError("empty instruction")
    entry = {"id": PREFIX + uuid.uuid4().hex[:12], "text": text[:5000], "category": "instruction",
             "source": "user", "owner": owner, "pinned": False, "timestamp": int(time.time())}
    with _LOCK:
        p = _path(memory_manager)
        entries = _read(p)
        entries.append(entry)
        _write(p, entries)
    return entry


def change(memory_manager, entry_id, owner, **fields):
    with _LOCK:
        p = _path(memory_manager)
        entries = _read(p)
        for e in entries:
            if e["id"] == entry_id and _mine(e, owner):
                if "text" in fields:
                    t = str(fields["text"] or "").strip()
                    if not t:
                        raise ValueError("empty instruction")
                    e["text"] = t[:5000]
                    e["timestamp"] = int(time.time())
                if "pinned" in fields:
                    e["pinned"] = bool(fields["pinned"])
                _write(p, entries)
                return dict(e)
    return None


def delete(memory_manager, entry_id, owner):
    with _LOCK:
        p = _path(memory_manager)
        entries = _read(p)
        keep = [e for e in entries if not (e["id"] == entry_id and _mine(e, owner))]
        if len(keep) == len(entries):
            return False
        _write(p, keep)
        return True


def pick(message, instructions, memories, tokens, k=8):
    """The memory search's keyword scoring (BM25, same thresholds), with word rarity measured over memories
    AND instructions together, and the corpus counted as at least 20 entries so a word in your one instruction
    still counts as rare when you have few memories."""
    import math
    q = set(tokens(message))
    if not q or not instructions:
        return []
    corpus = list(memories or []) + list(instructions)
    toks = [set(tokens(str(m.get("text", "")))) for m in corpus]
    n = max(len(corpus), 20)
    df = {}
    for ts in toks:
        for t in ts:
            df[t] = df.get(t, 0) + 1
    avg = max(sum(len(ts) for ts in toks) / max(len(toks), 1), 1)
    now = time.time()
    out = []
    for m, ts in zip(corpus[len(memories or []):], toks[len(memories or []):]):
        kw = 0.0
        for t in q & ts:
            idf = math.log((n - df[t] + 0.5) / (df[t] + 0.5) + 1)
            kw += idf * 2.5 / (1 + 1.5 * (0.25 + 0.75 * len(ts) / avg))
        kw_norm = min(kw / 6.0, 1.0)
        recency = 1.0 / (1.0 + max((now - m.get("timestamp", 0)) / 86400, 0) * 0.05)
        final = 0.95 * kw_norm + 0.05 * recency
        if kw_norm >= 0.08 and final > 0.12:
            out.append((final, m))
    out.sort(key=lambda x: x[0], reverse=True)
    return [m for _, m in out[:k]]


def from_memory_page(request):
    """Only the memory page's own requests may write instructions: its header, a browser session (no API
    token) and, if the browser sends one, this server's own origin."""
    headers = getattr(request, "headers", None)
    if headers is None or headers.get(UI_HEADER) != "1":     # no headers (internal caller): not the page
        return False
    try:
        from src.auth_helpers import is_delegated_credential
        if is_delegated_credential(request):
            return False
    except Exception:
        return False
    origin = headers.get("origin")
    if origin:
        host = headers.get("host", "")
        if origin.split("://", 1)[-1].rstrip("/") != host:
            return False
    return True


# Memories the user wrote or edited on the memory page itself. Kept as hashes of owner + text in their own file,
# written only by the page's requests: a memory whose current text matches counts as the user's own, so it
# doesn't arm the untrusted-content approval gate. Anything the agent writes or rewrites (new text) doesn't
# match and stays untrusted.
def _upath(memory_manager):
    f = getattr(memory_manager, "memory_file", None)     # a store without a file: nothing counts as user-written
    return os.path.join(os.path.dirname(os.path.abspath(f)), "user_memories.json") if f else None


def _digest(owner, text):
    import hashlib
    return hashlib.sha256((str(owner) + "|" + str(text or "").strip()).encode("utf-8")).hexdigest()


def _user_digests(memory_manager):
    p = _upath(memory_manager)
    if not p:
        return set()
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        return set(data) if isinstance(data, list) else set()
    except (FileNotFoundError, ValueError):
        return set()


def mark_user_text(memory_manager, text, owner):
    if not str(text or "").strip() or not _upath(memory_manager):
        return
    with _LOCK:
        digests = _user_digests(memory_manager)
        digests.add(_digest(owner, text))
        p = _upath(memory_manager)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(sorted(digests), f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)


def split_user_written(memory_manager, entries, owner):
    digests = _user_digests(memory_manager)
    own = lambda m: _digest(m.get("owner", owner), m.get("text")) in digests
    return [m for m in entries if own(m)], [m for m in entries if not own(m)]
