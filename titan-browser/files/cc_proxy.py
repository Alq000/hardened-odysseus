"""cc_proxy: the only way out of the Claude Code sandbox.

An HTTPS (CONNECT) proxy that lets through only:
  * port 443,
  * host names on the allow list (exact, or "*.example.com" for subdomains),
  * hosts whose every DNS answer is a public internet address (never localhost, the LAN, titan, link-local,
    the container networks), connecting to the checked address itself so a second DNS answer can't swap it.
Plain-HTTP requests are refused. Every decision is logged (one line) to stderr: `cc log` shows them.

usage: python3 -I cc_proxy.py LISTEN_HOST PORT ALLOWFILE
The allow file is re-read when it changes (one host per line, # comments).
"""
import asyncio, ipaddress, os, socket, sys, time

LISTEN, PORT, ALLOWFILE = sys.argv[1], int(sys.argv[2]), sys.argv[3]
MAX_CONN = 256
_allow, _mtime = set(), None
_sem = asyncio.Semaphore(MAX_CONN)


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, file=sys.stderr, flush=True)


def allowed(host):
    global _allow, _mtime
    try:
        m = os.stat(ALLOWFILE).st_mtime
    except OSError:
        m = None
    if m != _mtime:
        _mtime, new = m, set()
        try:
            for line in open(ALLOWFILE, encoding="utf-8"):
                line = line.split("#", 1)[0].strip().lower()
                if line:
                    new.add(line)
        except OSError:
            pass
        _allow = new
    h = host.lower().rstrip(".")
    if h in _allow:
        return True
    return any(p.startswith("*.") and h.endswith(p[1:]) and h != p[2:] for p in _allow)


def public(ip):
    a = ipaddress.ip_address(ip)
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_global and not a.is_multicast


async def pipe(r, w):
    try:
        while True:
            b = await r.read(65536)
            if not b:
                break
            w.write(b)
            await w.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        try:
            w.close()
        except Exception:
            pass


async def handle(cr, cw):
    async with _sem:
        peer = cw.get_extra_info("peername")
        try:
            head = await asyncio.wait_for(cr.readuntil(b"\r\n\r\n"), 15)
        except Exception:
            cw.close(); return
        first = head.split(b"\r\n", 1)[0].decode("latin-1", "replace")
        parts = first.split()
        if len(parts) != 3 or parts[0] != "CONNECT":
            log("DENY  not-https", first[:120])
            cw.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"); await cw.drain(); cw.close(); return
        target = parts[1]
        host, _, port = target.rpartition(":")
        host = host.strip("[]")
        if port != "443" or not host:
            log("DENY  port", target)
            cw.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"); await cw.drain(); cw.close(); return
        try:
            ipaddress.ip_address(host)
            log("DENY  raw-ip", host)   # only names on the list, never bare addresses
            cw.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"); await cw.drain(); cw.close(); return
        except ValueError:
            pass
        if not allowed(host):
            log("DENY  not-on-list", host)
            cw.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"); await cw.drain(); cw.close(); return
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError as e:
            log("FAIL  dns", host, e)
            cw.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n"); await cw.drain(); cw.close(); return
        ips = [i[4][0] for i in infos]
        if not ips or not all(public(ip) for ip in ips):
            log("DENY  non-public-address", host, ips)
            cw.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"); await cw.drain(); cw.close(); return
        sr = sw = None
        for ip in ips:
            try:
                sr, sw = await asyncio.wait_for(asyncio.open_connection(ip, 443), 15)
                break
            except Exception:
                continue
        if sw is None:
            log("FAIL  connect", host, ips)
            cw.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n"); await cw.drain(); cw.close(); return
        log("ALLOW", host)
        cw.write(b"HTTP/1.1 200 Connection Established\r\n\r\n"); await cw.drain()
        await asyncio.gather(pipe(cr, sw), pipe(sr, cw))


async def main():
    srv = await asyncio.start_server(handle, LISTEN, PORT)
    log(f"cc_proxy listening on {LISTEN}:{PORT}, allow list {ALLOWFILE}")
    async with srv:
        await srv.serve_forever()

asyncio.run(main())
