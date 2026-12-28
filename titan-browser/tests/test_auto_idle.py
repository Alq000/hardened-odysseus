"""Auto-idle + stand-in in model_switch.py, run as the real process with fake launchers (no GPUs, no podman):
  - no model work for the idle time -> the model is stopped ("parked"); status polls don't count, real work does
  - a request to the parked model is held, the model started, the request answered (Odysseus: slow first token)
  - requests during a switch wait for the new model instead of failing (the stand-in takes over atomically)
  - never starts into a game (GPU memory taken) or when RAM is short: the request gets a 503 with the reason
  - never starts a model nobody chose; removing the socket (a launcher run by hand, h3img) ends the parked state
  - a model someone just started isn't stopped by an old idle clock; a failed start answers the held request
  - typing in the chat (/warm) starts the parked model early; the idle setting is saved
  - the stand-in only passes inference requests (dev endpoints 403), one request per connection; socket is private
Run:  python3 -m pytest -q /work/titan-browser/tests/test_auto_idle.py"""
import json, os, socket, stat, subprocess, sys, tempfile, textwrap, threading, time
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")
OK = {"X-Titan-Dial": "1", "Origin": "http://127.0.0.1:7001"}
IDLE = 0.03          # minutes = 1.8 s

# fake launcher: `serve` = after DELAY bind the model socket (unlink-early, like the real bridge in hold mode) and
# answer /v1/models, /metrics (token counter grows with every POST) and POSTs (echo the path); `stop` = kill it.
# Like the real launchers, it never removes a socket that isn't its own while MODEL_SWITCH_HOLD=1.
FAKE = textwrap.dedent('''\
    #!{py}
    import json, os, signal, socket, sys, threading, time
    sock, pidf, served, d = {sock!r}, {pidf!r}, {served!r}, {d!r}
    if sys.argv[1] == "stop":
        try:
            os.kill(int(open(pidf).read()), signal.SIGTERM)
        except (OSError, ValueError):
            pass
        for _ in range(100):
            if not os.path.exists(pidf):
                break
            time.sleep(0.02)
        if os.environ.get("MODEL_SWITCH_HOLD") != "1" and os.path.exists(sock):
            os.unlink(sock)
        sys.exit(0)
    if sys.argv[1] == "serve":
        open(os.path.join(d, "serve-env-" + served), "w").write(os.environ.get("MODEL_SWITCH_HOLD", ""))
        if os.path.exists(os.path.join(d, "fail")):
            sys.exit(7)
        time.sleep(float(open(os.path.join(d, "delay")).read()))
        tmp = sock + ".fake"
        s = socket.socket(socket.AF_UNIX); s.bind(tmp); s.listen(16); os.replace(tmp, sock)
        open(pidf, "w").write(str(os.getpid()))
        tokens = [0]
        def bye(*a):
            os.unlink(pidf); sys.exit(0)
        signal.signal(signal.SIGTERM, bye)
        def one(c):
            data = b""
            while b"\\r\\n\\r\\n" not in data:
                data += c.recv(65536)
            line = data.split(b"\\r\\n")[0].decode()
            if line.startswith("GET /metrics"):
                b = f"vllm:num_requests_running 0\\nvllm:prompt_tokens_total {{tokens[0]}}\\n".encode()
            elif line.startswith("POST"):
                tokens[0] += 10
                b = json.dumps({{"model": served, "line": line}}).encode()
            else:
                b = json.dumps({{"data": [{{"id": served}}]}}).encode()
            c.sendall(b"HTTP/1.0 200 OK\\r\\nContent-Length: " + str(len(b)).encode() + b"\\r\\n\\r\\n" + b); c.close()
        while True:
            c, _ = s.accept()
            threading.Thread(target=one, args=(c,), daemon=True).start()
    sys.exit(2)
    ''')


def http(sock, method, path, body=None, headers=None, raw=None, timeout=30):
    s = socket.socket(socket.AF_UNIX); s.settimeout(timeout); s.connect(sock)
    if raw is None:
        data = json.dumps(body).encode() if body is not None else b""
        h = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
        raw = (f"{method} {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(data)}\r\nConnection: close\r\n{h}\r\n"
               .encode() + data)
    s.sendall(raw)
    out = b""
    while chunk := s.recv(65536):
        out += chunk
    s.close()
    head, _, b = out.partition(b"\r\n\r\n")
    try:
        return int(head.split()[1]), json.loads(b or b"{}")
    except ValueError:
        return int(head.split()[1]), b.decode()


