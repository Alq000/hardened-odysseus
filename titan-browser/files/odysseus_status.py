#!/usr/bin/env python3
"""odysseus_status.py - titan's status export: one small JSON file (and a change stream) describing Odysseus,
the local models, the approval gate, h3img and the GPUs, for polybar modules, dashboards or your own scripts.

  odysseus_status.py [OUTDIR]          (default $XDG_RUNTIME_DIR/odysseus, else /tmp/odysseus-$UID)

Writes OUTDIR/status.json atomically, only when something changed (values are rounded so that noise does not
cause rewrites), and serves OUTDIR/status.sock: connect and read newline-delimited JSON - the current status at
once, then one line per change (no polling needed). Both are readable only by you (folder mode 0700).
OUTDIR/status.schema.md documents every field. Example:  jq -r .summary "$XDG_RUNTIME_DIR/odysseus/status.json"

Sources (all local; nothing is sent anywhere):
  * the local-model slot (glm53 or qwen4) through its socket: GET /v1/models, /metrics (vLLM counters)
  * Maya's socket (exists / answers), h3img's socket and job queue folder
  * Odysseus: /api/health on its published port, plus the chat states Odysseus itself writes to
    STATUS_IN/odysseus.json (titan patch 32; mounted into the app container at /titan-status)
  * titan's gate: GET /pending on its overlay socket
  * GPUs through NVML (libnvidia-ml.so.1, ctypes) - no nvidia-smi processes
Cost: a few socket reads per second at most; model metrics every 1 s while busy/starting, every 3 s when idle;
GPUs every 2 s; Odysseus health every 5 s. Standard library only.
"""
import ctypes
import glob
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.request

HOME = os.path.expanduser("~")
E = os.environ.get
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(E("XDG_RUNTIME_DIR") or f"/tmp/odysseus-{os.getuid()}",
                                                          "odysseus")
MODEL_SOCK = E("STATUS_MODEL_SOCK", os.path.join(HOME, ".local/share/glm53/sock/glm53.sock"))
MODEL_SLOT_STATE = E("STATUS_MODEL_STATE", os.path.join(HOME, ".local/share/glm53/state"))
MAYA_SOCK = E("STATUS_MAYA_SOCK", os.path.join(HOME, ".local/share/maya-sock/maya.sock"))
H3IMG_SOCK = E("STATUS_H3IMG_SOCK", os.path.join(HOME, ".local/share/h3img/sock/h3img.sock"))
H3IMG_QUEUE = E("STATUS_H3IMG_QUEUE", os.path.join(HOME, ".local/share/h3img/queue"))
H3IMG_PROGRESS = E("STATUS_H3IMG_PROGRESS", os.path.join(HOME, ".local/share/h3img/progress.json"))
BROWSER_SOCK = E("STATUS_BROWSER_SOCK", os.path.join(HOME, ".local/share/odysseus-browser/sock/view.sock"))
GATE_SOCK = E("STATUS_GATE_SOCK", "")                      # the launcher passes its overlay gate socket
APP_URL = E("STATUS_APP_URL", "http://127.0.0.1:7011")      # Odysseus's own port (the pod's published port)
STATUS_IN = E("STATUS_IN", os.path.join(HOME, ".local/share/odysseus-status"))
TITLES = E("STATUS_TITLES", "1") != "0"                     # 0: never put chat titles into the status
NVML_LIB = E("STATUS_NVML", "libnvidia-ml.so.1")
VERSION = 1


# ------------------------------------------------------------------ small helpers

