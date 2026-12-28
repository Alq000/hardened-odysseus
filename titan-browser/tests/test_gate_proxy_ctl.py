"""Allow/deny tests for titan's three small servers, each run as its real process on temporary sockets:
  gate.py    - approval gate: the ask side can't decide; the UI side needs the overlay header and an allowed origin;
               decisions, per-chat switches, defaults for new chats, timeouts
  cc_proxy.py - the sandbox's only way out: CONNECT to 443 on listed names only, no raw IPs, no plain HTTP, never a
               non-public address (checked after DNS)
  cc_ctl.py  - the sandbox's only handle on titan: a fixed menu; GPU actions only while lent; the exec argv goes only
               into `podman exec cc-gpu`; nothing from the request becomes a titan command
Run:  python3 -m pytest -q /work/titan-browser/tests/test_gate_proxy_ctl.py"""
import json, os, shlex, socket, subprocess, sys, tempfile, threading, time
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")


def short_dir():
    return tempfile.mkdtemp(prefix="g", dir="/tmp")             # unix socket paths must stay under 108 bytes


def wait_for(path, p=None):
    for _ in range(200):
        if os.path.exists(path):
            return
        if p is not None and p.poll() is not None:
            raise RuntimeError(p.stderr.read().decode() if p.stderr else "exited")
        time.sleep(0.025)
    raise RuntimeError(f"{path} never appeared")


def http(sock, method, path, body=None, headers=None, timeout=10):
    s = socket.socket(socket.AF_UNIX); s.settimeout(timeout); s.connect(sock)
    b = json.dumps(body).encode() if body is not None else b""
    h = {"Host": "x", "Content-Length": str(len(b)), "Connection": "close", **(headers or {})}
    s.sendall(f"{method} {path} HTTP/1.1\r\n".encode() + "".join(f"{k}: {v}\r\n" for k, v in h.items()).encode()
              + b"\r\n" + b)
    data = b""
    while True:
        try:
            c = s.recv(65536)
        except socket.timeout:
            break
        if not c:
            break
        data += c
        head, _, rest = data.partition(b"\r\n\r\n")
        ln = [l for l in head.split(b"\r\n") if l.lower().startswith(b"content-length:")]
        if ln and len(rest) >= int(ln[0].split(b":")[1]):
            break
    s.close()
    head, _, rest = data.partition(b"\r\n\r\n")
    try:
        return int(head.split()[1]), (json.loads(rest) if rest else None)
    except ValueError:
        return int(head.split()[1]), rest            # e.g. http.server's own HTML 501 page


# ------------------------------------------------------------------------------------------------------------- gate
@pytest.fixture()
def gate():
    d = short_dir()
    ask, ui = f"{d}/ask.sock", f"{d}/ui.sock"
    env = dict(os.environ, GATE_ORIGINS="http://127.0.0.1:7001,http://10.7.0.1:7001")
    p = subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "gate.py"), ask, ui, f"{d}/state"], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    wait_for(ask, p); wait_for(ui, p)
    yield ask, ui, d
    p.kill()


OK = {"X-Titan-Dial": "1", "Origin": "http://127.0.0.1:7001"}


def asking(ask, tool="br_click", session="s1"):
    out = {}
    t = threading.Thread(target=lambda: out.update(r=http(ask, "POST", "/ask",
                                                          {"tool": tool, "session": session, "summary": "Click Buy"},
                                                          timeout=30)))
    t.start()
    return t, out


def pending(ui):
    for _ in range(100):
        st, b = http(ui, "GET", "/pending")
        if b["pending"]:
            return b["pending"]
        time.sleep(0.05)
    return []


def test_gate_once_then_asks_again(gate):
    ask, ui, _ = gate
    t, out = asking(ask)
    rid = pending(ui)[0]["id"]
    assert http(ui, "POST", "/decide", {"id": rid, "decision": "once"}, OK)[0] == 200
    t.join(); assert out["r"] == (200, {"allow": True, "why": "approved once"})
    t, out = asking(ask)                                   # once = this action only
    assert pending(ui)
    http(ui, "POST", "/decide", {"id": pending(ui)[0]["id"], "decision": "deny"}, OK)
    t.join(); assert out["r"][1] == {"allow": False, "why": "denied by the user"}


