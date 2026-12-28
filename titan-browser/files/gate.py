#!/usr/bin/env python3
"""gate.py <ask socket> <ui socket> <state dir> - titan's approval gate for the agent's own tools.

The tools that act in the world (br_click, br_type, br_press, mail_send, ws_install, ws_make_images) ask here
before they act:
  ask socket (br_server in the browser container, mail_mcp on titan):  POST /ask {tool, session, summary}
      -> waits for your decision (up to 120 s; no answer = deny) and answers {"allow": true|false, "why": ...}
  ui socket (only nginx, for the overlay in the Odysseus page):
      GET  /pending                     the open requests (cards in the overlay)
      POST /decide {id, decision}       decision = once | chat | deny   ("chat" = always for this chat)
      GET  /policy?session=ID           this chat's auto-approve switches
      POST /policy {session, tool, on}  set a switch for this chat; it also becomes the default for NEW chats
Writes need the overlay's header (X-Titan-Dial: 1) and, if the browser sends one, Odysseus's own origin.
A new chat starts with the switches you set most recently (copied when it first asks), so a later change in one
chat never changes another existing chat. The ask socket cannot decide anything.
"""
import json
import os
import socketserver
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

ASK, UI, STATE = sys.argv[1], sys.argv[2], sys.argv[3]
POLICY = os.path.join(STATE, "policy.json")
ORIGINS = tuple(o for o in os.environ.get("GATE_ORIGINS", "http://127.0.0.1:7001").split(",") if o)
ORIGIN = ORIGINS[0]
GATED = {"br_click": "Click in the agent's browser", "br_type": "Type in the agent's browser",
         "br_press": "Press a key in the agent's browser", "mail_send": "Send an email from the agent's mailbox",
         "ws_install": "Install software in the chat's workspace (with network)",
         "ws_make_images": "Make pictures with the image model (GLM goes offline for a few minutes)",
         "ws_make_video": "Make videos with sound with the video model (GLM goes offline for a few minutes)",
         "ws_video": "Edit or make videos / edit a picture (GLM goes offline while it renders - minutes to hours)"}
# One click in the Auto menu: actions that are reasonably safe to leave to the agent (user's pick, 12-27). Not mail_send.
# ws_install is safe to include because the secret scan (patch 70) checks install commands before anything runs.
PRESETS = {"trusted": ("br_click", "br_type", "br_press", "ws_install", "ws_make_images", "ws_make_video", "ws_video")}
WAIT_S = 120                     # no answer in 2 min -> the safe option (deny); below the MCP client's 300 s timeout
LOCK = threading.Condition()
PENDING = {}                     # id -> {tool, session, summary, at, decision}


def load():
    try:
        with open(POLICY, encoding="utf-8") as f:
            p = json.load(f)
    except (FileNotFoundError, ValueError):
        p = {}
    p.setdefault("defaults", {t: False for t in GATED})
    p.setdefault("chats", {})
    return p


def save(p):
    tmp = POLICY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=1)
    os.replace(tmp, POLICY)


def chat_policy(p, session):
    if session not in p["chats"]:                       # first time: inherit your latest choices
        p["chats"][session] = dict(p["defaults"])
        save(p)
    return p["chats"][session]


def ask(tool, session, summary):
    if tool not in GATED:
        return {"allow": False, "why": f"unknown gated tool {tool}"}
    session = str(session or "scratch")[:80]
    with LOCK:
        p = load()
        if chat_policy(p, session).get(tool):
            return {"allow": True, "why": "auto-approved for this chat"}
        rid = uuid.uuid4().hex[:12]
        PENDING[rid] = {"id": rid, "tool": tool, "label": GATED[tool], "session": session,
                        "summary": str(summary)[:2000], "at": time.time(), "decision": None}
        deadline = time.time() + WAIT_S
        while PENDING[rid]["decision"] is None and time.time() < deadline:
            LOCK.wait(deadline - time.time())
        d = PENDING.pop(rid)["decision"]
        LOCK.notify_all()
    if d is None:
        return {"allow": False, "why": "denied automatically: no answer within 2 minutes - ask the user and try again"}
    return {"allow": d in ("once", "chat"), "why": {"once": "approved once", "chat": "approved (always in this chat)",
                                                     "deny": "denied by the user"}[d]}