def unix_get(path, url, timeout=2.0):
    """GET over a unix socket; returns (status, body bytes) or raises OSError."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path)
        s.sendall(f"GET {url} HTTP/1.0\r\nHost: x\r\n\r\n".encode())
        buf = b""
        while len(buf) < 4 << 20:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    finally:
        s.close()
    head, _, body = buf.partition(b"\r\n\r\n")
    m = re.match(rb"HTTP/\d\.\d (\d+)", head)
    if not m:
        raise OSError("no HTTP reply")
    return int(m.group(1)), body


def metrics(text):
    """Prometheus text -> {name: summed value} (labels summed)."""
    out = {}
    for ln in text.splitlines():
        if not ln or ln[0] == "#":
            continue
        m = re.match(r"([A-Za-z_:][A-Za-z0-9_:]*)(?:\{[^}]*\})?\s+([-+0-9.eEinfNa]+)", ln)
        if m:
            try:
                out[m.group(1)] = out.get(m.group(1), 0.0) + float(m.group(2))
            except ValueError:
                pass
    return out


def rnd(x, step=1):
    return None if x is None else (round(x / step) * step if step != 1 else round(x))


def read_json(path, max_bytes=1 << 20):
    try:
        with open(path, "rb") as f:
            return json.loads(f.read(max_bytes))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ sources

class Model:
    """The local-model slot (one vLLM server behind glm53.sock: glm53 or qwen4)."""

    def __init__(self, sock):
        self.sock, self.prev, self.name, self.ctx = sock, None, None, None

    def poll(self):
        if not os.path.exists(self.sock):
            self.prev = self.name = None
            return {"state": "stopped"}
        try:
            st, body = unix_get(self.sock, "/v1/models")
            if st != 200:
                raise OSError(st)
            d = json.loads(body).get("data") or [{}]
            self.name, self.ctx = d[0].get("id"), d[0].get("max_model_len")
            st, body = unix_get(self.sock, "/metrics")
            m = metrics(body.decode("utf-8", "replace")) if st == 200 else {}
        except (OSError, ValueError):
            # the socket's bridge runs but the server behind it doesn't answer yet: loading weights/compiling
            self.prev = None
            return {"state": "starting", "name": self.name}
        if m.get("titan_model_parked"):
            # model_switch's stand-in: the model was stopped after idle and starts again on the next request
            self.prev = None
            return {"state": "parked", "name": self.name}
        now = time.monotonic()
        gen, prm = m.get("vllm:generation_tokens_total"), m.get("vllm:prompt_tokens_total")
        gen_tps = prm_tps = None
        if self.prev and gen is not None and now > self.prev[0]:
            dt = now - self.prev[0]
            gen_tps = max(0.0, (gen - self.prev[1]) / dt)
            prm_tps = max(0.0, ((prm or 0) - self.prev[2]) / dt)
        self.prev = (now, gen or 0, prm or 0)
        running = int(m.get("vllm:num_requests_running", 0))
        waiting = int(m.get("vllm:num_requests_waiting", 0))
        kv = m.get("vllm:kv_cache_usage_perc", m.get("vllm:gpu_cache_usage_perc"))
        q, h = m.get("vllm:prefix_cache_queries_total"), m.get("vllm:prefix_cache_hits_total")
        slot = None
        for cand in ("qwen4", "glm"):
            if self.name and cand in self.name.lower():
                slot = "qwen4" if cand == "qwen4" else "glm53"
        vision = None
        try:
            with open(os.path.join(MODEL_SLOT_STATE, "vision")) as f:
                vision = f.read().strip() == "1"
        except OSError:
            pass
        return {"state": "busy" if running else ("queued" if waiting else "ready"), "slot": slot,
                "name": self.name, "max_model_len": self.ctx, "vision": vision,
                "requests_running": running, "requests_waiting": waiting,
                "gen_tok_s": rnd(gen_tps), "prompt_tok_s": rnd(prm_tps, 10),
                "kv_cache_pct": rnd(kv * 100) if kv is not None else None,
                "prefix_cache_hit_pct": rnd(100 * h / q) if q else None,
                "preemptions_total": int(m.get("vllm:num_preemptions_total", 0)),
                "generated_tokens_total": int(gen or 0)}


def socket_state(path):
    if not os.path.exists(path):
        return "stopped"
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(1)
    try:
        s.connect(path)
        return "running"
    except OSError:
        return "starting"
    finally:
        s.close()


def h3img():
    """Image/video pipeline: server state, queued jobs, and the running job's progress (h3img_client.py writes
    progress.json: job, kind, text = the STATUS.txt line, step + item/of while rendering)."""
    jobs = sorted(glob.glob(os.path.join(H3IMG_QUEUE, "*.json")))
    st = socket_state(H3IMG_SOCK)
    p = read_json(H3IMG_PROGRESS, 65536) or {}
    job = {k: p.get(k) for k in ("job", "kind", "text", "step", "item", "of", "started", "updated")} if p else None
    if job and job.get("item") and job.get("of"):
        job["percent"] = round(100 * (job["item"] - 1) / job["of"])     # items started so far (rough)
    return {"state": st, "queued_jobs": len(jobs), "job": job}


def browser():
    """The agent's browser: shown URL, tab count, and the br_* tool running now (br_server.py /state)."""
    if not os.path.exists(BROWSER_SOCK):
        return {"state": "stopped"}
    try:
        st, body = unix_get(BROWSER_SOCK, "/state")
        d = json.loads(body) if st == 200 else {}
    except (OSError, ValueError):
        return {"state": "starting"}
    act = d.get("activity") or {}
    return {"state": "busy" if act.get("busy") else "idle", "tool": act.get("tool"), "since": act.get("since"),
            "last_tool": act.get("last"), "last_at": act.get("last_at"), "url": str(d.get("url") or "")[:300],
            "tabs": d.get("tabs")}


