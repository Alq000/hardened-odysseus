"""model_switch.py, run as its real process on temporary sockets with fake launchers (no GPUs, no podman):
  - a switch stops the running model and starts the target; /state reports phases and the result
  - writes need the overlay header and an allowed origin (like gate.py); unknown models and parallel switches refused
  - the warm-up reads the stopped model's files only while free RAM stays above the margin
Run:  python3 -m pytest -q /work/titan-browser/tests/test_model_switch.py"""
import json, os, socket, stat, subprocess, sys, tempfile, textwrap, time
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")

FAKE = textwrap.dedent('''\
    #!{py}
    # fake model launcher: serve = answer /v1/models on the shared socket as {served}; stop = kill that server
    import json, os, signal, socket, sys, time
    sock, pidf = {sock!r}, {pidf!r}
    if sys.argv[1] == "stop":
        try:
            os.kill(int(open(pidf).read()), signal.SIGTERM)
        except (OSError, ValueError):
            pass
        for _ in range(50):
            if not os.path.exists(pidf):
                break
            time.sleep(0.05)
        sys.exit(0)
    if sys.argv[1] == "serve":
        time.sleep({delay})
        if os.path.exists(sock):
            os.unlink(sock)
        s = socket.socket(socket.AF_UNIX); s.bind(sock); s.listen(8)
        open(pidf, "w").write(str(os.getpid()))
        def bye(*a):
            os.unlink(pidf); os.unlink(sock); sys.exit(0)
        signal.signal(signal.SIGTERM, bye)
        while True:
            c, _ = s.accept(); c.recv(4096)
            b = json.dumps({{"data": [{{"id": "{served}"}}]}}).encode()
            c.sendall(b"HTTP/1.0 200 OK\\r\\nContent-Length: " + str(len(b)).encode() + b"\\r\\n\\r\\n" + b); c.close()
    sys.exit(2)
    ''')


def http(sock, method, path, body=None, headers=None):
    s = socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(sock)
    data = json.dumps(body).encode() if body is not None else b""
    h = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
    s.sendall(f"{method} {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(data)}\r\nConnection: close\r\n{h}\r\n".encode() + data)
    out = b""
    while chunk := s.recv(65536):
        out += chunk
    s.close()
    head, _, b = out.partition(b"\r\n\r\n")
    return int(head.split()[1]), json.loads(b or b"{}")


OK = {"X-Titan-Dial": "1", "Origin": "http://127.0.0.1:7001"}


@pytest.fixture()
def sw():
    d = tempfile.mkdtemp(prefix="ms", dir="/tmp")
    bin_, msock = os.path.join(d, "bin"), os.path.join(d, "model.sock")
    os.makedirs(bin_)
    for name, served in (("glm53", "GLM-5.3-Flash"), ("qwen4", "qwen4-35b-a3b")):
        p = os.path.join(bin_, name)
        with open(p, "w") as f:
            f.write(FAKE.format(py=sys.executable, sock=msock, pidf=os.path.join(d, f"{name}.pid"), served=served,
                                delay=0.5))
        os.chmod(p, 0o755)
    warm = os.path.join(d, "qwen4files"); os.makedirs(warm)
    with open(os.path.join(warm, "model.safetensors"), "wb") as f:
        f.write(os.urandom(1 << 20) * 8)
    env = dict(os.environ, MODEL_SWITCH_BIN=bin_, MODEL_SWITCH_MODEL_SOCK=msock, GATE_ORIGINS="http://127.0.0.1:7001",
               MODEL_SWITCH_QWEN4_FILES=warm, MODEL_SWITCH_GLM53_FILES=os.path.join(d, "none"),
               MODEL_SWITCH_WARM_MARGIN_GB=os.environ.get("TEST_MARGIN", "1"))
    ui = os.path.join(d, "ui.sock")
    procs = []

    def start(margin="1", **extra):
        p = subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "model_switch.py"), ui, os.path.join(d, "st")],
                             env=dict(env, MODEL_SWITCH_WARM_MARGIN_GB=margin, **extra), stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE)
        procs.append(p)
        for _ in range(100):
            if os.path.exists(ui):
                return ui
            time.sleep(0.05)
        raise RuntimeError(p.stderr.read().decode())
    yield start, d
    for p in procs:
        p.kill()
    for name in ("glm53", "qwen4"):
        subprocess.run([os.path.join(bin_, name), "stop"])


def wait_phase(ui, phase, t=20):
    for _ in range(t * 10):
        st, s = http(ui, "GET", "/state")
        if s["phase"] == phase:
            return s
        time.sleep(0.1)
    raise AssertionError(f"phase {phase} not reached: {s}")


def test_switch_both_ways_and_state(sw):
    start, d = sw
    ui = start()
    assert http(ui, "GET", "/state")[1]["current"] is None
    st, b = http(ui, "POST", "/switch", {"model": "glm53"}, OK)
    assert st == 202
    s = wait_phase(ui, "ready")
    assert s["current"] == "glm53" and s["error"] is None
    st, b = http(ui, "POST", "/switch", {"model": "qwen4"}, OK)
    assert st == 202
    s = wait_phase(ui, "ready")
    assert s["current"] == "qwen4"
    assert not os.path.exists(os.path.join(d, "glm53.pid"))          # glm53 was stopped
    assert s["models"]["qwen4"]["eta_s"] is not None                  # start time remembered for the ETA
    assert http(ui, "POST", "/switch", {"model": "qwen4"}, OK)[1].get("already") is True


