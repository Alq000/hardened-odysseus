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
Auto-sleep:  after IDLE minutes without requests (GETs - status polls - don't count) (and none open - streams count until they end) the gate puts vLLM
             to sleep (LEVEL 1 or 2). A request that arrives while asleep wakes it first (level 2 also reloads the
             weights) and is then forwarded; the caller just sees a slower first token.
Cache watch: every LLM_GATE_CACHE_CHECK_MIN minutes (0 = off), when no request has been open for a minute, the gate
             replays the latest chat request (kept in memory only, never written anywhere) twice as a 16-token,
             temperature-0 probe: once normally (prefix cache used) and once with a random cache_salt (cache bypassed).
             On a mismatch it repeats both; if the bypassed answers agree with each other and the cached ones don't,
             the prefix cache is bad (seen on glm53: cached requests return empty/garbage output until a restart).
             The gate then drops the cache (POST /reset_prefix_cache), and if that doesn't help, sleeps and wakes
             vLLM (level 1 drops the KV cache); if it is still bad, /state says cache_bad and every chat request
             gets a 503 that says so, instead of a silently wrong answer. Control: POST /cache-check runs one now.
Env: LLM_GATE_IDLE_MIN (0 = off, default 0), LLM_GATE_LEVEL (1|2, default 1), LLM_GATE_STATE (file, optional),
     LLM_GATE_CACHE_CHECK_MIN (0 = off, default 0), LLM_GATE_SLEEP_MIN_FREE_MIB (default 2048),
     LLM_GATE_GPU_MEM_CMD (default: nvidia-smi used-memory query; "" = don't verify).
Sleep is verified: vLLM started without --enable-sleep-mode answers /sleep with 200 and frees nothing (measured on
glm53 as titan starts it; qwen4's launcher lacks the flag too). If GPU memory doesn't drop by at least SLEEP_MIN_FREE_MIB, the gate wakes it
again, says so in /state (sleep_broken) and the log, and turns auto-sleep off instead of pretending to free the GPUs.
"""
import asyncio
import json
import os
import re
import shlex
import sys
import time

PUBLIC, CONTROL = sys.argv[1], sys.argv[2]
UP_HOST, UP_PORT = (sys.argv[3] if len(sys.argv) > 3 else "127.0.0.1:8000").rsplit(":", 1)
UP_PORT = int(UP_PORT)
LEVEL = 2 if os.environ.get("LLM_GATE_LEVEL") == "2" else 1
STATE_FILE = os.environ.get("LLM_GATE_STATE", "")
MIN_FREE_MIB = float(os.environ.get("LLM_GATE_SLEEP_MIN_FREE_MIB") or 2048)
GPU_MEM_CMD = os.environ.get("LLM_GATE_GPU_MEM_CMD",
                             "nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits")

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
     "sleeps": 0, "wakes": 0, "last_wake_s": None, "denied": 0, "changing": False,
     "cache_min": float(os.environ.get("LLM_GATE_CACHE_CHECK_MIN") or 0), "cache_checks": 0, "cache_mismatches": 0,
     "cache_repairs": [], "cache_bad": False, "last_check": None, "last_req": None, "checked_since_req": True,
     "client_gone": 0, "sleep_broken": None}
LOCK = asyncio.Lock()
POLL_S = float(os.environ.get("LLM_GATE_CACHE_POLL_S") or 30)   # tests shorten it
IDLE_BEFORE_CHECK_S = float(os.environ.get("LLM_GATE_CACHE_IDLE_S") or 60)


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
            "last_wake_s": S["last_wake_s"], "denied": S["denied"], "cache_check_min": S["cache_min"],
            "cache_checks": S["cache_checks"], "cache_mismatches": S["cache_mismatches"],
            "cache_repairs": S["cache_repairs"][-5:], "cache_bad": S["cache_bad"], "last_check": S["last_check"],
            "client_gone": S["client_gone"], "sleep_broken": S["sleep_broken"]}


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


async def gpu_used_mib():
    """Total GPU memory in use (MiB), or None when it can't be read (no nvidia-smi, odd output)."""
    if not GPU_MEM_CMD:
        return None
    try:
        p = await asyncio.create_subprocess_exec(*shlex.split(GPU_MEM_CMD), stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(p.communicate(), 10)
        vals = [float(x) for x in out.decode().split()]
        return sum(vals) if p.returncode == 0 and vals else None
    except Exception:  # noqa: BLE001 - unverifiable, not fatal
        return None


async def do_sleep():
    async with LOCK:
        if S["asleep"]:
            return True
        if S["sleep_broken"]:
            return False
        before = await gpu_used_mib()
        st, body = await upstream("POST", f"/sleep?level={LEVEL}")
        if st != 200:
            log("sleep failed", st, body[:200])
            return False
        after = await gpu_used_mib() if before is not None else None
        if before is None or after is None:
            log("sleep: GPU memory can't be read, not verified")
        elif before - after < MIN_FREE_MIB:
            S["sleep_broken"] = (f"sleep freed {before - after:.0f} MiB (need {MIN_FREE_MIB:.0f}): is the server "
                                 f"started with --enable-sleep-mode? auto-sleep is off")
            S["idle_min"] = 0
            await upstream("POST", "/wake_up")
            log(S["sleep_broken"])
            save_state()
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


PROBE_TOKENS = 48
MIN_OVERLAP = 0.25   # word-set Jaccard between two probe answers that count as "the same answer"


def _probe_body(salt=None):
    """The latest chat request cut to its leading system messages + first user message: that is the long shared
    prefix (system prompt, tool schemas) the prompt cache serves to every request, and it keeps the probe short."""
    b = json.loads(S["last_req"])
    msgs, head = b.get("messages") or [], []
    for m in msgs:
        head.append(m)
        if isinstance(m, dict) and m.get("role") == "user":
            break
    b["messages"] = head
    for k in ("stream", "stream_options", "logprobs", "top_logprobs", "n", "max_completion_tokens", "cache_salt"):
        b.pop(k, None)
    b.update({"max_tokens": PROBE_TOKENS, "temperature": 0, "seed": 0})
    if salt:
        b["cache_salt"] = salt
    return json.dumps(b).encode()


async def _probe(salt=None):
    st, body = await upstream("POST", "/v1/chat/completions", _probe_body(salt), timeout=300)
    if st != 200:
        raise RuntimeError(f"probe HTTP {st}")
    m = json.loads(body)["choices"][0]["message"]
    calls = [c["function"]["name"] for c in m.get("tool_calls") or []]
    text = " ".join([m.get("reasoning_content") or m.get("reasoning") or "", m.get("content") or ""])
    return (frozenset(re.findall(r"[a-z0-9]+(?:[-.][a-z0-9]+)*", text.lower())), tuple(calls))


def _same(a, b):
    """Same answer = same tool calls and real word overlap. Even at temperature 0 a cached and a cache-bypassed
    request differ in wording (other batch shapes, other float rounding; measured on qwen4 2xGPU 12-24: the two
    sides systematically preferred different openings); a corrupted cache answered a different question
    ("your message came through empty" instead of a tool call), which shares almost no words."""
    if a[1] != b[1]:
        return False
    if not a[0] and not b[0]:
        return True
    return bool(a[0] and b[0]) and len(a[0] & b[0]) / len(a[0] | b[0]) >= MIN_OVERLAP


async def _cache_ok():
    """True = healthy, False = corrupted (bypassed answers agree with each other, cached ones don't)."""
    S["cache_checks"] += 1
    c1, s1 = await _probe(), await _probe(os.urandom(8).hex())
    if _same(c1, s1):
        return True
    c2, s2 = await _probe(), await _probe(os.urandom(8).hex())
    if _same(s1, s2) and not any(_same(c, s) for c in (c1, c2) for s in (s1, s2)):
        return False
    return True                  # nondeterministic wobble, not the cache


async def cache_check():
    """One check + repair. Returns the verdict string."""
    if not S["last_req"] or S["asleep"]:
        return "skipped"
    S["last_check"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    S["checked_since_req"] = True
    if await _cache_ok():
        S["cache_bad"] = False
        save_state()
        return "healthy"
    S["cache_mismatches"] += 1
    log("prompt cache gives different answers than a cache-bypassed request: repairing")
    # vLLM refuses the reset while any request holds blocks but still answers 200 (measured 12-24): reset only when
    # no chat request is running, and verify; a few tries before the heavier sleep/wake.
    for _ in range(3):
        for _ in range(240):
            if S["busy"] == 0:
                break
            await asyncio.sleep(0.5)
        st, _ = await upstream("POST", "/reset_prefix_cache")
        if st == 200 and await _cache_ok():
            S["cache_repairs"].append({"at": S["last_check"], "fix": "reset_prefix_cache"})
            log("repaired by reset_prefix_cache")
            save_state()
            return "repaired: reset_prefix_cache"
        if st != 200:
            break
    if await do_sleep() and await do_wake() and await _cache_ok():
        S["cache_repairs"].append({"at": S["last_check"], "fix": "sleep+wake"})
        log("repaired by sleep + wake")
        save_state()
        return "repaired: sleep+wake"
    S["cache_bad"] = True
    S["cache_repairs"].append({"at": S["last_check"], "fix": None})
    log("prompt cache still corrupted after reset and sleep/wake: refusing chat requests until restart")
    save_state()
    return "corrupted"


async def cache_watch():
    while True:
        await asyncio.sleep(POLL_S)
        if not S["cache_min"] or S["busy"] or S["asleep"] or S["checked_since_req"] \
                or time.monotonic() - S["last"] < IDLE_BEFORE_CHECK_S:
            continue
        if S["last_check"] and time.time() - time.mktime(time.strptime(S["last_check"], "%Y-%m-%dT%H:%M:%S")) \
                < S["cache_min"] * 60:
            continue
        try:
            await cache_check()
        except Exception as e:      # noqa: BLE001 - a failed probe must never take the gate down
            log("cache check failed:", e)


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
    if path == "/v1/chat/completions" and body:
        S["last_req"], S["checked_since_req"] = body, False       # the cache probe replays it (memory only)
        if S["cache_bad"]:
            reply(writer, 503, {"error": "the model server's prompt cache is corrupted and could not be repaired; "
                                         "restart the model (its answers would be wrong)"})
            await writer.drain()
            writer.close()
            return
    S["busy"] += 1
    if method != "GET":
        S["last"] = time.monotonic()       # status polls (/metrics, /v1/models every few s) are not activity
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
        try:
            uw.write(head + body)
            await uw.drain()
            # The response (streams included). Meanwhile watch the client: when it hangs up (e.g. Odysseus's 30-60 s
            # timeouts on background calls), close the upstream connection so vLLM aborts the request instead of
            # computing an answer nobody reads while every later request queues behind it (measured 12-24).
            pump = asyncio.ensure_future(pipe(ur, writer))
            watch = asyncio.ensure_future(reader.read(1))
            try:
                while True:
                    done, _ = await asyncio.wait({pump, watch}, return_when=asyncio.FIRST_COMPLETED)
                    if pump in done:
                        break
                    try:
                        gone = watch.result() == b""
                    except (ConnectionError, OSError):
                        gone = True
                    if gone:
                        S["client_gone"] = S.get("client_gone", 0) + 1
                        log(f"client hung up before the answer was complete: aborting {path} upstream")
                        break
                    watch = asyncio.ensure_future(reader.read(1))    # stray bytes from the client: keep watching
            finally:
                for t in (pump, watch):
                    if not t.done():
                        t.cancel()
        finally:
            uw.close()                    # closing the upstream connection is what makes vLLM abort the request
    finally:
        S["busy"] -= 1
        if method != "GET":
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
        elif (method, path) == ("POST", "/cache-check"):
            try:
                verdict = await cache_check()
                reply(writer, 200, {"verdict": verdict, **public_state()})
            except Exception as e:  # noqa: BLE001
                reply(writer, 503, {"error": f"check failed: {e}"})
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
        await asyncio.gather(pub.serve_forever(), ctl.serve_forever(), idle_watch(), cache_watch())


if __name__ == "__main__":
    asyncio.run(main())