def test_gate_chat_approval_is_per_chat_and_becomes_the_default_for_new_chats_only(gate):
    ask, ui, _ = gate
    t, out = asking(ask, session="old")                    # "old" exists before the choice
    http(ui, "POST", "/decide", {"id": pending(ui)[0]["id"], "decision": "deny"}, OK); t.join()
    t, out = asking(ask, session="a")
    http(ui, "POST", "/decide", {"id": pending(ui)[0]["id"], "decision": "chat"}, OK); t.join()
    assert http(ask, "POST", "/ask", {"tool": "br_click", "session": "a"})[1]["allow"] is True     # no card
    assert http(ask, "POST", "/ask", {"tool": "br_click", "session": "new"})[1]["allow"] is True   # new chat inherits
    t, out = asking(ask, session="old")                    # an existing chat is NOT changed by it
    assert pending(ui)
    http(ui, "POST", "/decide", {"id": pending(ui)[0]["id"], "decision": "deny"}, OK); t.join()


@pytest.mark.parametrize("headers", [
    {},                                                              # no overlay header
    {"X-Titan-Dial": "1", "Origin": "https://evil.example"},         # another site
    {"X-Titan-Dial": "0", "Origin": "http://127.0.0.1:7001"},
    {"Origin": "http://127.0.0.1:7001"},
])
def test_gate_ui_writes_need_header_and_origin(gate, headers):
    ask, ui, _ = gate
    t, out = asking(ask)
    rid = pending(ui)[0]["id"]
    assert http(ui, "POST", "/decide", {"id": rid, "decision": "once"}, headers)[0] == 403
    assert http(ui, "POST", "/policy", {"session": "s1", "tool": "br_click", "on": True}, headers)[0] == 403
    http(ui, "POST", "/decide", {"id": rid, "decision": "deny"}, OK); t.join()
    assert out["r"][1]["allow"] is False


def test_gate_phone_origin_is_accepted(gate):
    _, ui, _ = gate
    st, b = http(ui, "POST", "/policy", {"session": "p", "tool": "mail_send", "on": True},
                 {"X-Titan-Dial": "1", "Origin": "http://10.7.0.1:7001"})
    assert st == 200 and b["auto"]["mail_send"] is True


def test_gate_ask_socket_cannot_decide_or_set_policy(gate):
    ask, ui, _ = gate
    t, out = asking(ask)
    rid = pending(ui)[0]["id"]
    assert http(ask, "POST", "/decide", {"id": rid, "decision": "once"}, OK)[0] == 404
    assert http(ask, "POST", "/policy", {"session": "s1", "tool": "br_click", "on": True}, OK)[0] == 404
    assert http(ask, "GET", "/pending")[0] in (404, 501)
    http(ui, "POST", "/decide", {"id": rid, "decision": "deny"}, OK); t.join()


def test_gate_unknown_tool_denied_and_bad_input_rejected(gate):
    ask, ui, _ = gate
    assert http(ask, "POST", "/ask", {"tool": "rm_rf", "session": "s"})[1]["allow"] is False
    assert http(ui, "POST", "/decide", {"id": "nope", "decision": "once"}, OK)[0] == 404
    assert http(ui, "POST", "/decide", {"id": "x", "decision": "always"}, OK)[0] == 400
    assert http(ui, "POST", "/policy", {"session": "s", "tool": "rm_rf", "on": True}, OK)[0] == 400
    assert http(ui, "OPTIONS", "/decide", None, OK)[0] == 405        # no CORS preflight -> browsers can't write


def test_gate_sockets_are_private(gate):
    ask, ui, _ = gate
    assert oct(os.stat(ask).st_mode & 0o777) == "0o600" and oct(os.stat(ui).st_mode & 0o777) == "0o600"


