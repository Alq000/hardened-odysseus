"""br_proxy.py - the agent browser's only way out: a small HTTP/CONNECT proxy.

Chromium is started with --proxy-server pointing at 127.0.0.1:3128 in its container (and <-loopback> so even
localhost goes through it). Every request is resolved by the proxy, and only to public internet addresses on ports
80/443; the connection is then made to the exact address that was checked, so DNS tricks (rebinding) cannot reach
titan, your LAN, localhost, link-local, CGNAT or any other non-public range.

Where it runs: the launcher starts it on titan, as you, on a socket file (`br_proxy.py unix SOCK`), and the browser
container has NO network: with BR_PROXY_SOCK set, serve() inside the container only forwards 127.0.0.1:3128 to that
socket. So even code running inside the container (a renderer exploit plus a sandbox escape, or a Chromium
proxy-bypass bug) has no path out except this filter. Without BR_PROXY_SOCK it filters in-process (old layout).
"""
import asyncio
import ipaddress
import os
import socket

ALLOWED_PORTS = {80, 443}
MAX_HEAD = 64 * 1024


LIST = os.environ.get("BR_PROXY_LIST", "/config/no-agent.txt")
_rules = {"mtime": None, "rules": {}}


def rules():
    """domain -> rule ('no-account' / 'human-signup' / 'block') from the user's no-agent.txt (re-read on change)."""
    try:
        m = os.stat(LIST).st_mtime_ns
    except OSError:
        return {}
    if m != _rules["mtime"]:
        r = {}
        with open(LIST, encoding="utf-8") as f:
            for line in f:
                parts = line.split("#", 1)[0].split()
                if len(parts) >= 2 and parts[1] in ("no-account", "human-signup", "block"):
                    r[parts[0].lower().strip(".")] = parts[1]
        _rules.update(mtime=m, rules=r)
    return _rules["rules"]


def rule_for(host):
    host = host.lower().strip(".")
    rs = rules()
    labels = host.split(".")
    for i in range(len(labels)):           # most specific match first: mail.google.com, then google.com
        r = rs.get(".".join(labels[i:]))
        if r:
            return r
    return None


def public(ip):
    a = ipaddress.ip_address(ip)
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_global and not a.is_multicast and not a.is_reserved


async def resolve(host, port):
    try:
        ipaddress.ip_address(host.strip("[]"))
        infos = [(None, None, None, None, (host.strip("[]"), port))]
    except ValueError:
        loop = asyncio.get_running_loop()
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips = []
    for info in infos:
        ip = info[4][0]
        if ip not in ips:
            ips.append(ip)
    good = [ip for ip in ips if public(ip)]
    return good, ips


async def pipe(r, w):
    try:
        while True:
            data = await r.read(65536)
            if not data:
                break
            w.write(data)
            await w.drain()
    except (ConnectionError, asyncio.CancelledError, OSError):
        pass
    finally:
        try:
            w.close()
        except Exception:
            pass


async def reply(w, code, text):
    body = (text + "\n").encode()
    w.write(f"HTTP/1.1 {code} {text}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n".encode() + body)
    try:
        await w.drain()
    finally:
        w.close()


def split_hostport(hp, default):
    if hp.startswith("["):
        host, _, rest = hp[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
    else:
        host, _, port = hp.rpartition(":") if hp.count(":") == 1 else (hp, "", "")
    return host, int(port) if port else default


async def handle(cr, cw, log):
    try:
        head = await asyncio.wait_for(cr.readuntil(b"\r\n\r\n"), 30)
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, ConnectionError):
        cw.close()
        return
    if len(head) > MAX_HEAD:
        return await reply(cw, 431, "Request Header Fields Too Large")
    lines = head.decode("latin-1").split("\r\n")
    try:
        method, target, version = lines[0].split(" ", 2)
    except ValueError:
        return await reply(cw, 400, "Bad Request")
    if method.upper() == "CONNECT":
        host, port = split_hostport(target, 443)
    else:
        if not target.lower().startswith("http://"):
            return await reply(cw, 400, "Bad Request")
        rest = target[7:]
        hostport, slash, path = rest.partition("/")
        host, port = split_hostport(hostport, 80)
        path = "/" + path if slash else "/"
    if rule_for(host) == "block":
        log(f"blocked {host} (no-agent.txt)")
        return await reply(cw, 403, "Forbidden: blocked in no-agent.txt")
    if port not in ALLOWED_PORTS:
        log(f"blocked {host}:{port} (port)")
        return await reply(cw, 403, "Forbidden port")
    try:
        good, all_ips = await resolve(host, port)
    except OSError:
        return await reply(cw, 502, "DNS failure")
    if not good:
        log(f"blocked {host}:{port} -> {all_ips} (not public)")
        return await reply(cw, 403, "Forbidden: not a public internet address")
    try:
        ur, uw = await asyncio.wait_for(asyncio.open_connection(good[0], port), 20)
    except (OSError, asyncio.TimeoutError):
        return await reply(cw, 502, "Bad Gateway")
    if method.upper() == "CONNECT":
        cw.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await cw.drain()
    else:
        out = [f"{method} {path} {version}"]
        for line in lines[1:]:
            if not line:
                continue
            name = line.split(":", 1)[0].strip().lower()
            if name in ("proxy-connection", "connection", "keep-alive", "proxy-authorization"):
                continue
            out.append(line)
        out.append("Connection: close")
        uw.write(("\r\n".join(out) + "\r\n\r\n").encode("latin-1"))
        await uw.drain()
    await asyncio.gather(pipe(cr, uw), pipe(ur, cw))


async def forward(cr, cw, sock_path):
    """inside the network-less container: one connection from Chromium -> the filtering proxy's socket file"""
    try:
        ur, uw = await asyncio.open_unix_connection(sock_path)
    except OSError:
        try:
            await asyncio.wait_for(cr.read(MAX_HEAD), 2)                  # take the request, then say why
        except (asyncio.TimeoutError, ConnectionError):
            pass
        return await reply(cw, 502, "Bad Gateway: the browser proxy is not running")
    await asyncio.gather(pipe(cr, uw), pipe(ur, cw))


async def serve(port, log=print):
    sock = os.environ.get("BR_PROXY_SOCK")
    if sock:
        return await asyncio.start_server(lambda r, w: forward(r, w, sock), "127.0.0.1", port)
    server = await asyncio.start_server(lambda r, w: handle(r, w, log), "127.0.0.1", port, limit=MAX_HEAD + 1024)
    return server


async def serve_unix(path, log=print):
    if os.path.lexists(path):
        os.unlink(path)
    old = os.umask(0o077)
    try:
        return await asyncio.start_unix_server(lambda r, w: handle(r, w, log), path, limit=MAX_HEAD + 1024)
    finally:
        os.umask(old)


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 3 or sys.argv[1] != "unix":
        sys.exit("usage: br_proxy.py unix SOCKET_PATH")

    async def main():
        server = await serve_unix(sys.argv[2], log=lambda m: print("br_proxy:", m, file=sys.stderr, flush=True))
        async with server:
            await server.serve_forever()
    asyncio.run(main())
