"""cc_ctl: the only handle Claude Code has on titan - a fixed menu for the DEV Odysseus, nothing else.

Runs on titan as you (started by `cc`), listens on a socket file that is mounted into the sandbox. It never runs a
command built from what the sandbox sends: every action is a fixed argument list, the sandbox only picks which one
and a line count.

  GET  /status                       which dev containers run
  POST /restart                      restart the dev Odysseus app (after Python changes the auto-reload missed)
  POST /restart-all                  stop and start the whole dev instance (after changes to its settings/stack)
  POST /rebuild                      rebuild the dev image from ~/cc/work/odysseus (after dependency changes), then
                                     restart; progress: GET /logs?what=rebuild
  GET  /logs?what=app|browser|searxng|chroma|launcher|rebuild&n=200

  Only while you lend the GPUs (`cc gpu lend`; the flag lives where the sandbox can't write):
  GET  /gpu                          lent?, the workbench container, GPU memory/use
  POST /gpu/start {"image": "h3img"|"glm53"|"qwen4"}     (re)start the GPU workbench from that image
  POST /gpu/exec  {"argv": [...], "timeout": 600}        run a command INSIDE the workbench, wait, return output
  POST /gpu/exec  {"argv": [...], "detach": "NAME"}      run it in the background; output -> /work/gpu-logs/NAME.log
  POST /gpu/stop                     stop the workbench
  The argv goes only into the workbench container (no network, ~/cc/work, models read-only); never to titan.

usage: python3 -I cc_ctl.py SOCKET CC_BIN DEVDIR RUNDIR
"""
import json, os, re, socketserver, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

SOCK, CC_BIN, DEVDIR, RUNDIR = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
LENT = os.path.join(RUNDIR, "gpu-lent")
IMAGES = ("h3img", "glm53", "qwen4")
CONTAINERS = {"app": "dev-app", "browser": "dev-browser", "searxng": "dev-searxng", "chroma": "dev-chroma"}
FILES = {"launcher": os.path.join(DEVDIR, "launcher.log"), "rebuild": os.path.join(DEVDIR, "rebuild.log")}
_busy = threading.Lock()


def run(argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr)[-200000:]
    except subprocess.TimeoutExpired:
        return 124, "timed out"


def tail(path, n):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2); size = f.tell(); f.seek(max(0, size - 400000))
            return b"\n".join(f.read().splitlines()[-n:]).decode("utf-8", "replace")
    except OSError:
        return "(no log yet)"


def background(verb):
    if not _busy.acquire(blocking=False):
        return False
    def go():
        try:
            with open(FILES["rebuild" if verb == "dev-rebuild" else "launcher"], "a") as log:
                subprocess.run([CC_BIN, verb], stdout=log, stderr=subprocess.STDOUT, timeout=3600)
        finally:
            _busy.release()
    threading.Thread(target=go, daemon=True).start()
    return True


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == "/gpu":
            rc, ps = run(["podman", "ps", "--filter", "name=^cc-gpu$", "--format", "{{.Image}}\t{{.Status}}"])
            rc, smi = run(["nvidia-smi", "--query-gpu=index,memory.used,memory.total,utilization.gpu",
                           "--format=csv,noheader"])
            return self.reply(200, {"lent": os.path.exists(LENT), "workbench": ps.strip(), "gpus": smi.strip()})
        if u.path == "/status":
            rc, out = run(["podman", "ps", "-a", "--filter", "name=^dev-", "--format", "{{.Names}}\t{{.Status}}"])
            return self.reply(200, {"containers": out.strip().splitlines(), "busy": _busy.locked()})
        if u.path == "/logs":
            what = (q.get("what") or ["app"])[0]
            try:
                n = max(1, min(5000, int((q.get("n") or ["200"])[0])))
            except ValueError:
                return self.reply(400, {"error": "n must be a number"})
            if what in CONTAINERS:
                rc, out = run(["podman", "logs", "--tail", str(n), CONTAINERS[what]])
                return self.reply(200, {"log": out})
            if what in FILES:
                return self.reply(200, {"log": tail(FILES[what], n)})
            return self.reply(400, {"error": "what must be one of " + ", ".join([*CONTAINERS, *FILES])})
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        p = urlparse(self.path).path
        if p.startswith("/gpu/"):
            if not os.path.exists(LENT):
                return self.reply(403, {"error": "the GPUs are not lent - ask the user to run: cc gpu lend"})
            try:
                b = self.body()
            except (ValueError, json.JSONDecodeError) as e:
                return self.reply(400, {"error": str(e)})
            if p == "/gpu/start":
                img = b.get("image")
                if img not in IMAGES:
                    return self.reply(400, {"error": "image must be one of " + ", ".join(IMAGES)})
                rc, out = run([CC_BIN, "gpu-start", img], timeout=300)
                return self.reply(200 if rc == 0 else 500, {"ok": rc == 0, "out": out[-4000:]})
            if p == "/gpu/stop":
                rc, out = run([CC_BIN, "gpu-stop"], timeout=120)
                return self.reply(200, {"ok": rc == 0, "out": out[-2000:]})
            if p == "/gpu/exec":
                argv = b.get("argv")
                if (not isinstance(argv, list) or not 1 <= len(argv) <= 256
                        or not all(isinstance(a, str) and len(a) <= 65536 and "\0" not in a for a in argv)):
                    return self.reply(400, {"error": "argv must be a list of 1-256 strings"})
                det = b.get("detach")
                if det is not None:
                    if not isinstance(det, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", det):
                        return self.reply(400, {"error": "detach must be a name like run-1"})
                    script = 'mkdir -p /work/gpu-logs && exec "$@" > "/work/gpu-logs/$0.log" 2>&1'
                    rc, out = run(["podman", "exec", "-d", "cc-gpu", "sh", "-c", script, det, *argv], timeout=60)
                    return self.reply(200 if rc == 0 else 500,
                                      {"ok": rc == 0, "log": f"/work/gpu-logs/{det}.log", "out": out[-2000:]})
                try:
                    to = max(1, min(3600, int(b.get("timeout", 600))))
                except (TypeError, ValueError):
                    return self.reply(400, {"error": "timeout must be a number of seconds"})
                rc, out = run(["podman", "exec", "cc-gpu", *argv], timeout=to)
                return self.reply(200, {"rc": rc, "out": out[-100000:]})
            return self.reply(404, {"error": "not found"})
        if p == "/restart":
            rc, out = run(["podman", "restart", "-t", "5", "dev-app"], timeout=120)
            return self.reply(200 if rc == 0 else 500, {"ok": rc == 0, "out": out[-2000:]})
        if p in ("/restart-all", "/rebuild"):
            verb = "dev-restart" if p == "/restart-all" else "dev-rebuild"
            ok = background(verb)
            return self.reply(202 if ok else 409, {"ok": ok, "note": "started - watch GET /logs?what=" +
                              ("rebuild" if verb == "dev-rebuild" else "launcher") if ok else "something is already running"})
        self.reply(404, {"error": "not found"})


class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _ = super().get_request()
        return req, ("sandbox", 0)


if os.path.exists(SOCK):
    os.unlink(SOCK)
srv = S(SOCK, H)
os.chmod(SOCK, 0o600)
srv.serve_forever()