# ------------------------------------------------------------------------------------------------------- cc_proxy
@pytest.fixture()
def proxy(tmp_path):
    allow = tmp_path / "allow.txt"
    allow.write_text("github.com\n*.example.org\nlocalhost   # resolves to loopback: must still be refused\n")
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    p = subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "cc_proxy.py"), "127.0.0.1", str(port), str(allow)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close(); break
        except OSError:
            time.sleep(0.025)
    yield port, p, allow
    p.kill()


def via(port, line):
    c = socket.create_connection(("127.0.0.1", port), 10)
    c.sendall(line.encode() + b"\r\nHost: x\r\n\r\n")
    r = c.recv(200).decode("latin-1"); c.close()
    return r.split("\r\n")[0]


@pytest.mark.parametrize("line,why", [
    ("GET http://github.com/ HTTP/1.1", "not-https"),
    ("CONNECT github.com:80 HTTP/1.1", "port"),
    ("CONNECT evil.example.com:443 HTTP/1.1", "not-on-list"),
    ("CONNECT 140.82.112.3:443 HTTP/1.1", "raw-ip"),                 # even a public address: names only
    ("CONNECT [::1]:443 HTTP/1.1", "raw-ip"),
    ("CONNECT example.org:443 HTTP/1.1", "not-on-list"),             # *.example.org does not cover example.org
    ("CONNECT github.com.evil.net:443 HTTP/1.1", "not-on-list"),
    ("CONNECT localhost:443 HTTP/1.1", "non-public-address"),        # listed, but resolves to 127.0.0.1
])
def test_proxy_denies(proxy, line, why):
    port, p, _ = proxy
    assert via(port, line) == "HTTP/1.1 403 Forbidden"


def test_proxy_listed_names_pass_the_list_check(proxy):
    port, p, _ = proxy
    # no DNS in this sandbox: a listed name gets past the list and fails at DNS (502), unlike unlisted ones (403)
    assert via(port, "CONNECT api.example.org:443 HTTP/1.1") == "HTTP/1.1 502 Bad Gateway"
    assert via(port, "CONNECT GitHub.com.:443 HTTP/1.1") == "HTTP/1.1 502 Bad Gateway"   # case, trailing dot


def test_proxy_reloads_the_allow_list(proxy):
    port, p, allow = proxy
    assert via(port, "CONNECT pypi.org:443 HTTP/1.1") == "HTTP/1.1 403 Forbidden"
    time.sleep(0.01); allow.write_text("pypi.org\n"); os.utime(allow, (time.time() + 5, time.time() + 5))
    assert via(port, "CONNECT pypi.org:443 HTTP/1.1") == "HTTP/1.1 502 Bad Gateway"
    assert via(port, "CONNECT github.com:443 HTTP/1.1") == "HTTP/1.1 403 Forbidden"       # removed = refused


# --------------------------------------------------------------------------------------------------------- cc_ctl
@pytest.fixture()
def ctl(tmp_path):
    d = short_dir()
    log = tmp_path / "calls.txt"
    bin_ = tmp_path / "bin"; bin_.mkdir()
    rec = f'#!/bin/sh\nprintf "%s\\n" "$(basename "$0") $*" >> {shlex.quote(str(log))}\necho ok\n'
    for t in ("podman", "nvidia-smi", "cc"):
        (bin_ / t).write_text(rec); (bin_ / t).chmod(0o755)
    run = tmp_path / "run"; run.mkdir(); dev = tmp_path / "dev"; dev.mkdir()
    env = dict(os.environ, PATH=f"{bin_}:/usr/bin:/bin")
    sock = f"{d}/ctl.sock"
    p = subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "cc_ctl.py"), sock, str(bin_ / "cc"), str(dev),
                          str(run)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    wait_for(sock, p)
    calls = lambda: log.read_text().splitlines() if log.exists() else []
    yield sock, run, calls
    p.kill()


def test_ctl_gpu_actions_need_the_lend_flag(ctl):
    sock, run, calls = ctl
    for path, body in (("/gpu/start", {"image": "glm53"}), ("/gpu/exec", {"argv": ["id"]}), ("/gpu/stop", {})):
        assert http(sock, "POST", path, body)[0] == 403
    assert calls() == []