def test_writes_need_header_and_origin_and_valid_model(sw):
    start, _ = sw
    ui = start()
    assert http(ui, "POST", "/switch", {"model": "glm53"})[0] == 403
    assert http(ui, "POST", "/switch", {"model": "glm53"}, {"X-Titan-Dial": "1", "Origin": "http://evil.example"})[0] == 403
    assert http(ui, "POST", "/switch", {"model": "rm -rf"}, OK)[0] == 400
    assert http(ui, "POST", "/state", {}, OK)[0] == 404


def test_one_switch_at_a_time(sw):
    start, _ = sw
    ui = start()
    assert http(ui, "POST", "/switch", {"model": "glm53"}, OK)[0] == 202
    assert http(ui, "POST", "/switch", {"model": "qwen4"}, OK)[0] == 409
    wait_phase(ui, "ready")


def test_warm_up_reads_stopped_model_only_into_free_ram(sw):
    start, _ = sw
    ui = start(margin="1")                                            # 1 GB margin: plenty free in the test box
    http(ui, "POST", "/switch", {"model": "glm53"}, OK)
    wait_phase(ui, "ready")
    for _ in range(100):
        w = http(ui, "GET", "/state")[1]["warm"].get("qwen4")
        if w and (w["read_gb"] >= w["total_gb"] or w["stopped"]):
            break
        time.sleep(0.1)
    assert w["stopped"] is None and w["read_gb"] == w["total_gb"]


def test_warm_up_stops_when_free_ram_is_short(sw):
    start, _ = sw
    ui = start(margin="100000")                                       # margin larger than any RAM: never reads
    http(ui, "POST", "/switch", {"model": "glm53"}, OK)
    wait_phase(ui, "ready")
    for _ in range(50):
        w = http(ui, "GET", "/state")[1]["warm"].get("qwen4")
        if w:
            break
        time.sleep(0.1)
    assert w["stopped"] == "free RAM below the margin" and w["read_gb"] == 0


def test_socket_is_private(sw):
    start, _ = sw
    ui = start()
    assert stat.S_IMODE(os.stat(ui).st_mode) == 0o600


def test_dry_mode_simulates_and_never_runs_a_launcher(sw):
    start, d = sw
    ui = start(MODEL_SWITCH_DRY="1", MODEL_SWITCH_DRY_GLM53_S="0.3", MODEL_SWITCH_DRY_QWEN4_S="0.3")
    st, s = http(ui, "GET", "/state")
    assert st == 200 and s["simulated"] is True and s["current"] == "glm53"
    st, _ = http(ui, "POST", "/switch", {"model": "qwen4"}, OK)
    assert st == 202

    for _ in range(100):
        s = http(ui, "GET", "/state")[1]
        if s["current"] == "qwen4" and s["phase"] == "ready":
            break
        time.sleep(0.1)
    assert s["current"] == "qwen4" and s["phase"] == "ready"
    st, _ = http(ui, "POST", "/switch", {"model": "glm53"}, {"X-Titan-Dial": "1", "Origin": "http://evil.example"})
    assert st == 403                      # dry mode keeps the same write checks
    assert not any(os.path.exists(os.path.join(d, f"{m}.pid")) for m in ("glm53", "qwen4"))


def test_countdown_estimates(sw):
    """The chat bar's countdown: first estimates before any start, the whole switch (stop + start) while stopping,
    measured times afterwards, nothing left over when idle."""
    start, d = sw
    ui = start()
    s = http(ui, "GET", "/state")[1]
    assert s["models"]["glm53"]["eta_s"] == 160.0 and s["models"]["qwen4"]["eta_s"] == 75.0   # no history yet
    assert s["switch_eta_s"] is None and s["switch_elapsed_s"] is None
    st, b = http(ui, "POST", "/switch", {"model": "glm53"}, OK)
    assert st == 202 and b["state"]["switch_eta_s"] == 160.0 and b["state"]["switch_elapsed_s"] < 1
    s = wait_phase(ui, "ready")
    assert s["switch_eta_s"] is None and s["switch_elapsed_s"] is None
    assert s["models"]["glm53"]["eta_s"] < 10                       # the real (fake-launcher) start time now
    st, b = http(ui, "POST", "/switch", {"model": "qwen4"}, OK)
    seen = set()
    for _ in range(100):
        s = http(ui, "GET", "/state")[1]
        if s["phase"] == "stopping":
            seen.add(s["switch_eta_s"])                              # stop (no history: 15) + qwen4 start (75)
        if s["phase"] == "ready":
            break
        time.sleep(0.02)
    assert 90.0 in seen, seen
    durs = json.load(open(os.path.join(d, "st", "durations.json")))
    assert "stop:glm53" in durs and durs["stop:glm53"][0] < 10      # the stop time is remembered too