def maya():
    return {"state": socket_state(MAYA_SOCK)}


def gate():
    if not GATE_SOCK or not os.path.exists(GATE_SOCK):
        return {"state": "stopped", "pending": 0, "items": []}
    try:
        st, body = unix_get(GATE_SOCK, "/pending")
        items = json.loads(body).get("pending") or [] if st == 200 else []
    except (OSError, ValueError):
        return {"state": "error", "pending": 0, "items": []}
    out = []
    for r in items[:10]:
        out.append({"tool": str(r.get("tool") or "")[:60], "summary": str(r.get("summary") or "")[:160],
                    "since": r.get("at")})
    return {"state": "running", "pending": len(items), "items": out}


def odysseus(health_ok):
    """Odysseus's own report (patch 32) + whether its HTTP answers."""
    d = read_json(os.path.join(STATUS_IN, "odysseus.json")) or {}
    chats = []
    for c in (d.get("chats") or [])[:20]:
        if not isinstance(c, dict):
            continue
        item = {k: c.get(k) for k in ("id", "state", "tool", "model", "since", "round", "tokens_out", "tok_s",
                                      "approval")}
        if TITLES:
            item["title"] = str(c.get("title") or "")[:80]
        chats.append(item)
    active = [c for c in chats if c.get("state") not in ("done", "error", "stopped", None)]
    state = "down" if health_ok is False else ("busy" if active else "ready") if health_ok else "unknown"
    return {"state": state, "active_chats": len(active), "chats": chats,
            "background_jobs": d.get("background_jobs") or [], "reported": d.get("updated")}


def app_health():
    try:
        with urllib.request.urlopen(APP_URL + "/api/health", timeout=2) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001 - refused, timeout, 5xx: down
        return False


class Nvml:
    """GPU readings through NVML (ctypes). Missing library/driver -> no GPUs reported."""
    REASONS = {0x4: "power_cap", 0x8: "hw_slowdown", 0x20: "sw_thermal", 0x40: "hw_thermal", 0x80: "power_brake"}

    def __init__(self):
        self.lib, self.handles = None, []
        try:
            lib = ctypes.CDLL(NVML_LIB)
            if lib.nvmlInit_v2() != 0:
                return
            n = ctypes.c_uint()
            lib.nvmlDeviceGetCount_v2(ctypes.byref(n))
            for i in range(n.value):
                h = ctypes.c_void_p()
                if lib.nvmlDeviceGetHandleByIndex_v2(i, ctypes.byref(h)) == 0:
                    self.handles.append(h)
            self.lib = lib
        except OSError:
            pass

    def poll(self):
        if not self.lib:
            return []
        L, out = self.lib, []

        class Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        class Mem(ctypes.Structure):
            _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]

        for i, h in enumerate(self.handles):
            t, p, pl, sm, rs = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_ulonglong()
            u, mem = Util(), Mem()
            g = {"index": i}
            if L.nvmlDeviceGetTemperature(h, 0, ctypes.byref(t)) == 0:
                g["temp_c"] = t.value
            if L.nvmlDeviceGetPowerUsage(h, ctypes.byref(p)) == 0:
                g["power_w"] = rnd(p.value / 1000, 5)
            if L.nvmlDeviceGetEnforcedPowerLimit(h, ctypes.byref(pl)) == 0:
                g["power_limit_w"] = round(pl.value / 1000)
            if L.nvmlDeviceGetUtilizationRates(h, ctypes.byref(u)) == 0:
                g["util_pct"] = rnd(u.gpu, 5)
            if L.nvmlDeviceGetMemoryInfo(h, ctypes.byref(mem)) == 0:
                g["mem_used_mib"] = rnd(mem.used / 1048576, 64)
                g["mem_total_mib"] = round(mem.total / 1048576)
            if L.nvmlDeviceGetClockInfo(h, 1, ctypes.byref(sm)) == 0:        # NVML_CLOCK_SM
                g["sm_mhz"] = rnd(sm.value, 15)
            if L.nvmlDeviceGetCurrentClocksThrottleReasons(h, ctypes.byref(rs)) == 0:
                g["throttle"] = [v for k, v in self.REASONS.items() if rs.value & k]
            out.append(g)
        return out


def memory():
    try:
        with open("/proc/meminfo") as f:
            m = {k: int(v.split()[0]) for k, v in (ln.split(":", 1) for ln in f)}
        return {"ram_available_gib": rnd(m["MemAvailable"] / 1048576, 0.5),
                "ram_total_gib": round(m["MemTotal"] / 1048576), "page_cache_gib": rnd(m["Cached"] / 1048576, 0.5)}
    except (OSError, KeyError, ValueError):
        return {}


