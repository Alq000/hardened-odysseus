"""llm_gate.py against a fake vLLM: allowlist (dev endpoints never reach vLLM), one request per connection (no
smuggling), control socket sleep/wake, wake-on-request, auto-sleep never during a stream, level 2 reload.
Run:  python3 -m pytest -q /work/titan-browser/tests/test_llm_gate.py"""
import json, os, socket, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest

FILES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "files")


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen = []

    def log_message(self, *a):
        pass

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        Fake.seen.append(("GET", self.path, b""))
        self._send(200, {"data": [{"id": "GLM-5.3-Flash"}]} if self.path == "/v1/models" else {"ok": self.path})

    def do_POST(self):
        body = self._body()
        Fake.seen.append(("POST", self.path, body))
        if self.path == "/v1/chat/completions" and b'"stream_s"' in body:
            secs = json.loads(body)["stream_s"]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            t0 = time.time()
            while time.time() - t0 < secs:
                self.wfile.write(b"data: {\"tok\": 1}\n\n")
                self.wfile.flush()
                time.sleep(0.2)
            self.wfile.write(b"data: [DONE]\n\n")
            self.close_connection = True
            return
        self._send(200, {"path": self.path, "echo": body.decode()[:100]})


def req(sock, raw, timeout=10):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(timeout)
    s.connect(sock)
    s.sendall(raw)
    out = b""
    try:
        while True:
            c = s.recv(65536)
            if not c:
                break
            out += c
    finally:
        s.close()
    return out


def post(sock, path, obj=None, extra=b""):
    b = json.dumps(obj or {}).encode()
    return req(sock, f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {len(b)}\r\n\r\n".encode() + b + extra)


def status(raw):
    return int(raw.split(b" ", 2)[1]) if raw.startswith(b"HTTP/") else 0


@pytest.fixture()
def gate(request):
    Fake.seen = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    d = tempfile.mkdtemp(prefix="lg", dir="/tmp")
    pub, ctl = f"{d}/glm53.sock", f"{d}/ctl.sock"
    env = dict(os.environ, **getattr(request, "param", {}))
    p = subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "llm_gate.py"), pub, ctl,
                          f"127.0.0.1:{srv.server_port}"], env=env, stderr=subprocess.PIPE)
    for _ in range(100):
        if os.path.exists(pub) and os.path.exists(ctl):
            break
        time.sleep(0.05)
    yield pub, ctl
    p.kill()
    srv.shutdown()


def paths():
    return [(m, p) for m, p, _ in Fake.seen]


def test_inference_paths_pass(gate):
    pub, _ = gate
    assert status(req(pub, b"GET /v1/models HTTP/1.1\r\nHost: x\r\n\r\n")) == 200
    r = post(pub, "/v1/chat/completions", {"messages": []})
    assert status(r) == 200 and b'"path": "/v1/chat/completions"' in r
    assert status(post(pub, "/tokenize", {"prompt": "hi"})) == 200
    assert status(req(pub, b"GET /metrics HTTP/1.1\r\nHost: x\r\n\r\n")) == 200


@pytest.mark.parametrize("raw", [
    b"POST /sleep?level=1 HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
    b"POST /wake_up HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
    b"GET /is_sleeping HTTP/1.1\r\n\r\n",
    b"POST /collective_rpc HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}",
    b"POST /reset_prefix_cache HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
    b"POST /start_profile HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
    b"GET /server_info HTTP/1.1\r\n\r\n",
    b"POST /v1/../sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
    b"POST /%73leep HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
    b"POST //sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
    b"POST http://127.0.0.1:8000/sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
    b"GET /v1/chat/completions HTTP/1.1\r\n\r\n",
    b"post /v1/chat/completions HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
    b"POST /v1/chat/completions\\..\\sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n",
])
def test_dev_and_unknown_endpoints_never_reach_vllm(gate, raw):
    pub, _ = gate
    r = req(pub, raw)
    assert status(r) in (403, 0), r[:200]
    assert Fake.seen == [], Fake.seen


def test_pipelined_second_request_is_not_forwarded(gate):
    pub, _ = gate
    smuggle = b"POST /sleep?level=2 HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n"
    r = post(pub, "/v1/chat/completions", {"messages": []}, extra=smuggle)
    assert status(r) == 200
    time.sleep(0.3)
    assert paths() == [("POST", "/v1/chat/completions")]
    assert Fake.seen[0][2] == b'{"messages": []}'


def test_chunked_and_double_length_refused(gate):
    pub, _ = gate
    r = req(pub, b"POST /v1/chat/completions HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n")
    assert status(r) == 400
    r = req(pub, b"POST /v1/chat/completions HTTP/1.1\r\nContent-Length: 2\r\nContent-Length: 40\r\n\r\n{}")
    assert status(r) == 400
    assert Fake.seen == []


def test_expect_100_continue(gate):
    pub, _ = gate
    r = req(pub, b"POST /tokenize HTTP/1.1\r\nExpect: 100-continue\r\nContent-Length: 2\r\n\r\n{}")
    assert r.startswith(b"HTTP/1.1 100 Continue") and b"200 OK" in r
    assert "expect" not in json.dumps([s[1] for s in Fake.seen]).lower()