def decide(rid, decision):
    if decision not in ("once", "chat", "deny"):
        raise ValueError("decision must be once, chat or deny")
    with LOCK:
        req = PENDING.get(rid)
        if not req or req["decision"] is not None:
            raise KeyError("no such open request")
        if decision == "chat":
            p = load()
            chat_policy(p, req["session"])[req["tool"]] = True
            p["defaults"][req["tool"]] = True           # your latest choice carries into new chats
            save(p)
        req["decision"] = decision
        LOCK.notify_all()


def set_policy(session, tool, on):
    if tool not in GATED:
        raise ValueError("unknown tool")
    with LOCK:
        p = load()
        chat_policy(p, str(session)[:80])[tool] = bool(on)
        p["defaults"][tool] = bool(on)
        save(p)
        return p["chats"][str(session)[:80]]


def set_preset(session, preset, on=True):
    if preset not in PRESETS:
        raise ValueError("unknown preset")
    with LOCK:
        p = load()
        cur = chat_policy(p, str(session)[:80])
        for t in PRESETS[preset]:
            cur[t] = bool(on)
            p["defaults"][t] = bool(on)
        save(p)
        return cur


class Base(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def address_string(self):
        return "local"

    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= 20000:
            raise ValueError("bad length")
        return json.loads(self.rfile.read(n))


class AskHandler(Base):
    def do_POST(self):
        if self.path != "/ask":
            return self.reply(404, {"error": "not found"})
        try:
            b = self.body()
            self.reply(200, ask(str(b.get("tool")), b.get("session"), b.get("summary", "")))
        except (ValueError, json.JSONDecodeError) as e:
            self.reply(400, {"error": str(e)})


class UiHandler(Base):
    def do_GET(self):
        u = urlsplit(self.path)
        if u.path == "/pending":
            with LOCK:
                items = [{k: v for k, v in r.items() if k != "decision"} for r in PENDING.values()
                         if r["decision"] is None]
            return self.reply(200, {"pending": sorted(items, key=lambda r: r["at"]), "wait_s": WAIT_S, "now": time.time()})
        if u.path == "/policy":
            session = (parse_qs(u.query).get("session") or ["scratch"])[0][:80]
            with LOCK:
                p = load()
                cur = p["chats"].get(session, p["defaults"])
            return self.reply(200, {"session": session, "tools": GATED, "auto": cur, "defaults": p["defaults"],
                                    "presets": {k: list(v) for k, v in PRESETS.items()}})
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.headers.get("X-Titan-Dial") != "1" or self.headers.get("Origin") not in (None, *ORIGINS):
            return self.reply(403, {"error": "forbidden"})
        try:
            b = self.body()
            if self.path == "/decide":
                decide(str(b.get("id")), str(b.get("decision")))
                return self.reply(200, {"ok": True})
            if self.path == "/policy":
                return self.reply(200, {"auto": set_policy(b.get("session") or "scratch", str(b.get("tool")),
                                                           b.get("on"))})
            if self.path == "/preset":
                return self.reply(200, {"auto": set_preset(b.get("session") or "scratch", str(b.get("preset")),
                                                           b.get("on", True))})
            self.reply(404, {"error": "not found"})
        except KeyError as e:
            self.reply(404, {"error": str(e)})
        except (ValueError, json.JSONDecodeError) as e:
            self.reply(400, {"error": str(e)})

    def do_OPTIONS(self):
        self.reply(405, {"error": "no"})


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def handle_error(self, request, client_address):   # a client that hung up early: nothing to report
        pass


def listen(path, handler):
    if os.path.exists(path):
        os.unlink(path)
    old = os.umask(0o177)
    srv = Server(path, handler)
    os.umask(old)
    return srv


if __name__ == "__main__":
    os.makedirs(STATE, exist_ok=True)
    a, u = listen(ASK, AskHandler), listen(UI, UiHandler)
    threading.Thread(target=a.serve_forever, daemon=True).start()
    print(f"gate: asking on {ASK}, overlay on {UI}", flush=True)
    u.serve_forever()
