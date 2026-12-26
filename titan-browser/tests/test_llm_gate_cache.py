"""llm_gate.py cache watch against a fake vLLM whose prompt cache can go bad: healthy probes leave it alone, a bad
cache is repaired by /reset_prefix_cache or sleep+wake, an unrepairable one makes chat requests fail loudly (503),
the probe is short, deterministic and replays only the shared prefix, and the latest request is never written out.
Run:  python3 -m pytest -q /work/titan-browser/tests/test_llm_gate_cache.py"""
import json, os, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_llm_gate import req, post, status, FILES   # noqa: E402


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen, corrupt, fixed_by, wobble = [], False, None, False   # fixed_by: "reset" | "sleep" | None
    rephrase, bad_text = False, ""

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        self._send(200, {"ok": True})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        Fake.seen.append((self.path, body))
        if self.path == "/reset_prefix_cache" and Fake.fixed_by == "reset":
            Fake.corrupt = False
        if self.path == "/reset_prefix_cache" and Fake.fixed_by == "reset2":   # 1st reset refused, yet HTTP 200
            Fake.fixed_by = "reset"
        if self.path.startswith("/sleep") and Fake.fixed_by == "sleep":
            Fake.corrupt = False
        if self.path == "/v1/chat/completions":
            j = json.loads(body)
            bad = Fake.corrupt and not j.get("cache_salt")
            text = "The user wants me to open the page and read it"
            if Fake.wobble and not j.get("cache_salt"):      # healthy hit, numerically different a few tokens later
                text = "The user wants me to open a page, then summarise"
            if Fake.rephrase:   # measured qwen4 2xGPU: cached and bypassed sides prefer different openings, same facts
                text = ("RFC 2606 reserves the top-level domain .example, published in June 1999" if not j.get("cache_salt")
                        else "The top-level domain .example is reserved by RFC 2606 (June 1999)")
            msg = {"reasoning_content": Fake.bad_text if bad else text, "content": ""}
            return self._send(200, {"choices": [{"message": msg}]})
        self._send(200, {"ok": self.path})


@pytest.fixture()
def gate():
    Fake.seen, Fake.corrupt, Fake.fixed_by, Fake.wobble = [], False, None, False
    Fake.rephrase, Fake.bad_text = False, ""
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    d = tempfile.mkdtemp(prefix="lgc", dir="/tmp")
    pub, ctl, state = f"{d}/glm53.sock", f"{d}/ctl.sock", f"{d}/state.json"
    env = dict(os.environ, LLM_GATE_CACHE_CHECK_MIN="0.01", LLM_GATE_CACHE_POLL_S="0.2", LLM_GATE_CACHE_IDLE_S="0.3",
               LLM_GATE_STATE=state)
    p = subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "llm_gate.py"), pub, ctl,
                          f"127.0.0.1:{srv.server_port}"], env=env, stderr=subprocess.PIPE)
    for _ in range(100):
        if os.path.exists(pub) and os.path.exists(ctl):
            break
        time.sleep(0.05)
    yield pub, ctl, state, d
    p.kill(); srv.shutdown()


CHAT = {"model": "m", "stream": True, "max_tokens": 4000, "tools": [{"type": "function", "function": {"name": "t"}}],
        "messages": [{"role": "system", "content": "SYSTEM"}, {"role": "user", "content": "first question"},
                     {"role": "assistant", "content": "a"}, {"role": "user", "content": "SECRET follow-up"}]}


def check(ctl):
    raw = post(ctl, "/cache-check")
    return json.loads(raw.split(b"\r\n\r\n", 1)[1])


def probes():
    return [json.loads(b) for p, b in Fake.seen if p == "/v1/chat/completions" and b"SECRET" not in b]


def test_healthy_cache_is_left_alone(gate):
    pub, ctl, state, _ = gate
    assert status(post(pub, "/v1/chat/completions", CHAT)) == 200
    assert check(ctl)["verdict"] == "healthy"
    assert not any(p in ("/reset_prefix_cache",) or p.startswith("/sleep") for p, _ in Fake.seen)
    pr = probes()
    assert len(pr) == 2 and [bool(x.get("cache_salt")) for x in pr] == [False, True]
    for x in pr:      # short, deterministic, non-streaming, shared prefix only (system + first user message)
        assert x["max_tokens"] == 48 and x["temperature"] == 0 and "stream" not in x
        assert [m["content"] for m in x["messages"]] == ["SYSTEM", "first question"] and x["tools"]


