"""ws_install egress: the build container has NO network; its only way out is a proxy that reaches public internet
addresses on ports 80/443 (br_proxy's rules, names resolved and checked on the host side).
The end-to-end tests run the real wrapper, forwarder and proxy on this machine (no podman): blocked targets get 403,
and with the address check opened up for a local test server the chain delivers the page.
Run: python3 -m pytest -q tests/test_ws_install_proxy.py"""
import http.server, importlib.util, os, socket, subprocess, sys, threading
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("WS_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("WS_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("WS_SHOW", str(tmp_path / "show"))
    monkeypatch.setenv("WS_PODMAN", os.path.join(HERE, "fake_podman.py"))
    monkeypatch.setattr(sys, "argv", ["ws_mcp.py", str(tmp_path / "ws.sock")])
    monkeypatch.syspath_prepend(FILES)                       # ws_mcp imports br_proxy from its own folder, as on titan
    spec = importlib.util.spec_from_file_location("ws_mcp_proxy", os.path.join(FILES, "ws_mcp.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "PROXY_PORT_IN", free_port())
    calls, seen = [], {}

    def fake_pod(*argv, timeout=None):
        """'run' executes the container's command here: the proxy mount is used at its host path."""
        calls.append(argv)
        if argv[0] != "run":
            return 0, ""
        a = list(argv)
        mounts = [a[i + 1] for i, x in enumerate(a) if x == "-v"]
        px_host = next(v.split(":")[0] for v in mounts if v.endswith(":" + m.PROXY_MNT))
        seen["pxdir_listing"] = sorted(os.listdir(px_host))
        i = a.index("bash")
        wrap = a[i + 2].replace(m.PROXY_MNT, px_host)
        # like the container's end: when the command is done, everything it left running (the forwarder) dies
        logf = os.path.join(str(tmp_path), "run.log")
        with open(logf, "w") as lf:
            p = subprocess.Popen(["bash", "-c", wrap, "install", a[i + 4]], stdout=lf, stderr=subprocess.STDOUT,
                                 start_new_session=True)
            try:
                rc = p.wait(timeout=60)
            finally:
                try:
                    os.killpg(p.pid, 9)
                except ProcessLookupError:
                    pass
        return rc, open(logf).read()
    monkeypatch.setattr(m, "pod", fake_pod)
    monkeypatch.setattr(m, "gate_ask", lambda session, text: (seen.setdefault("ask", text) and True, "", 0))
    monkeypatch.setattr(m, "touch", lambda *a, **k: None)
    monkeypatch.setattr(m, "load_state", lambda env: {})
    return m, calls, seen, tmp_path


def run_args(calls):
    return next(c for c in calls if c[0] == "run")


def test_build_container_has_no_network_and_only_the_proxy_mount(ws):
    m, calls, seen, tmp = ws
    out, failed = m.install("env1", "true", None)
    assert not failed, out
    a = run_args(calls)
    assert a[a.index("--network") + 1] == "none" and "pasta" not in a
    assert not any(x in ("-e", "--env", "--env-file") for x in a)       # proxy vars are not saved into the image
    mounts = [a[i + 1] for i, x in enumerate(a) if x == "-v"]
    assert len(mounts) == 2 and mounts[0].endswith(":/work:ro") and mounts[1].endswith(":" + m.PROXY_MNT)
    assert seen["pxdir_listing"] == ["fwd.py", "proxy.sock"]
    assert not os.path.exists(mounts[1].split(":")[0])                 # socket folder removed afterwards
    assert "public internet only" in seen["ask"]                       # the approval card says what it gets


@pytest.mark.parametrize("target,why", [
    ("http://127.0.0.1/", "not a public internet address"),            # titan itself
    ("https://localhost/", "403"),                                     # by name, via CONNECT
    ("http://192.168.1.1/", "not a public internet address"),          # the LAN
    ("http://10.0.0.1/", "not a public internet address"),
    ("http://169.254.169.254/latest/meta-data/", "not a public internet address"),
    ("http://1.1.1.1:22/", "Forbidden port"),                         # public, but not 80/443
])
def test_private_targets_and_other_ports_are_refused(ws, target, why):
    m, calls, seen, tmp = ws
    t = target.format(port=free_port())
    out, failed = m.install("env1", f"curl -sS --max-time 10 {t}; exit 1", None)
    assert failed and why in out, out
    assert "only the public internet on ports 80/443" in out             # the hint explains it


def test_https_connect_to_a_private_address_is_refused(ws):
    m, calls, seen, tmp = ws
    out, failed = m.install("env1", "curl -sS --max-time 10 https://10.1.2.3/ ; exit 1", None)
    assert failed and "403" in out, out


def test_allowed_target_goes_through_the_whole_chain(ws, monkeypatch):
    m, calls, seen, tmp = ws
    import br_proxy
    monkeypatch.setattr(br_proxy, "public", lambda ip: True)          # treat the local test server as "public"
    monkeypatch.setattr(br_proxy, "ALLOWED_PORTS", {80, 443, None})

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"hello from the internet\n"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    monkeypatch.setattr(br_proxy, "ALLOWED_PORTS", {80, 443, port})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        out, failed = m.install("env1", f"curl -sS --max-time 10 http://127.0.0.1:{port}/", None)
    finally:
        srv.shutdown()
    assert not failed and "hello from the internet" in out, out
