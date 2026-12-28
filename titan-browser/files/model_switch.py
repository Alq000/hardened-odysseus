#!/usr/bin/env python3
"""titan model switcher: one local model on the GPUs at a time (glm53 or qwen4), switched from Odysseus's UI.

    model_switch.py UI_SOCK STATE_DIR

UI side (nginx: /__overlay/model/<op> behind the overlay login check, like the approval gate):
    GET  /state                       current model, phase, ETA, RAM figures, warm-up progress
    POST /switch {"model": "qwen4"}   needs X-Titan-Dial: 1 and an allowed Origin (GATE_ORIGINS), like gate.py
    POST /warm                        (same checks) the user started typing: start the idle-stopped model now
    POST /idle {"minutes": N}         (same checks) auto-idle after N minutes without model work, 0 = never

A switch: stop the running model (or put qwen4 to sleep when the RAM check allows), start the target with its own
launcher (`<bin>/<model> serve`, detached), wait until /v1/models answers on the shared model socket.

Residency: after a switch, the files of the model that is NOT running are read back into the page cache at idle I/O
priority, using only truly free RAM (MemFree - margin), file by file in the order a load reads them. Page cache is
never locked: when a game or anything else needs RAM, the kernel drops it page by page; whatever survives makes the
next start faster. Nothing else is ever evicted by the warm-up (it stops before free RAM runs low).

qwen4 sleep (vLLM level 1: GPUs freed in ~6 s, back in ~1 s, but ~38 GB of host RAM pinned while asleep) is used only
if after the target is up there would still be >= SLEEP_FREE_GB of RAM available; otherwise qwen4 is stopped. With
glm53 as the target this never holds on titan (glm53 ~116 GB + qwen4 asleep ~81 GB > 188 GB), so it stops.

Auto-idle: every POLL_S the running model's /metrics are read (requests running/waiting, prompt+generated token
counters - the same signals as h3img's wait_glm_idle). When nothing has happened for the idle time (and the model
has been up that long), the model is stopped: RAM and VRAM are free, nothing stays pinned. Phase "parked".
Stand-in: while a model is parked, and while the switch starts one, a stand-in listens on the model socket (like
h3img's knock). Its answers: GET /v1/models -> the last real answer (Odysseus's model list stays, nothing wakes);
GET /metrics -> zeros plus titan_model_parked 1; an inference POST -> held, the parked model started, the request
forwarded once the model answers (Odysseus waits up to its read timeout, 300 s, for the response to begin; the
first-token watchdog only starts after that). An automatic start is refused - the request gets a 503 with the
reason - when another program holds the GPUs (a game: > GPU_BUSY_MIB of video memory in use with no model up) or
RAM is short; it never starts a model the user stopped. Anything else -> 403/503. The launchers started by the
switch get MODEL_SWITCH_HOLD=1: their socket bridge binds (unlink-early) only once vLLM answers, replacing the
stand-in, and they leave the stand-in alone when they clean up. Someone else taking the socket (a launcher run by
hand, h3img) ends the stand-in and the parked state.
"""
import ctypes, json, os, signal, socket, socketserver, subprocess, sys, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler

HOME = os.path.expanduser("~")
BIN = os.environ.get("MODEL_SWITCH_BIN", os.path.join(HOME, ".local/bin"))
MODEL_SOCK = os.environ.get("MODEL_SWITCH_MODEL_SOCK", os.path.join(HOME, ".local/share/glm53/sock/glm53.sock"))
ORIGINS = tuple(o for o in os.environ.get("GATE_ORIGINS", "http://127.0.0.1:7001").split(",") if o)
WARM_MARGIN_GB = float(os.environ.get("MODEL_SWITCH_WARM_MARGIN_GB", "12"))   # free RAM the warm-up never touches
SLEEP_FREE_GB = float(os.environ.get("MODEL_SWITCH_SLEEP_FREE_GB", "24"))    # see module doc
GPU_BUSY_MIB = float(os.environ.get("MODEL_SWITCH_GPU_BUSY_MIB", "2048"))      # video memory used = someone else's
START_MARGIN_GB = float(os.environ.get("MODEL_SWITCH_START_MARGIN_GB", "8"))   # RAM left over after an auto start
GPU_MEM_CMD = os.environ.get("MODEL_SWITCH_GPU_MEM_CMD",
                             "nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits")
