#!/usr/bin/env python3
"""llm_gate.py - the local-model socket with a path allowlist, auto-sleep and wake-on-request (titan).

Replaces the plain socat bridge in front of vLLM (glm53/qwen4 pods). Runs inside the model's pod (shares its
network namespace), stdlib only.

  llm_gate.py PUBLIC_SOCK CONTROL_SOCK [UPSTREAM=127.0.0.1:8000]

PUBLIC_SOCK  (glm53.sock - Odysseus's bridge, cc-llm, the agent): only inference paths pass. Everything else -
             above all vLLM's dev endpoints (/sleep, /wake_up, /is_sleeping, /collective_rpc, /reset_*, profiling)
             that VLLM_SERVER_DEV_MODE turns on - gets 403 and never reaches vLLM.
CONTROL_SOCK (only the launcher has it; never mounted into Odysseus, the agent or the sandbox):
             GET /state, POST /sleep, POST /wake, POST /idle?minutes=N (0 = never).
Auto-sleep:  after IDLE minutes without requests (and none open - streams count until they end) the gate puts vLLM
             to sleep (LEVEL 1 or 2). A request that arrives while asleep wakes it first (level 2 also reloads the
             weights) and is then forwarded; the caller just sees a slower first token.
Env: LLM_GATE_IDLE_MIN (0 = off, default 0), LLM_GATE_LEVEL (1|2, default 1), LLM_GATE_STATE (file, optional).
"""
import asyncio
import json
import os
import re
import sys
import time

PUBLIC, CONTROL = sys.argv[1], sys.argv[2]
UP_HOST, UP_PORT = (sys.argv[3] if len(sys.argv) > 3 else "127.0.0.1:8000").rsplit(":", 1)
UP_PORT = int(UP_PORT)
LEVEL = 2 if os.environ.get("LLM_GATE_LEVEL") == "2" else 1
STATE_FILE = os.environ.get("LLM_GATE_STATE", "")

# method, exact path - query strings are allowed on these, nothing else.
ALLOW = {
    ("GET", "/v1/models"), ("GET", "/health"), ("GET", "/metrics"), ("GET", "/version"), ("GET", "/ping"),
    ("POST", "/v1/chat/completions"), ("POST", "/v1/completions"), ("POST", "/tokenize"), ("POST", "/detokenize"),
    ("POST", "/v1/embeddings"), ("POST", "/v1/responses"),
}
MAX_HEAD = 64 * 1024
MAX_BODY = 64 << 20
REQ_LINE = re.compile(rb"^([A-Z]{3,7}) (\S{1,8192}) HTTP/1\.[01]\r\n")

S = {"asleep": False, "busy": 0, "last": time.monotonic(), "idle_min": float(os.environ.get("LLM_GATE_IDLE_MIN") or 0),
     "sleeps": 0, "wakes": 0, "last_wake_s": None, "denied": 0, "changing": False}
LOCK = asyncio.Lock()


def log(*a):
    print("llm_gate:", *a, file=sys.stderr, flush=True)


def save_state():
    if STATE_FILE:
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(public_state(), f)
        os.replace(tmp, STATE_FILE)


def public_state():
    return {"asleep": S["asleep"], "level": LEVEL, "busy": S["busy"], "idle_min": S["idle_min"],
            "idle_s": round(time.monotonic() - S["last"]), "sleeps": S["sleeps"], "wakes": S["wakes"],
            "last_wake_s": S["last_wake_s"], "denied": S["denied"]}


async def upstream(method, path, body=b"", timeout=900):
    """One small request to vLLM; returns (status, body)."""
    r, w = await asyncio.wait_for(asyncio.open_connection(UP_HOST, UP_PORT), 10)
    try:
        w.write(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(body)}\r\n"
                f"Content-Type: application/json\r\nConnection: close\r\n\r\n".encode() + body)
        await w.drain()
        data = await asyncio.wait_for(r.read(), timeout)
    finally:
        w.close()
    head, _, rest = data.partition(b"\r\n\r\n")
    m = re.match(rb"HTTP/1\.[01] (\d{3})", head)
    return (int(m.group(1)) if m else 0), rest


async def do_sleep():
    async with LOCK:
        if S["asleep"]:
            return True
        st, body = await upstream("POST", f"/sleep?level={LEVEL}")
        if st != 200:
            log("sleep failed", st, body[:200])
            return False
        S["asleep"], S["sleeps"] = True, S["sleeps"] + 1
        log(f"asleep (level {LEVEL})")
        save_state()
        return True


async def do_wake():
    async with LOCK:
        if not S["asleep"]:
            return True
        t0 = time.monotonic()
        st, body = await upstream("POST", "/wake_up")
        if st == 200 and LEVEL == 2:      # level 2 dropped the weights: load them again
            st, body = await upstream("POST", "/collective_rpc",
                                      json.dumps({"method": "reload_weights"}).encode())
        if st != 200:
            log("wake failed", st, body[:200])
            return False
        S["asleep"], S["wakes"] = False, S["wakes"] + 1
        S["last_wake_s"] = round(time.monotonic() - t0, 2)
        log(f"awake in {S['last_wake_s']} s")
        save_state()
        return True


async def read_head(reader):
    head = await reader.readuntil(b"\r\n\r\n")
    if len(head) > MAX_HEAD:
        raise ValueError("header too large")
    return head


def reply(writer, status, obj):
    body = json.dumps(obj).encode()
    reason = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 503: "Service Unavailable"}[status]
    writer.write(f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                 f"Connection: close\r\n\r\n".encode() + body)