@pytest.fixture()
def rig():
    d = tempfile.mkdtemp(prefix="ai", dir="/tmp")
    bin_, msock = os.path.join(d, "bin"), os.path.join(d, "glm53.sock")
    os.makedirs(bin_)
    open(os.path.join(d, "delay"), "w").write("1.0")
    for name, served in (("glm53", "GLM-5.3-Flash"), ("qwen4", "qwen4-35b-a3b")):
        p = os.path.join(bin_, name)
        with open(p, "w") as f:
            f.write(FAKE.format(py=sys.executable, sock=msock, pidf=os.path.join(d, f"{name}.pid"), served=served, d=d))
        os.chmod(p, 0o755)
    ui = os.path.join(d, "ui.sock")
    procs = []

    def start(model=None, idle=IDLE, gpu_mib="0", margin_gb="-1000"):
        if model:
            subprocess.Popen([os.path.join(bin_, model), "serve"], start_new_session=True)
            for _ in range(200):
                if os.path.exists(os.path.join(d, f"{model}.pid")):
                    break
                time.sleep(0.02)
        env = dict(os.environ, MODEL_SWITCH_BIN=bin_, MODEL_SWITCH_MODEL_SOCK=msock, GATE_ORIGINS=OK["Origin"],
                   MODEL_SWITCH_QWEN4_FILES=os.path.join(d, "none"), MODEL_SWITCH_GLM53_FILES=os.path.join(d, "none"),
                   MODEL_SWITCH_GPU_MEM_CMD=f"echo {gpu_mib}", MODEL_SWITCH_START_MARGIN_GB=margin_gb,
                   MODEL_SWITCH_IDLE_MIN=str(idle), MODEL_SWITCH_POLL_S="0.2")
        procs.append(subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "model_switch.py"), ui,
                                       os.path.join(d, "st")], env=env, stdout=subprocess.DEVNULL,
                                      stderr=open(os.path.join(d, "switch.log"), "w")))
        for _ in range(100):
            if os.path.exists(ui):
                return ui, msock
            time.sleep(0.05)
        raise RuntimeError("did not start")
    yield start, d
    for p in procs:
        p.kill()
    for name in ("glm53", "qwen4"):
        subprocess.run([os.path.join(bin_, name), "stop"])


def state(ui):
    return http(ui, "GET", "/state")[1]


def wait(ui, pred, t=20):
    s = None
    for _ in range(t * 10):
        s = state(ui)
        if pred(s):
            return s
        time.sleep(0.1)
    raise AssertionError(f"not reached: {s}")


def chat(sock):
    return http(sock, "POST", "/v1/chat/completions", {"model": "x", "messages": []})


def parked(s):
    return s["phase"] == "parked"


def test_idle_stops_then_a_request_starts_it_and_gets_its_answer(rig):
    start, d = rig
    ui, sock = start("glm53")
    assert state(ui)["current"] == "glm53"
    t0 = time.time()
    while time.time() - t0 < 1.0:                              # status polls only: not activity
        http(sock, "GET", "/metrics"); http(sock, "GET", "/v1/models"); time.sleep(0.2)
    s = wait(ui, parked)
    assert s["parked"] == "glm53" and s["current"] is None and s["idle_stops"] == 1
    assert not os.path.exists(os.path.join(d, "glm53.pid"))                     # really stopped
    st, b = http(sock, "GET", "/v1/models")                                    # model list stays, nothing wakes
    assert st == 200 and b["data"][0]["id"] == "GLM-5.3-Flash"
    st, b = http(sock, "GET", "/metrics")
    assert st == 200 and "titan_model_parked 1" in b
    assert parked(state(ui))
    t1 = time.time()
    st, b = chat(sock)                                                         # held while the model starts
    assert st == 200 and b == {"model": "GLM-5.3-Flash", "line": "POST /v1/chat/completions HTTP/1.1"}, b
    assert time.time() - t1 >= 1.0                                            # it waited for the (1 s) start
    s = state(ui)
    assert s["phase"] == "ready" and s["current"] == "glm53" and s["auto_starts"] == 1
    assert open(os.path.join(d, "serve-env-GLM-5.3-Flash")).read() == "1"     # started in hold mode


def test_real_work_keeps_the_model_up(rig):
    start, d = rig
    ui, sock = start("glm53")
    t0 = time.time()
    while time.time() - t0 < 3.5:                              # > idle time, a request every 0.4 s
        assert chat(sock)[0] == 200
        time.sleep(0.4)
    assert state(ui)["phase"] in ("ready", "idle")
    wait(ui, parked)                                           # ...and once the work stops, it goes idle


def test_a_game_on_the_gpus_or_short_ram_blocks_the_automatic_start(rig):
    start, d = rig
    ui, sock = start("glm53", gpu_mib="9000")
    wait(ui, parked)
    st, b = chat(sock)
    assert st == 503 and "another program is using the GPUs (8.8 GiB" in b["error"], b
    assert parked(state(ui)) and not os.path.exists(os.path.join(d, "glm53.pid"))
    st, b = http(ui, "POST", "/warm", {}, OK)                                  # typing doesn't start it either
    assert st == 503 and "GPUs" in b["error"]


def test_short_ram_blocks_the_automatic_start(rig):
    start, d = rig
    ui, sock = start("glm53", margin_gb="100000")
    wait(ui, parked)
    st, b = chat(sock)
    assert st == 503 and "of RAM available" in b["error"] and not os.path.exists(os.path.join(d, "glm53.pid"))