def test_ctl_gpu_exec_goes_only_into_the_workbench(ctl):
    sock, run, calls = ctl
    (run / "gpu-lent").write_text("1")
    st, b = http(sock, "POST", "/gpu/exec", {"argv": ["sh", "-c", "echo hi; rm -rf ~"]})
    assert st == 200 and calls() == ["podman exec cc-gpu sh -c echo hi; rm -rf ~"]
    http(sock, "POST", "/gpu/exec", {"argv": ["python3", "x.py"], "detach": "run-1"})
    assert calls()[-1].startswith("podman exec -d cc-gpu sh -c ") and calls()[-1].endswith(" run-1 python3 x.py")
    http(sock, "POST", "/gpu/start", {"image": "qwen4"})
    assert calls()[-1].endswith("cc gpu-start qwen4")


@pytest.mark.parametrize("path,body", [
    ("/gpu/start", {"image": "../../bin/sh"}),
    ("/gpu/start", {"image": "glm53; rm -rf ~"}),
    ("/gpu/exec", {"argv": "id"}),                                  # not a list
    ("/gpu/exec", {"argv": []}),
    ("/gpu/exec", {"argv": ["a\0b"]}),
    ("/gpu/exec", {"argv": ["id"], "detach": "../../etc/x"}),
    ("/gpu/exec", {"argv": ["id"], "detach": "a b"}),
    ("/gpu/exec", {"argv": ["id"], "timeout": "soon"}),
    ("/gpu/nope", {}),
])
def test_ctl_rejects_bad_requests_without_running_anything(ctl, path, body):
    sock, run, calls = ctl
    (run / "gpu-lent").write_text("1")
    assert http(sock, "POST", path, body)[0] in (400, 404)
    assert calls() == []


def test_ctl_logs_menu_only(ctl):
    sock, run, calls = ctl
    assert http(sock, "GET", "/logs?what=app&n=50")[0] == 200
    assert calls() == ["podman logs --tail 50 dev-app"]
    assert http(sock, "GET", "/logs?what=/etc/passwd")[0] == 400
    assert http(sock, "GET", "/logs?what=app&n=99999999")[0] == 200 and calls()[-1] == "podman logs --tail 5000 dev-app"
    assert http(sock, "GET", "/logs?what=app&n=1;id")[0] == 400
    assert http(sock, "POST", "/shell", {"cmd": "id"})[0] == 404
    assert len(calls()) == 2


def test_ctl_restart_is_fixed(ctl):
    sock, run, calls = ctl
    assert http(sock, "POST", "/restart", {"anything": "ignored"})[0] == 200
    assert calls() == ["podman restart -t 5 dev-app"]


def test_ctl_socket_is_private(ctl):
    sock, _, _ = ctl
    assert oct(os.stat(sock).st_mode & 0o777) == "0o600"


def test_gate_trusted_preset_one_click_not_mail(gate):
    ask, ui, _ = gate
    st, b = http(ui, "GET", "/policy?session=p1")
    assert st == 200 and "mail_send" not in b["presets"]["trusted"] and "br_click" in b["presets"]["trusted"]
    assert http(ui, "POST", "/preset", {"session": "p1", "preset": "trusted"})[0] == 403        # needs header/origin
    assert http(ask, "POST", "/preset", {"session": "p1", "preset": "trusted"}, OK)[0] == 404   # never from the agent side
    st, b = http(ui, "POST", "/preset", {"session": "p1", "preset": "trusted"}, OK)
    assert st == 200 and all(b["auto"][t] for t in ("br_click", "br_type", "br_press", "ws_install", "ws_make_images",
                                                       "ws_make_video", "ws_video")) and not b["auto"]["mail_send"]
    for tool in ("br_type", "ws_install", "ws_video"):
        assert http(ask, "POST", "/ask", {"tool": tool, "session": "p1", "summary": "x"})[1]["allow"] is True
    st, b = http(ui, "POST", "/preset", {"session": "p1", "preset": "trusted", "on": False}, OK)
    assert st == 200 and not any(b["auto"].values())
    assert http(ui, "POST", "/preset", {"session": "p1", "preset": "everything"}, OK)[0] == 400
