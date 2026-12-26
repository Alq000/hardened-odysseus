"""odysseus_status.py against fake sources (unix-socket HTTP servers, files). Run:
   python3 -m pytest -q /work/titan-browser/tests/test_odysseus_status.py"""
import json, os, socket, socketserver, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
import pytest

FILES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "files")
STATE = {"running": 0, "gen": 1000.0, "pending": [], "activity": {"busy": False, "tool": None}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def address_string(self):
        return "local"

    def do_GET(self):
        p = self.path
        if p == "/v1/models":
            body = {"data": [{"id": "GLM-5.3-Flash", "max_model_len": 262144}]}
        elif p == "/metrics":
            body = None
            txt = (f"vllm:num_requests_running{{m=\"x\"}} {STATE['running']}\nvllm:num_requests_waiting 0\n"
                   f"vllm:generation_tokens_total {STATE['gen']}\nvllm:prompt_tokens_total 5000\n"
                   "vllm:kv_cache_usage_perc 0.25\nvllm:prefix_cache_queries_total 100\nvllm:prefix_cache_hits_total 80\n")
        elif p == "/pending":
            body = {"pending": STATE["pending"]}
        elif p == "/state":
            body = {"url": "https://example.com/", "tabs": 1, "seq": 3, "activity": STATE["activity"]}
        elif p == "/api/health":
            body = {"status": "healthy"}
        else:
            self.send_response(404); self.end_headers(); return
        data = (json.dumps(body) if body is not None else txt).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers()
        self.wfile.write(data)


class U(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def serve_unix(path):
    s = U(path, H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


@pytest.fixture()
def daemon():
    STATE.update(running=0, gen=1000.0, pending=[], activity={"busy": False, "tool": None})   # tests change it
    d = tempfile.mkdtemp(prefix="ost", dir="/tmp")
    for name in ("model.sock", "gate.sock", "view.sock"):
        serve_unix(os.path.join(d, name))
    http = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    os.makedirs(os.path.join(d, "in")); os.makedirs(os.path.join(d, "queue"))
    open(os.path.join(d, "queue", "j1.json"), "w").write("{}")
    json.dump({"job": "20261224-010101-abcdef", "kind": "picture", "text": "job x: rendering", "step": "job x: render",
               "item": 2, "of": 4}, open(os.path.join(d, "progress.json"), "w"))
    json.dump({"updated": "now", "chats": [{"id": "s1", "title": "Plan trip", "state": "tool", "tool": "web_search",
                                            "model": "GLM-5.3-Flash"}]}, open(os.path.join(d, "in", "odysseus.json"), "w"))
    env = dict(os.environ, STATUS_MODEL_SOCK=f"{d}/model.sock", STATUS_GATE_SOCK=f"{d}/gate.sock",
               STATUS_BROWSER_SOCK=f"{d}/view.sock", STATUS_H3IMG_SOCK=f"{d}/none.sock",
               STATUS_H3IMG_QUEUE=f"{d}/queue", STATUS_H3IMG_PROGRESS=f"{d}/progress.json",
               STATUS_MAYA_SOCK=f"{d}/none2.sock", STATUS_IN=f"{d}/in", STATUS_MODEL_STATE=f"{d}/nostate",
               STATUS_APP_URL=f"http://127.0.0.1:{http.server_port}", STATUS_NVML="/nonexistent/libnvml.so")
    out = os.path.join(d, "out")
    p = subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "odysseus_status.py"), out], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    path = os.path.join(out, "status.json")
    for _ in range(100):
        if os.path.exists(path):
            break
        time.sleep(0.1)
    yield out, p
    p.kill()


def read(out):
    return json.load(open(os.path.join(out, "status.json")))


def test_status_file_has_every_section(daemon):
    out, _ = daemon
    time.sleep(1.5)
    s = read(out)
    assert s["model"]["state"] == "ready" and s["model"]["slot"] == "glm53" and s["model"]["max_model_len"] == 262144
    assert s["model"]["kv_cache_pct"] == 25 and s["model"]["prefix_cache_hit_pct"] == 80
    assert s["odysseus"]["state"] == "busy" and s["odysseus"]["chats"][0]["tool"] == "web_search"
    assert s["browser"]["state"] == "idle" and s["browser"]["url"] == "https://example.com/"
    assert s["h3img"]["state"] == "stopped" and s["h3img"]["queued_jobs"] == 1 and s["h3img"]["job"]["item"] == 2
    assert s["gate"]["pending"] == 0 and s["maya"]["state"] == "stopped" and s["gpus"] == []
    assert "glm53 ready" in s["summary"] and "chat tool (web_search)" in s["summary"]
    assert oct(os.stat(out).st_mode & 0o777) == "0o700"


def test_stream_pushes_changes(daemon):
    out, _ = daemon
    c = socket.socket(socket.AF_UNIX); c.connect(os.path.join(out, "status.sock")); c.settimeout(10)
    f = c.makefile("rb")
    first = json.loads(f.readline())
    assert first["version"] == 1
    STATE["running"], STATE["gen"] = 1, 2000.0
    STATE["pending"] = [{"tool": "br_click", "summary": "Click 'Buy'", "at": 1}]
    STATE["activity"] = {"busy": True, "tool": "br_click", "since": 1}
    deadline = time.time() + 10
    while time.time() < deadline:
        s = json.loads(f.readline() or b"{}")
        if s.get("model", {}).get("state") == "busy" and s["gate"]["pending"] == 1 and s["browser"]["state"] == "busy":
            break
    else:
        pytest.fail("no change pushed")
    assert "1 approval" in s["summary"] and "browser br_click" in s["summary"]
    STATE.update(running=0, pending=[], activity={"busy": False, "tool": None})


def test_unchanged_status_is_not_rewritten(daemon):
    out, _ = daemon
    # the first polls are real changes (tok/s: unknown -> 0); how long they take depends on machine load, so wait
    # for the file to settle, then it must stay untouched for 4 s (it used to fail ~1 in 3 runs under load)
    f = os.path.join(out, "status.json")
    for _ in range(4):
        m1 = os.stat(f).st_mtime_ns
        time.sleep(4)
        if os.stat(f).st_mtime_ns == m1:
            break
    else:
        pytest.fail("status.json is rewritten every few seconds although nothing changes")


def test_model_down_and_starting(tmp_path):
    sys.path.insert(0, FILES)
    import odysseus_status as st
    assert st.Model(str(tmp_path / "missing.sock")).poll()["state"] == "stopped"
    s = socket.socket(socket.AF_UNIX); s.bind(str(tmp_path / "dead.sock"))   # exists, nobody answers
    assert st.Model(str(tmp_path / "dead.sock")).poll()["state"] == "starting"