def test_requests_during_a_switch_wait_instead_of_failing(rig):
    start, d = rig
    ui, sock = start("glm53", idle=0)
    assert http(ui, "POST", "/switch", {"model": "qwen4"}, OK)[0] == 202
    errors, answers = [], []

    def client():
        try:
            answers.append(chat(sock))
        except OSError as e:
            errors.append(repr(e))
    ts = [threading.Thread(target=client) for _ in range(5)]
    for t in ts:                                               # during the stop and the (1 s) start
        t.start(); time.sleep(0.15)
    for t in ts:
        t.join(20)
    assert not errors and len(answers) == 5, (errors, answers)
    assert all(st == 200 for st, _ in answers)
    assert answers[-1][1]["model"] == "qwen4-35b-a3b"         # (the first may still reach glm53 before the switch)


def test_never_starts_a_model_nobody_chose_and_hand_removal_ends_parking(rig):
    start, d = rig
    ui, sock = start(None)
    with pytest.raises(OSError):
        chat(sock)                                             # nothing there, like today
    assert state(ui)["phase"] == "idle"
    subprocess.Popen([os.path.join(d, "bin", "glm53"), "serve"], start_new_session=True)
    wait(ui, parked)
    os.unlink(sock)                                            # `glm53 stop` by hand / h3img takes the socket
    s = wait(ui, lambda s: s["phase"] == "idle")
    assert s["parked"] is None and not os.path.exists(os.path.join(d, "glm53.pid"))
    with pytest.raises(OSError):
        chat(sock)


def test_a_model_started_by_hand_is_not_stopped_by_an_old_idle_clock(rig):
    start, d = rig
    ui, sock = start("glm53")
    wait(ui, parked)
    time.sleep(2.5)                                            # well past the idle time
    assert http(ui, "POST", "/switch", {"model": "glm53"}, OK)[0] == 202
    wait(ui, lambda s: s["phase"] == "ready")
    time.sleep(1.0)                                            # < idle time since it became ready
    assert state(ui)["phase"] == "ready"
    wait(ui, parked)                                           # ...later it does go idle


def test_a_failed_start_answers_the_held_request(rig):
    start, d = rig
    ui, sock = start("glm53")
    wait(ui, parked)
    open(os.path.join(d, "fail"), "w").close()
    st, b = chat(sock)
    assert st == 503 and "exited (code 7)" in b["error"], b
    assert state(ui)["phase"] == "failed" and not os.path.exists(sock)   # no stand-in left behind


def test_typing_starts_the_parked_model_early(rig):
    start, d = rig
    ui, sock = start("glm53")
    assert http(ui, "POST", "/warm", {}, OK)[1].get("nothing_to_do") is True  # running: nothing to do
    wait(ui, parked)
    assert http(ui, "POST", "/warm", {})[0] == 403                             # overlay header needed
    assert http(ui, "POST", "/warm", {}, {"X-Titan-Dial": "1", "Origin": "http://evil.example"})[0] == 403
    assert http(ui, "POST", "/warm", {}, OK)[0] == 202
    assert wait(ui, lambda s: s["phase"] == "ready")["current"] == "glm53"


def test_idle_setting_is_validated_and_saved(rig):
    start, d = rig
    ui, sock = start("glm53", idle=0)
    assert state(ui)["auto_idle"]["minutes"] == 0
    assert http(ui, "POST", "/idle", {"minutes": 15}, OK)[0] == 200
    assert state(ui)["auto_idle"]["minutes"] == 15
    assert json.load(open(os.path.join(d, "st", "settings.json"))) == {"idle_min": 15}
    for bad in (-1, 1441, "5", 2.5, True, None):
        assert http(ui, "POST", "/idle", {"minutes": bad}, OK)[0] == 400
    assert http(ui, "POST", "/idle", {"minutes": 5})[0] == 403


def test_stand_in_passes_only_inference_and_is_private(rig):
    start, d = rig
    ui, sock = start("glm53", gpu_mib="9000")                 # (so nothing gets started by these probes)
    wait(ui, parked)
    assert stat.S_IMODE(os.stat(sock).st_mode) == 0o600
    for method, path in (("POST", "/sleep?level=1"), ("POST", "/wake_up"), ("POST", "/collective_rpc"),
                         ("POST", "/reset_prefix_cache"), ("POST", "/v1/chat/completions/../../sleep")):
        assert http(sock, method, path, {})[0] == 403, path
    assert http(sock, "GET", "/is_sleeping")[0] == 503
    chunked = (b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n"
               b"5\r\n{}{}{\r\n0\r\n\r\n")
    assert http(sock, None, None, raw=chunked)[0] == 400
    two = (b"POST /v1/chat/completions HTTP/1.1\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{}")
    assert http(sock, None, None, raw=two)[0] == 400


def test_stopping_the_switch_leaves_no_dead_socket(rig):
    start, d = rig
    ui, sock = start("glm53")
    wait(ui, parked)
    assert os.path.exists(sock)
    subprocess.run(["pkill", "-TERM", "-f", f"model_switch.py {ui}"])
    for _ in range(50):
        if not os.path.exists(sock):
            break
        time.sleep(0.1)
    assert not os.path.exists(sock)          # cc gpu lend / h3img must not see a "model socket" with nothing behind
