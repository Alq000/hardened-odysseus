"""The agent browser's egress with the container on --network none: br_proxy filters on titan behind a socket file
(`br_proxy.py unix SOCK`, started by the launcher), and inside the container serve() with BR_PROXY_SOCK only forwards
Chromium's 127.0.0.1:3128 to that socket. End to end on this machine: the real filter, the real forwarder.
Run: python3 -m pytest -q tests/test_br_proxy_unix.py"""
import asyncio, http.server, importlib.util, os, socket, subprocess, sys, threading, time
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")


def load():
    spec = importlib.util.spec_from_file_location("br_proxy_t", os.path.join(FILES, "br_proxy.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def ask(port, request):
    c = socket.create_connection(("127.0.0.1", port), timeout=10)
    c.sendall(request)
    data = b""
    while True:
        d = c.recv(65536)
        if not d:
            break
        data += d
    c.close()
    return data.decode("latin-1")


@pytest.fixture()
def chain(tmp_path, monkeypatch):
    """filter on a socket file + the in-container forwarder on a TCP port, on one event loop thread"""
    m = load()
    sock = str(tmp_path / "p.sock")
    port = free_port()
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    monkeypatch.setenv("BR_PROXY_SOCK", sock)
    run = lambda coro: asyncio.run_coroutine_threadsafe(coro, loop).result(10)
    filt = run(m.serve_unix(sock, log=lambda msg: None))
    fwd = run(m.serve(port))
    yield m, port, sock
    loop.call_soon_threadsafe(filt.close); loop.call_soon_threadsafe(fwd.close)


def test_socket_file_is_private(chain):
    m, port, sock = chain
    assert os.stat(sock).st_mode & 0o077 == 0                          # nobody else on titan can use it


@pytest.mark.parametrize("req,why", [
    (b"GET http://127.0.0.1/ HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n", "not a public internet address"),
    (b"CONNECT 192.168.1.1:443 HTTP/1.1\r\nHost: x\r\n\r\n", "not a public internet address"),
    (b"CONNECT 169.254.169.254:443 HTTP/1.1\r\nHost: x\r\n\r\n", "not a public internet address"),
    (b"CONNECT 1.1.1.1:22 HTTP/1.1\r\nHost: x\r\n\r\n", "Forbidden port"),
])
def test_forwarded_requests_are_filtered_on_the_host_side(chain, req, why):
    m, port, sock = chain
    r = ask(port, req)
    assert r.startswith("HTTP/1.1 403") and why in r, r


def test_allowed_request_goes_through_forwarder_and_filter(chain, monkeypatch):
    m, port, sock = chain

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            b = b"public page"
            self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    up = srv.server_address[1]
    monkeypatch.setattr(m, "public", lambda ip: True)
    monkeypatch.setattr(m, "ALLOWED_PORTS", {80, 443, up})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = ask(port, f"GET http://127.0.0.1:{up}/ HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    finally:
        srv.shutdown()
    assert r.startswith("HTTP/1.0 200") or r.startswith("HTTP/1.1 200"), r
    assert r.endswith("public page")


def test_no_filter_running_means_no_way_out(tmp_path, monkeypatch):
    m = load()
    monkeypatch.setenv("BR_PROXY_SOCK", str(tmp_path / "missing.sock"))
    port = free_port()
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    asyncio.run_coroutine_threadsafe(m.serve(port), loop).result(10)
    r = ask(port, b"GET http://example.com/ HTTP/1.1\r\nHost: example.com\r\n\r\n")
    assert r.startswith("HTTP/1.1 502"), r                              # fails closed


def test_command_line_mode_serves_a_socket(tmp_path):
    sock = str(tmp_path / "cli.sock")
    p = subprocess.Popen([sys.executable, "-I", os.path.join(FILES, "br_proxy.py"), "unix", sock],
                         stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            if os.path.exists(sock):
                break
            time.sleep(0.05)
        c = socket.socket(socket.AF_UNIX); c.settimeout(10); c.connect(sock)
        c.sendall(b"CONNECT 10.0.0.1:443 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert c.recv(4096).startswith(b"HTTP/1.1 403")
        c.close()
    finally:
        p.terminate(); p.wait(5)