def test_bad_cache_repaired_by_reset(gate):
    pub, ctl, *_ = gate
    post(pub, "/v1/chat/completions", CHAT)
    Fake.corrupt, Fake.fixed_by = True, "reset"
    out = check(ctl)
    assert out["verdict"] == "repaired: reset_prefix_cache" and out["cache_mismatches"] == 1 and not out["cache_bad"]


def test_bad_cache_repaired_by_sleep_wake(gate):
    pub, ctl, *_ = gate
    post(pub, "/v1/chat/completions", CHAT)
    Fake.corrupt, Fake.fixed_by = True, "sleep"
    assert check(ctl)["verdict"] == "repaired: sleep+wake"
    assert any(p.startswith("/sleep") for p, _ in Fake.seen) and any(p == "/wake_up" for p, _ in Fake.seen)


def test_unrepairable_cache_fails_loudly_and_reset_stays_off_the_public_socket(gate):
    pub, ctl, *_ = gate
    post(pub, "/v1/chat/completions", CHAT)
    Fake.corrupt = True
    out = check(ctl)
    assert out["verdict"] == "corrupted" and out["cache_bad"]
    raw = post(pub, "/v1/chat/completions", CHAT)
    assert status(raw) == 503 and b"restart the model" in raw
    assert status(post(pub, "/reset_prefix_cache")) == 403        # still the launcher's alone


def test_watch_runs_by_itself_when_idle_and_never_writes_the_request(gate):
    pub, ctl, state, d = gate
    post(pub, "/v1/chat/completions", CHAT)
    for _ in range(50):
        time.sleep(0.1)
        if len(probes()) >= 2:
            break
    assert len(probes()) >= 2
    n = len(probes()); time.sleep(1.0)
    assert len(probes()) == n          # no new request since the last check -> no new probe
    for root, _, files in os.walk(d):
        for f in files:
            p = os.path.join(root, f)
            if os.path.isfile(p):
                assert b"SECRET" not in open(p, "rb").read() and b"first question" not in open(p, "rb").read()


def test_no_request_yet_means_no_probe(gate):
    pub, ctl, *_ = gate
    assert check(ctl)["verdict"] == "skipped" and probes() == []


def test_late_wobble_on_a_healthy_cache_is_not_corruption(gate):
    """Hybrid (recurrent-state) models: a cache hit may diverge from a fresh run after the first words. That must not
    trigger a reset (it would reset on every check)."""
    pub, ctl, state, d = gate
    Fake.wobble = True
    assert status(post(pub, "/v1/chat/completions", CHAT)) == 200
    assert check(ctl)["verdict"] == "healthy"
    assert not [p for p, _ in Fake.seen if p == "/reset_prefix_cache" or p.startswith("/sleep")]


def test_reset_refused_with_200_is_retried_before_sleep(gate):
    """vLLM answers 200 even when it refuses the reset (blocks still in use): verify and retry the reset."""
    pub, ctl, state, d = gate
    assert status(post(pub, "/v1/chat/completions", CHAT)) == 200
    Fake.corrupt, Fake.fixed_by = True, "reset2"
    assert check(ctl)["verdict"] == "repaired: reset_prefix_cache"
    assert len([p for p, _ in Fake.seen if p == "/reset_prefix_cache"]) == 2
    assert not [p for p, _ in Fake.seen if p.startswith("/sleep")]


def test_systematic_rephrasing_on_cache_hits_is_not_corruption(gate):
    """Cached and bypassed answers worded differently every time (same facts) must stay "healthy": the old
    first-words signature would have flagged it and, with no reset available, ended in cache_bad (503 for chats)."""
    pub, ctl, state, d = gate
    Fake.rephrase = True
    assert status(post(pub, "/v1/chat/completions", CHAT)) == 200
    assert check(ctl)["verdict"] == "healthy"
    assert not [p for p, _ in Fake.seen if p == "/reset_prefix_cache" or p.startswith("/sleep")]


def test_corruption_that_answers_another_question_is_caught(gate):
    """What the real glm53 corruption looked like: the cached side answered as if the message were empty."""
    pub, ctl, state, d = gate
    Fake.corrupt, Fake.fixed_by, Fake.bad_text = True, "reset", "It looks like your message came through empty"
    assert status(post(pub, "/v1/chat/completions", CHAT)) == 200
    assert check(ctl)["verdict"] == "repaired: reset_prefix_cache"
