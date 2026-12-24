"""titan patch 32: per-chat state for titan's status export (odysseus_status.py reads /titan-status/odysseus.json).

Hooked into chat_routes' _safe_stream: every SSE chunk of a chat run passes observe(); nothing else in Odysseus
changes. States: prep (building context / waiting for the model), thinking, writing, tool (name in "tool"),
approval (waiting at the gate), done, error, stopped. Token events are recognised by substring checks (no JSON
parse per token); the file is rewritten atomically on a state change, at most once a second for counters.
Disabled when /titan-status (TITAN_STATUS_DIR) isn't mounted."""
import json
import os
import time

DIR = os.environ.get("TITAN_STATUS_DIR", "/titan-status")
KEEP_DONE_S = 600
_chats = {}
_last_write = 0.0
_dirty = False


def _enabled():
    return os.path.isdir(DIR) and os.access(DIR, os.W_OK)


def _write(force=False):
    global _last_write, _dirty
    now = time.time()
    if not force and now - _last_write < 1.0:
        _dirty = True
        return
    for sid in [s for s, c in _chats.items() if c["state"] in ("done", "error", "stopped")
                and now - c["since"] > KEEP_DONE_S]:
        _chats.pop(sid, None)
    data = {"updated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "chats": [public(c) for c in sorted(_chats.values(), key=lambda c: -c["since"])[:20]]}
    tmp = os.path.join(DIR, ".odysseus.json.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, os.path.join(DIR, "odysseus.json"))
        _last_write, _dirty = now, False
    except OSError:
        pass


def _set(sid, state, **kw):
    c = _chats.setdefault(sid, {"id": sid, "state": None, "tool": None, "model": None, "since": time.time(),
                                "round": None, "tokens_out": 0, "tok_s": None, "approval": None, "_t0": time.time()})
    changed = c["state"] != state or any(c.get(k) != v for k, v in kw.items())
    if c["state"] != state:
        c["since"] = time.time()
    c["state"] = state
    c.update(kw)
    if changed:
        _write(force=state in ("approval", "done", "error", "stopped", "tool"))
    elif _dirty:
        _write()


def start(sid):
    if not _enabled():
        return
    c = _chats.pop(sid, None)
    _set(sid, "prep", tool=None, approval=None, model=(c or {}).get("model"))
    _chats[sid].update(tokens_out=0, _t0=time.time(), tok_s=None)


def observe(sid, chunk):
    """chunk: one SSE string from the stream (may hold several 'data:' lines)."""
    if sid not in _chats:
        return
    c = _chats[sid]
    for line in str(chunk).split("\n"):
        if not line.startswith("data:"):
            continue
        p = line[5:].strip()
        if p.startswith('{"delta"') or ('"delta"' in p[:40] and '"type"' not in p[:60]):
            c["tokens_out"] += 1
            el = time.time() - c["_t0"]
            c["tok_s"] = round(c["tokens_out"] / el, 1) if el > 1 else None
            _set(sid, "thinking" if '"thinking": true' in p or '"thinking":true' in p else "writing", tool=None)
            continue
        if '"type"' not in p[:80]:
            continue
        try:
            ev = json.loads(p)
        except ValueError:
            continue
        t = ev.get("type")
        if t == "model_info":
            m = ev.get("model") or (ev.get("data") or {}).get("model")
            if m:
                c["model"] = str(m)[:80]
        elif t == "tool_start":
            _set(sid, "tool", tool=str(ev.get("tool") or "")[:60] or None)
        elif t == "tool_output":
            _set(sid, "prep", tool=None)
        elif t == "ask_user":
            d = ev.get("data") or {}
            _set(sid, "approval" if d.get("kind") == "tool_approval" else "waiting",
                 approval=str(d.get("tool") or d.get("summary") or "")[:120] or None)
        elif t in ("error", "stream_error"):
            _set(sid, "error")
        elif t == "final_response":
            _set(sid, "done", tool=None)


def end(sid, cancelled=False):
    c = _chats.get(sid)
    if not c:
        return
    if c["state"] not in ("done", "error", "approval", "waiting"):
        _set(sid, "stopped" if cancelled else "done", tool=None)
    else:
        _write(force=True)


def public(c):
    return {k: v for k, v in c.items() if not k.startswith("_")}