IDLE_DEFAULT_MIN = float(os.environ.get("MODEL_SWITCH_IDLE_MIN", "0"))
POLL_S = float(os.environ.get("MODEL_SWITCH_POLL_S", "15"))
INFER = {"/v1/chat/completions", "/v1/completions", "/v1/responses", "/v1/embeddings", "/tokenize", "/detokenize"}
MAX_BODY = 64 << 20
READY_TIMEOUT_S = int(os.environ.get("MODEL_SWITCH_READY_TIMEOUT", "1200"))
CHUNK = 64 << 20
# dev Odysseus: simulate (phases and timing only, never calls a launcher - the dev must not touch titan's models)
DRY = os.environ.get("MODEL_SWITCH_DRY") == "1"
DRY_S = {"glm53": float(os.environ.get("MODEL_SWITCH_DRY_GLM53_S", "20")),
         "qwen4": float(os.environ.get("MODEL_SWITCH_DRY_QWEN4_S", "10"))}

# What each model needs and reads. ram_gb = resident host RAM while running (measured 12-24/12-27).
MODELS = {
    "glm53": {"label": "GLM-5.3", "ram_gb": 116, "served": "GLM-5.3-Flash",
              "files": os.environ.get("MODEL_SWITCH_GLM53_FILES", "/models/turboderp/GLM-5.3-Flash-exl3-3.05bpw")},
    "qwen4": {"label": "Qwen4", "ram_gb": 43, "served": "qwen4-35b-a3b", "parked_gb": 38,
              "files": os.environ.get("MODEL_SWITCH_QWEN4_FILES", "/models/Qwen4-35B-A3B-FP8")},
}

LOCK = threading.Lock()
STATE = {"current": None, "phase": "idle", "target": None, "since": time.time(), "error": None, "eta_s": None,
         "warm": {}, "parked": None, "idle_stops": 0, "auto_starts": 0, "last_active": time.time()}
_state_dir = None
_child = None


def meminfo():
    out = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                out[k] = int(v.split()[0]) * 1024
    except OSError:
        pass
    return out


def gb(b):
    return round(b / 2**30, 1)


MODELS_BODY = {"raw": None}      # the last real /v1/models answer (the stand-in repeats it)


def model_up():
    """Name of the model answering on the shared socket (never the stand-in), or None."""
    if STANDIN.owns_path():
        return None
    try:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(3)
        s.connect(MODEL_SOCK)
        s.sendall(b"GET /v1/models HTTP/1.0\r\nHost: x\r\n\r\n")
        data = b""
        while chunk := s.recv(65536):
            data += chunk
        s.close()
        raw = data.split(b"\r\n\r\n", 1)[1]
        body = json.loads(raw or b"{}")
        ids = {m.get("id") for m in body.get("data") or []}
        name = next((k for k, m in MODELS.items() if m["served"] in ids), None)
        if name:
            MODELS_BODY["raw"] = raw
        return name
    except (OSError, ValueError, IndexError):
        return None


def unix_http(path, method, target, body=b"", timeout=5):
    """One request on a unix socket -> (status, body bytes); (0, b"") when nothing answers."""
    try:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(timeout)
        s.connect(path)
        s.sendall(f"{method} {target} HTTP/1.0\r\nHost: x\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
        data = b""
        while chunk := s.recv(65536):
            data += chunk
        s.close()
        head, _, rest = data.partition(b"\r\n\r\n")
        return int(head.split()[1]), rest
    except (OSError, ValueError, IndexError):
        return 0, b""


HOLD_ENV = dict(os.environ, MODEL_SWITCH_HOLD="1")


def run(model, action, timeout=120):
    """The model's launcher. HOLD: it leaves the socket alone (the stand-in owns it) - see the module doc."""
    exe = os.path.join(BIN, model)
    return subprocess.run([exe, action], capture_output=True, text=True, timeout=timeout, env=HOLD_ENV)


def durations():
    try:
        with open(os.path.join(_state_dir, "durations.json")) as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return {}


def remember_duration(model, seconds):
    d = durations()
    d[model] = (d.get(model, [])[-4:] + [round(seconds, 1)])
    tmp = os.path.join(_state_dir, "durations.json.tmp")
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, os.path.join(_state_dir, "durations.json"))