def summary(s):
    """One line for status bars."""
    parts = []
    m = s["model"]
    name = m.get("slot") or (m.get("name") or "model")
    if m["state"] in ("busy", "queued"):
        tps = f" {m['gen_tok_s']} tok/s" if m.get("gen_tok_s") else ""
        parts.append(f"{name} {m['state']}{tps}" + (f" +{m['requests_waiting']} waiting" if m.get("requests_waiting") else ""))
    else:
        parts.append(f"{name} {m['state']}")
    o = s["odysseus"]
    if o["state"] == "down":
        parts.append("Odysseus down")
    for c in o["chats"]:
        if c.get("state") not in ("done", "error", "stopped", None):
            parts.append(f"chat {c['state']}" + (f" ({c['tool']})" if c.get("tool") else ""))
            break
    if s["gate"]["pending"]:
        parts.append(f"{s['gate']['pending']} approval" + ("s" if s["gate"]["pending"] > 1 else ""))
    if s["browser"].get("state") == "busy":
        parts.append(f"browser {s['browser'].get('tool') or ''}".strip())
    h = s["h3img"]
    if h["queued_jobs"] or h["state"] != "stopped":
        step = ""
        if h["state"] != "stopped" and h.get("job") and h["job"].get("step"):
            j = h["job"]
            step = f" {j['kind'] or ''} {j['step'].split(':')[-1].strip()} {j.get('item')}/{j.get('of')}".replace("  ", " ")
        parts.append(f"h3img {h['state']}{step}" + (f" {h['queued_jobs']} queued" if h["queued_jobs"] else ""))
    if s["gpus"]:
        parts.append("GPU " + "/".join(f"{g.get('temp_c', '?')}" for g in s["gpus"]) + "C")
    return " | ".join(parts)


# ------------------------------------------------------------------ output: file + change stream

class Stream:
    def __init__(self, path):
        self.cond, self.line, self.seq = threading.Condition(), b"", 0
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(path)
        os.chmod(path, 0o600)
        self.srv.listen(16)
        threading.Thread(target=self._accept, daemon=True).start()

    def publish(self, line):
        with self.cond:
            self.line, self.seq = line, self.seq + 1
            self.cond.notify_all()

    def _accept(self):
        while True:
            conn, _ = self.srv.accept()
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        seen = -1
        try:
            conn.shutdown(socket.SHUT_RD)
            while True:
                with self.cond:
                    while self.seq == seen:
                        self.cond.wait(30)
                        if self.seq == seen:          # keep-alive: an empty line every 30 s of silence
                            break
                    line, changed, seen = self.line, self.seq != seen, self.seq
                conn.sendall(line if changed else b"\n")
        except OSError:
            pass
        finally:
            conn.close()


def write_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def main():
    os.makedirs(OUT, mode=0o700, exist_ok=True)
    os.chmod(OUT, 0o700)
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(here, "odysseus_status.schema.md"), "rb") as f:
            write_atomic(os.path.join(OUT, "status.schema.md"), f.read())
    except OSError:
        pass
    stream = Stream(os.path.join(OUT, "status.sock"))
    model, nv = Model(MODEL_SOCK), Nvml()
    cache = {"model": {"state": "stopped"}, "gpus": [], "health": None}
    due = {"model": 0.0, "gpus": 0.0, "health": 0.0, "misc": 0.0}
    last = None
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    print(f"odysseus_status: writing {OUT}/status.json, stream {OUT}/status.sock", flush=True)
    while True:
        now = time.monotonic()
        if now >= due["model"]:
            cache["model"] = model.poll()
            due["model"] = now + (1.0 if cache["model"]["state"] in ("busy", "queued", "starting") else 3.0)
        if now >= due["gpus"]:
            cache["gpus"], due["gpus"] = nv.poll(), now + 2.0
        if now >= due["health"]:
            cache["health"], due["health"] = app_health(), now + 5.0
        if now >= due["misc"]:
            cache["mem"], due["misc"] = memory(), now + 5.0
        s = {"version": VERSION, "daemon_started": started, "model": cache["model"], "maya": maya(),
             "h3img": h3img(), "browser": browser(), "gate": gate(), "odysseus": odysseus(cache["health"]), "gpus": cache["gpus"],
             "memory": cache.get("mem", {})}
        s["summary"] = summary(s)
        body = json.dumps(s, sort_keys=True)
        if body != last:
            last = body
            s["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            data = (json.dumps(s, sort_keys=True) + "\n").encode()
            write_atomic(os.path.join(OUT, "status.json"), data)
            stream.publish(data)
        time.sleep(0.5)


if __name__ == "__main__":
    main()