async def pipe(src, dst):
    try:
        while True:
            chunk = await src.read(65536)
            if not chunk:
                break
            dst.write(chunk)
            await dst.drain()
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        try:
            dst.write_eof()
        except (OSError, RuntimeError):
            pass


async def public_conn(reader, writer):
    """One connection = one request (Connection: close is forced), so every request is checked."""
    try:
        head = await asyncio.wait_for(read_head(reader), 30)
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
        writer.close()
        return
    m = REQ_LINE.match(head)
    method, target = (m.group(1).decode(), m.group(2).decode("latin-1")) if m else ("", "")
    path = target.split("?", 1)[0]
    if (method, path) not in ALLOW or "\\" in target or "%" in path or "/." in path:
        S["denied"] += 1
        log(f"denied {method} {target[:200]!r}")
        reply(writer, 403, {"error": "path not allowed on this socket"})
        await writer.drain()
        writer.close()
        return
    # exactly ONE request goes upstream: one Content-Length (no chunked bodies), that many body bytes, nothing
    # after it (a pipelined second request - e.g. POST /sleep - must never ride along). Connection: close forced.
    lines = head.split(b"\r\n")[1:-2]
    lens = [ln.split(b":", 1)[1].strip() for ln in lines if ln.lower().startswith(b"content-length:")]
    if any(ln.lower().startswith(b"transfer-encoding:") for ln in lines) or len(lens) > 1 \
            or (lens and not lens[0].isdigit()) or (lens and int(lens[0]) > MAX_BODY):
        S["denied"] += 1
        reply(writer, 400, {"error": "one Content-Length (at most 64 MB) and no Transfer-Encoding, please"})
        await writer.drain()
        writer.close()
        return
    n = int(lens[0]) if lens else 0
    if n and any(ln.lower().startswith(b"expect:") and b"100-continue" in ln.lower() for ln in lines):
        writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        await writer.drain()
    try:
        body = await asyncio.wait_for(reader.readexactly(n), 120) if n else b""
    except (asyncio.TimeoutError, asyncio.IncompleteReadError):
        writer.close()
        return
    keep = [ln for ln in lines if not ln.lower().startswith((b"connection:", b"keep-alive:", b"upgrade:",
                                                             b"proxy-connection:", b"te:", b"expect:"))]
    head = b"\r\n".join([head.split(b"\r\n", 1)[0]] + keep + [b"Connection: close", b"", b""])
    S["busy"] += 1
    S["last"] = time.monotonic()
    try:
        if S["asleep"] and path != "/metrics" and path != "/health":
            if not await do_wake():
                reply(writer, 503, {"error": "the model could not be woken"})
                await writer.drain()
                return
        try:
            ur, uw = await asyncio.wait_for(asyncio.open_connection(UP_HOST, UP_PORT), 10)
        except (OSError, asyncio.TimeoutError):
            reply(writer, 503, {"error": "the model server is not answering (starting?)"})
            await writer.drain()
            return
        uw.write(head + body)
        await uw.drain()
        await pipe(ur, writer)            # the response (streams included); the client side is not read again
        uw.close()
    finally:
        S["busy"] -= 1
        S["last"] = time.monotonic()
        try:
            writer.close()
        except OSError:
            pass


async def control_conn(reader, writer):
    try:
        head = await asyncio.wait_for(read_head(reader), 10)
        m = REQ_LINE.match(head)
        method, target = (m.group(1).decode(), m.group(2).decode("latin-1")) if m else ("", "")
        path, _, query = target.partition("?")
        if (method, path) == ("GET", "/state"):
            reply(writer, 200, public_state())
        elif (method, path) == ("POST", "/sleep"):
            ok = S["busy"] == 0 and await do_sleep()
            reply(writer, 200 if ok else 503, public_state() if ok else {"error": "busy or sleep failed"})
        elif (method, path) == ("POST", "/wake"):
            ok = await do_wake()
            reply(writer, 200 if ok else 503, public_state() if ok else {"error": "wake failed"})
        elif (method, path) == ("POST", "/idle"):
            mm = re.fullmatch(r"minutes=(\d{1,4})", query)
            if not mm:
                reply(writer, 400, {"error": "use /idle?minutes=N"})
            else:
                S["idle_min"] = float(mm.group(1))
                save_state()
                reply(writer, 200, public_state())
        else:
            reply(writer, 404, {"error": "unknown"})
        await writer.drain()
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
        pass
    finally:
        writer.close()


async def idle_watch():
    while True:
        await asyncio.sleep(min(5.0, max(0.2, S["idle_min"] * 15)) if S["idle_min"] else 5.0)
        if S["idle_min"] > 0 and not S["asleep"] and S["busy"] == 0 \
                and time.monotonic() - S["last"] >= S["idle_min"] * 60:
            await do_sleep()


async def main():
    for p in (PUBLIC, CONTROL):
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
    old = os.umask(0o077)
    pub = await asyncio.start_unix_server(public_conn, PUBLIC, limit=MAX_HEAD)
    ctl = await asyncio.start_unix_server(control_conn, CONTROL, limit=MAX_HEAD)
    os.umask(old)
    os.chmod(PUBLIC, 0o600)
    os.chmod(CONTROL, 0o600)
    save_state()
    log(f"public {PUBLIC}, control {CONTROL}, upstream {UP_HOST}:{UP_PORT}, auto-sleep "
        f"{S['idle_min'] or 'off'} min, level {LEVEL}")
    async with pub, ctl:
        await asyncio.gather(pub.serve_forever(), ctl.serve_forever(), idle_watch())


if __name__ == "__main__":
    asyncio.run(main())