def test_control_sleep_then_request_wakes_first(gate):
    pub, ctl = gate
    r = req(ctl, b"POST /sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n")
    assert status(r) == 200 and json.loads(r.split(b"\r\n\r\n", 1)[1])["asleep"] is True
    assert paths() == [("POST", "/sleep?level=1")]
    assert status(post(pub, "/v1/chat/completions", {"messages": []})) == 200
    assert paths()[1:] == [("POST", "/wake_up"), ("POST", "/v1/chat/completions")]
    st = json.loads(req(ctl, b"GET /state HTTP/1.1\r\n\r\n").split(b"\r\n\r\n", 1)[1])
    assert st["asleep"] is False and st["sleeps"] == 1 and st["wakes"] == 1 and st["last_wake_s"] is not None


def test_metrics_do_not_wake(gate):
    pub, ctl = gate
    req(ctl, b"POST /sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n")
    req(pub, b"GET /metrics HTTP/1.1\r\n\r\n")
    assert ("POST", "/wake_up") not in paths()


@pytest.mark.parametrize("gate", [{"LLM_GATE_LEVEL": "2"}], indirect=True)
def test_level2_wake_reloads_weights(gate):
    pub, ctl = gate
    req(ctl, b"POST /sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n")
    post(pub, "/v1/chat/completions", {"messages": []})
    assert paths() == [("POST", "/sleep?level=2"), ("POST", "/wake_up"), ("POST", "/collective_rpc"),
                       ("POST", "/v1/chat/completions")]
    assert json.loads(Fake.seen[2][2]) == {"method": "reload_weights"}


@pytest.mark.parametrize("gate", [{"LLM_GATE_IDLE_MIN": "0.01"}], indirect=True)   # 0.6 s
def test_auto_sleep_waits_for_streams_to_end(gate):
    pub, _ = gate
    t = threading.Thread(target=post, args=(pub, "/v1/chat/completions", {"stream_s": 2.5}))
    t.start()
    time.sleep(2.0)
    assert ("POST", "/sleep?level=1") not in paths(), "slept while a stream was open"
    t.join()
    time.sleep(1.5)
    assert ("POST", "/sleep?level=1") in paths(), "did not auto-sleep after the stream ended"


def test_control_socket_is_separate_and_private(gate):
    pub, ctl = gate
    assert oct(os.stat(pub).st_mode & 0o777) == "0o600" and oct(os.stat(ctl).st_mode & 0o777) == "0o600"
    assert status(req(pub, b"GET /state HTTP/1.1\r\n\r\n")) == 403
    assert status(req(ctl, b"POST /idle?minutes=abc HTTP/1.1\r\nContent-Length: 0\r\n\r\n")) == 400


def _mem_cmd(tmp, values):
    """a fake nvidia-smi: each call prints the next line of VALUES (MiB per GPU)."""
    f = os.path.join(tmp, "mem.txt")
    open(f, "w").write("\n".join(values) + "\n")
    sh = os.path.join(tmp, "mem.sh")
    open(sh, "w").write(f"#!/bin/sh\nhead -n1 {f}\nsed -i 1d {f}\n")
    os.chmod(sh, 0o755)
    return sh


MEMDIR = tempfile.mkdtemp(prefix="lgmem", dir="/tmp")


@pytest.mark.parametrize("gate", [{"LLM_GATE_GPU_MEM_CMD": _mem_cmd(MEMDIR, ["21130 21485", "21126 21452"]),
                                   "LLM_GATE_IDLE_MIN": "30"}], indirect=True)
def test_sleep_that_frees_nothing_is_not_trusted(gate):
    # measured on glm53 without --enable-sleep-mode: /sleep says 200 in 0.01 s, VRAM 21130/21485 -> 21126/21452
    pub, ctl = gate
    r = req(ctl, b"POST /sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n")
    st = json.loads(req(ctl, b"GET /state HTTP/1.1\r\n\r\n").split(b"\r\n\r\n", 1)[1])
    assert st["asleep"] is False and "enable-sleep-mode" in st["sleep_broken"] and st["idle_min"] == 0
    assert paths() == [("POST", "/sleep?level=1"), ("POST", "/wake_up")]       # undone, not left half-asleep
    req(ctl, b"POST /sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n")             # no retry loop against a broken sleep
    assert paths() == [("POST", "/sleep?level=1"), ("POST", "/wake_up")]


MEMDIR2 = tempfile.mkdtemp(prefix="lgmem", dir="/tmp")


@pytest.mark.parametrize("gate", [{"LLM_GATE_GPU_MEM_CMD": _mem_cmd(MEMDIR2, ["21130 21485", "1200 1180"])}],
                         indirect=True)
def test_sleep_that_frees_memory_is_accepted(gate):
    pub, ctl = gate
    r = req(ctl, b"POST /sleep HTTP/1.1\r\nContent-Length: 0\r\n\r\n")
    st = json.loads(req(ctl, b"GET /state HTTP/1.1\r\n\r\n").split(b"\r\n\r\n", 1)[1])
    assert st["asleep"] is True and st["sleep_broken"] is None