# First estimates until this machine has its own timings (start = launcher until the model answers; measured
# 2026-12-27/28: glm53 ~157 s normal load, qwen4 ~63 s engine + process start). Replaced by the median of the last 5
# real starts as soon as there is one. Stopping the previous model: ~15 s until it has its own history.
DEFAULT_START_S = {"glm53": 160.0, "qwen4": 75.0}
DEFAULT_STOP_S = 15.0


def eta(model):
    """Expected start time in s: median of the last measured starts, else the first estimate."""
    d = sorted(durations().get(model, []))
    return d[len(d) // 2] if d else DEFAULT_START_S.get(model)


def stop_eta(model):
    d = sorted(durations().get("stop:" + str(model), []))
    return d[len(d) // 2] if d else DEFAULT_STOP_S


def can_sleep_qwen4(target):
    """qwen4 may sleep only if, with the target running, SLEEP_FREE_GB of RAM would still be available."""
    avail = meminfo().get("MemAvailable", 0)
    need = MODELS[target]["ram_gb"] * 2**30 + MODELS["qwen4"]["parked_gb"] * 2**30
    return avail - need >= SLEEP_FREE_GB * 2**30


def set_phase(phase, **kw):
    with LOCK:
        STATE.update(phase=phase, since=time.time(), **kw)


def dry_switch(target):
    cur = STATE["current"]
    total = DRY_S[target] + (2 if cur else 0)
    set_phase("stopping" if cur else "starting", target=target, error=None, eta_s=total,
              switch_since=time.time(), switch_eta_s=total)
    time.sleep(2 if cur else 0)
    set_phase("starting", target=target, eta_s=DRY_S[target])
    time.sleep(DRY_S[target])
    set_phase("ready", current=target, target=None, eta_s=None)


def switch(target):
    global _child
    if DRY:
        return dry_switch(target)
    cur = model_up() or STATE["current"]
    # while stopping, the countdown covers the whole switch (stop + start), so it doesn't jump back up at the handover
    start_est = eta(target)
    total = (stop_eta(cur) + start_est) if cur and start_est is not None else start_est
    set_phase("stopping" if cur else "starting", target=target, error=None, eta_s=total,
              switch_since=time.time(), switch_eta_s=total)
    try:
        t_stop = time.time()
        if cur and cur != target:
            # sleep is a vLLM dev endpoint: only the launcher may call it (llm_gate); here: stop unless it fits
            STANDIN.start(takeover=True)      # requests from here on wait for the target instead of failing
            if cur == "qwen4" and can_sleep_qwen4(target) and os.path.exists(os.path.join(BIN, "qwen4")):
                r = run("qwen4", "sleep")
                if r.returncode != 0:
                    run("qwen4", "stop")
            else:
                run(cur, "stop")
            remember_duration("stop:" + cur, time.time() - t_stop)
        if _child is not None and _child.poll() is None and cur != target:
            _child.terminate()
        STANDIN.start()       # requests wait while the target loads; its socket bridge replaces the stand-in when ready
        set_phase("starting", target=target, eta_s=eta(target))
        t0 = time.time()
        log = open(os.path.join(_state_dir, f"{target}.log"), "ab")
        _child = subprocess.Popen([os.path.join(BIN, target), "serve"], stdout=log, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, start_new_session=True, env=HOLD_ENV)
        while time.time() - t0 < READY_TIMEOUT_S:
            if model_up() == target:
                remember_duration(target, time.time() - t0)
                set_phase("ready", current=target, target=None, eta_s=None, parked=None)
                threading.Thread(target=warm_others, args=(target,), daemon=True).start()
                return
            if _child.poll() is not None:
                raise RuntimeError(f"{target} exited (code {_child.returncode}) - see {target}.log")
            time.sleep(1)
        raise RuntimeError(f"{target} not ready after {READY_TIMEOUT_S} s")
    except Exception as e:  # noqa: BLE001
        STANDIN.stop(unlink=True)
        set_phase("failed", current=model_up(), error=str(e)[:300], parked=None)


# ---------------------------------------------------------------- auto-idle

def gpu_used_mib():
    """Video memory in use on all GPUs (MiB), or None when it can't be read."""
    try:
        out = subprocess.run(GPU_MEM_CMD.split(), capture_output=True, text=True, timeout=10)
        vals = [float(x) for x in out.stdout.split()]
        return sum(vals) if out.returncode == 0 and vals else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def start_blocker(target):
    """Why an automatic start of target must not happen now (None = fine). Only asked while no model is up."""
    used = gpu_used_mib()
    if used is not None and used > GPU_BUSY_MIB:
        return (f"another program is using the GPUs ({used / 1024:.1f} GiB of video memory, a game?). "
                f"Start {MODELS[target]['label']} with the model switch when you're done")
    avail = meminfo().get("MemAvailable", 0)
    need = (MODELS[target]["ram_gb"] + START_MARGIN_GB) * 2**30
    if avail < need:
        return (f"only {gb(avail)} GB of RAM available, {MODELS[target]['label']} needs ~{gb(need)} GB. "
                f"Close something or start it with the model switch")
    return None


def claim_start(target):
    """Start the parked target in the background unless a switch already runs. True = this call started it."""
    with LOCK:
        if STATE["phase"] in ("stopping", "starting"):
            return False
        STATE.update(phase="starting", target=target, error=None, eta_s=eta(target), since=time.time(),
                     switch_since=time.time(), switch_eta_s=eta(target),
                     auto_starts=STATE["auto_starts"] + 1)
    threading.Thread(target=switch, args=(target,), daemon=True).start()
    return True


def ensure():
    """A request waits at the stand-in: (200, model) once a model serves, else (503, reason). See the module doc."""
    t0 = time.time()
    while time.time() - t0 < READY_TIMEOUT_S + 60:
        with LOCK:
            phase, parked, err = STATE["phase"], STATE["parked"], STATE["error"]
        if phase in ("stopping", "starting"):
            time.sleep(0.5)
            continue
        up = model_up()
        if up:
            return 200, up
        if phase == "failed":
            return 503, err or "the model failed to start"
        if not parked:
            return 503, "no local model is running (choose one with the model switch)"
        why = start_blocker(parked)
        if why:
            return 503, why
        claim_start(parked)
        time.sleep(0.2)
    return 503, "timed out waiting for the model"


def park(cur):
    """Idle: stop the model, keep its name, put the stand-in on its socket."""
    global _child
    set_phase("stopping", target=None, error=None, eta_s=None)
    held = True
    if not DRY:
        held = STANDIN.start(takeover=True)
        run(cur, "stop")
        if _child is not None and _child.poll() is None:
            _child.terminate()
    with LOCK:
        STATE.update(phase="parked" if held else "idle", current=None, parked=cur if held else None,
                     since=time.time(), idle_stops=STATE["idle_stops"] + 1)


def idle_minutes():
    try:
        with open(os.path.join(_state_dir, "settings.json")) as f:
            return float(json.load(f)["idle_min"])
    except (OSError, ValueError, KeyError, TypeError):
        return IDLE_DEFAULT_MIN


def set_idle_minutes(m):
    tmp = os.path.join(_state_dir, "settings.json.tmp")
    with open(tmp, "w") as f:
        json.dump({"idle_min": m}, f)
    os.replace(tmp, os.path.join(_state_dir, "settings.json"))


def activity(text):
    """(requests running + waiting, prompt + generated tokens so far) from vLLM's /metrics text."""
    busy = tokens = 0.0
    for line in text.splitlines():
        if line.startswith(("vllm:num_requests_running", "vllm:num_requests_waiting")):
            busy += float(line.rsplit(None, 1)[-1])
        elif line.startswith(("vllm:prompt_tokens_total", "vllm:generation_tokens_total")):
            tokens += float(line.rsplit(None, 1)[-1])
    return busy, tokens


def idle_watch():
    prev = None
    while True:
        time.sleep(POLL_S)
        try:
            with LOCK:
                phase, since = STATE["phase"], STATE["since"]
            cur = STATE["current"] if DRY else model_up()
            if phase not in ("ready", "idle") or not cur:
                prev = None
                continue
            now = time.time()
            if not DRY:
                st, body = unix_http(MODEL_SOCK, "GET", "/metrics")
                if st != 200:
                    STATE["last_active"], prev = now, None      # can't tell: count it as busy
                    continue
                busy, tokens = activity(body.decode("utf-8", "replace"))
                if busy or (prev is not None and tokens != prev):
                    STATE["last_active"] = now
                prev = tokens
            mins = idle_minutes()
            if mins and now - max(STATE["last_active"], since) >= mins * 60:
                park(cur)
                prev = None
        except Exception as e:  # noqa: BLE001 - the watcher must keep running
            print(f"model_switch: idle watch: {e}", file=sys.stderr, flush=True)


class Standin:
    """Listens on the model socket while the model is parked or being started by the switch (see module doc)."""

    def __init__(self):
        self.sock = self.ino = None
        self.lock = threading.Lock()

    def owns_path(self):
        try:
            return self.ino is not None and os.stat(MODEL_SOCK).st_ino == self.ino
        except OSError:
            return False

    def start(self, takeover=False):
        """Bind the stand-in. takeover=True: our own model still serves there and is about to be stopped - the
        stand-in replaces its socket atomically (rename), so no request finds the socket missing in between."""
        if DRY:
            return False
        with self.lock:
            if self.sock is not None:
                return True
            if not takeover and os.path.exists(MODEL_SOCK) and unix_http(MODEL_SOCK, "GET", "/v1/models", timeout=2)[0]:
                return False                          # someone else answers there (a model, h3img's knock)
            tmp = MODEL_SOCK + ".standin"
            if os.path.exists(tmp):
                os.unlink(tmp)
            s = socket.socket(socket.AF_UNIX)
            old = os.umask(0o177)
            try:
                s.bind(tmp)
            finally:
                os.umask(old)
            s.listen(64)
            s.settimeout(0.5)
            os.replace(tmp, MODEL_SOCK)
            self.sock, self.ino = s, os.stat(MODEL_SOCK).st_ino
        threading.Thread(target=self.loop, args=(s,), daemon=True).start()
        return True

    def stop(self, unlink=False):
        with self.lock:
            s, self.sock = self.sock, None
            if unlink and self.owns_path():
                os.unlink(MODEL_SOCK)
            self.ino = None
        if s is not None:
            s.close()

    def loop(self, s):
        while self.sock is s:
            if not self.owns_path():                  # replaced by the model's bridge, or someone took/removed it
                self.stop()
                with LOCK:
                    if STATE["phase"] == "parked":
                        STATE.update(phase="idle", parked=None, since=time.time())
                return
            try:
                c, _ = s.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self.handle, args=(c,), daemon=True).start()

    @staticmethod
    def reply(c, code, body, ctype="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        reason = {200: "OK", 400: "Bad Request", 403: "Forbidden", 503: "Service Unavailable"}[code]
        c.sendall(f"HTTP/1.1 {code} {reason}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                  f"Connection: close\r\n\r\n".encode() + body)

    def handle(self, c):
        try:
            c.settimeout(30)
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = c.recv(65536)
                if not chunk or len(data) > 65536:
                    return
                data += chunk
            head, _, body = data.partition(b"\r\n\r\n")
            lines = head.split(b"\r\n")
            parts = lines[0].decode("latin-1").split(" ")
            if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
                return self.reply(c, 400, {"error": "bad request"})
            method, target = parts[0], parts[1]
            path = target.split("?", 1)[0]
            if method == "GET" and path == "/v1/models":
                raw = MODELS_BODY["raw"]
                return self.reply(c, 200, raw) if raw else self.reply(c, 503, {"error": "no local model is running"})
            if method == "GET" and path == "/metrics":
                return self.reply(c, 200, b"vllm:num_requests_running 0\nvllm:num_requests_waiting 0\n"
                                          b"vllm:prompt_tokens_total 0\nvllm:generation_tokens_total 0\n"
                                          b"titan_model_parked 1\n", "text/plain")
            if method != "POST" or path not in INFER or "%" in path or "\\" in target:
                return self.reply(c, 403 if method == "POST" else 503, {"error": "the local model is stopped"})
            hdr = lines[1:]
            lens = [h.split(b":", 1)[1].strip() for h in hdr if h.lower().startswith(b"content-length:")]
            if any(h.lower().startswith(b"transfer-encoding:") for h in hdr) or len(lens) != 1 \
                    or not lens[0].isdigit() or int(lens[0]) > MAX_BODY:
                return self.reply(c, 400, {"error": "one Content-Length (at most 64 MB), no Transfer-Encoding"})
            n = int(lens[0])
            while len(body) < n:
                chunk = c.recv(min(1 << 20, n - len(body)))
                if not chunk:
                    return
                body += chunk
            body = body[:n]                            # nothing pipelined after it rides along
            c.settimeout(None)
            code, why = ensure()
            if code != 200:
                return self.reply(c, 503, {"error": f"the local model is not running: {why}"})
            keep = [h for h in hdr if not h.lower().startswith((b"connection:", b"keep-alive:", b"expect:", b"te:",
                                                                b"upgrade:", b"proxy-connection:"))]
            up = socket.socket(socket.AF_UNIX)
            up.connect(MODEL_SOCK)
            try:
                up.sendall(b"\r\n".join([lines[0]] + keep + [b"Connection: close", b"", b""]) + body)
                while chunk := up.recv(65536):
                    c.sendall(chunk)                   # the client hanging up ends this; closing `up` aborts upstream
            finally:
                up.close()
        except OSError:
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass


STANDIN = Standin()


def _idle_io():
    """This thread's I/O at idle priority (ioprio_set, IOPRIO_CLASS_IDLE), so the warm-up never slows other reads."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall(251, 1, 0, (3 << 13) | 0)      # SYS_ioprio_set (x86_64), IOPRIO_WHO_PROCESS, self (thread)
    except Exception:  # noqa: BLE001
        pass


def files_in_load_order(root):
    out = []
    for dp, _, fs in os.walk(root):
        for fn in fs:
            if fn.endswith((".safetensors", ".bin")):
                out.append(os.path.join(dp, fn))
    return sorted(out)


def warm_others(running):
    """Read the files of the models that are not running into the page cache, only into free RAM."""
    _idle_io()
    for name, m in MODELS.items():
        if name == running:
            continue
        done = total = 0
        files = [p for root in m["files"].split(":") if os.path.isdir(root) for p in files_in_load_order(root)]
        total = sum(os.path.getsize(p) for p in files)
        stopped = None
        for p in files:
            try:
                with open(p, "rb", buffering=0) as f:
                    while True:
                        if meminfo().get("MemFree", 0) - CHUNK < WARM_MARGIN_GB * 2**30:
                            stopped = "free RAM below the margin"
                            break
                        if model_up() != running or STATE["phase"] != "ready":
                            stopped = "a switch started"
                            break
                        b = f.read(CHUNK)
                        if not b:
                            break
                        done += len(b)
            except OSError:
                continue
            with LOCK:
                STATE["warm"][name] = {"read_gb": gb(done), "total_gb": gb(total), "stopped": stopped}
            if stopped:
                break
        with LOCK:
            STATE["warm"][name] = {"read_gb": gb(done), "total_gb": gb(total), "stopped": stopped}


def state():
    mi = meminfo()
    with LOCK:
        s = dict(STATE)
    if not DRY:
        s["current"] = s["current"] if s["phase"] in ("stopping", "starting") else (model_up() or s["current"])
    s["simulated"] = DRY
    s["models"] = {k: {"label": v["label"], "served": v["served"], "eta_s": eta(k)} for k, v in MODELS.items()}
    s["ram"] = {"total_gb": gb(mi.get("MemTotal", 0)), "available_gb": gb(mi.get("MemAvailable", 0)),
                "free_gb": gb(mi.get("MemFree", 0)), "page_cache_gb": gb(mi.get("Cached", 0))}
    s["elapsed_s"] = round(time.time() - s["since"], 1)
    # the whole switch (stop + start) for one continuous countdown; only while a switch runs
    busy = s["phase"] in ("stopping", "starting") and s.get("switch_since")
    s["switch_elapsed_s"] = round(time.time() - s["switch_since"], 1) if busy else None
    s.pop("switch_since", None)
    if not busy:
        s["switch_eta_s"] = None
    up = s["phase"] in ("ready", "idle") and s["current"]
    s["auto_idle"] = {"minutes": idle_minutes(),
                      "quiet_s": round(time.time() - max(s["last_active"], s["since"])) if up else None}
    del s["last_active"]
    return s


class Ui(BaseHTTPRequestHandler):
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

    def do_GET(self):
        if urllib.parse.urlsplit(self.path).path == "/state":
            return self.reply(200, state())
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.headers.get("X-Titan-Dial") != "1" or self.headers.get("Origin") not in (None, *ORIGINS):
            return self.reply(403, {"error": "forbidden"})
        if self.path not in ("/switch", "/warm", "/idle"):
            return self.reply(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
        except ValueError:
            return self.reply(400, {"error": "bad json"})
        if self.path == "/warm":
            with LOCK:
                parked = STATE["parked"] if STATE["phase"] == "parked" else None
            if not parked:
                return self.reply(200, {"ok": True, "nothing_to_do": True, "state": state()})
            why = None if DRY else start_blocker(parked)
            if why:
                return self.reply(503, {"error": why, "state": state()})
            claim_start(parked)
            return self.reply(202, {"ok": True, "state": state()})
        if self.path == "/idle":
            m = body.get("minutes") if isinstance(body, dict) else None
            if not isinstance(m, int) or isinstance(m, bool) or not 0 <= m <= 1440:
                return self.reply(400, {"error": "minutes must be a whole number 0..1440"})
            set_idle_minutes(m)
            return self.reply(200, {"ok": True, "state": state()})
        target = str(body.get("model") or "")
        if target not in MODELS:
            return self.reply(400, {"error": f"model must be one of {', '.join(MODELS)}"})
        with LOCK:
            busy = STATE["phase"] in ("stopping", "starting")
        if busy:
            return self.reply(409, {"error": "a switch is already running", "state": state()})
        if (STATE["current"] if DRY else model_up()) == target:
            return self.reply(200, {"ok": True, "already": True, "state": state()})
        set_phase("starting", target=target, error=None, eta_s=eta(target), switch_since=time.time(),
                  switch_eta_s=eta(target))
        threading.Thread(target=switch, args=(target,), daemon=True).start()
        return self.reply(202, {"ok": True, "state": state()})

    def do_OPTIONS(self):
        self.reply(405, {"error": "no"})


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def main():
    global _state_dir
    ui, _state_dir = sys.argv[1], sys.argv[2]
    os.makedirs(_state_dir, exist_ok=True)
    STATE["current"] = os.environ.get("MODEL_SWITCH_DRY_START", "glm53") if DRY else model_up()
    if os.path.exists(ui):
        os.unlink(ui)
    old = os.umask(0o177)
    srv = Server(ui, Ui)
    os.umask(old)
    def bye(*_):
        STANDIN.stop(unlink=True)       # no dead socket left behind (others read "socket there" as "model running")
        os._exit(0)
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    threading.Thread(target=idle_watch, daemon=True).start()
    print(f"model_switch: UI on {ui}, current model {STATE['current'] or 'none'}, auto-idle "
          f"{idle_minutes() or 'off'} min", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
