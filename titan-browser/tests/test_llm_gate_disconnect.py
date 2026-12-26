"""llm_gate.py: when the client hangs up before the answer is complete, the gate closes the upstream connection (that is
what makes vLLM abort the request), instead of letting the model compute for nobody while later requests queue behind it.
A client that waits still gets the whole answer.  Run:  python3 -m pytest -q tests/test_llm_gate_disconnect.py"""
import json, os, socket, subprocess, sys, tempfile, threading, time
import pytest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_llm_gate import FILES   # noqa: E402

SLOW_S = 4.0


class SlowUpstream:
    """Raw TCP fake vLLM: reads one request, then 'thinks' for SLOW_S seconds while watching for the peer to close."""
    def __init__(self):
        self.srv = socket.socket(); self.srv.bind(("127.0.0.1", 0)); self.srv.listen(8)
        self.port = self.srv.getsockname()[1]; self.events = []
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.handle, args=(c,), daemon=True).start()

    def handle(self, c):
        data = b""
        while b"\r\n\r\n" not in data:
            data += c.recv(65536)
        head, rest = data.split(b"\r\n\r\n", 1)
        cl = [l.split(b":")[1] for l in head.split(b"\r\n") if l.lower().startswith(b"content-length")]
        n = int(cl[0]) if cl else 0
        while len(rest) < n:
            rest += c.recv(65536)
        if not head.startswith(b"POST /v1/chat"):
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"); c.close(); return
        t0 = time.time(); c.settimeout(0.1)
        while time.time() - t0 < SLOW_S:
            try:
                if c.recv(1) == b"":
                    self.events.append(("upstream-closed-by-gate", round(time.time() - t0, 2))); c.close(); return
            except socket.timeout:
                pass
            except OSError:
                self.events.append(("upstream-closed-by-gate", round(time.time() - t0, 2))); return
        body = b'{"choices":[{"message":{"content":"done"}}]}'
        try:
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
            self.events.append(("answered", round(time.time() - t0, 2)))
        except OSError:
            self.events.append(("answer-write-failed", round(time.time() - t0, 2)))
        c.close()


@pytest.fixture()
def gate():
    up = SlowUpstream()
    d = tempfile.mkdtemp(prefix="lgd", dir="/tmp")
    pub, ctl = f"{d}/glm53.sock", f"{d}/ctl.sock"
    p = subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "llm_gate.py"), pub, ctl, f"127.0.0.1:{up.port}"],
                         env=dict(os.environ, LLM_GATE_STATE=f"{d}/state.json"), stderr=subprocess.PIPE)
    for _ in range(100):
        if os.path.exists(pub):
            break
        time.sleep(0.05)
    yield pub, up
    p.kill(); up.srv.close()


def chat_request():
    b = json.dumps({"model": "m", "messages": [{"role": "user", "content": "hi"}]}).encode()
    return (b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\n\r\n%s" % (len(b), b))


def test_client_hangup_aborts_upstream(gate):
    pub, up = gate
    s = socket.socket(socket.AF_UNIX); s.connect(pub); s.sendall(chat_request())
    time.sleep(0.5); s.close()                      # the client gives up (like a 30 s timeout, only sooner)
    for _ in range(40):
        if up.events:
            break
        time.sleep(0.1)
    assert up.events and up.events[0][0] == "upstream-closed-by-gate", up.events
    assert up.events[0][1] < 2.0                   # within ~1.5 s of the hang-up, not after SLOW_S


def test_waiting_client_gets_the_whole_answer(gate):
    pub, up = gate
    s = socket.socket(socket.AF_UNIX); s.settimeout(15); s.connect(pub); s.sendall(chat_request())
    out = b""
    while True:
        c = s.recv(65536)
        if not c:
            break
        out += c
    assert out.startswith(b"HTTP/1.1 200") and b'"done"' in out
    assert up.events == [("answered", up.events[0][1])]
