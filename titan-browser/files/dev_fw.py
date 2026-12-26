"""dev_fw.py - the DEV Odysseus pod's firewall (run by the launcher in a short-lived container of the dev pod).

The dev pod runs Claude Code's live, sandbox-writable source. It keeps normal internet access (web search, web_fetch,
model downloads: Odysseus pins its own DNS answers, so a proxy wouldn't do), but nothing in it may reach titan, the
LAN or any other non-public address. Rootless podman gives a container NET_ADMIN over its pod's network namespace
only (not over titan's), so this container installs an nftables output filter in the pod's namespace and exits; the
app containers have no NET_ADMIN and can't change it. The rules are gone with the pod, and the launcher always
creates the dev pod fresh, with this run first, before any other container of the pod starts.

Allowed: loopback inside the pod (app <-> searxng/chroma/bridges; that's the pod's own lo, not titan's), replies on
connections opened from outside (nginx -> the published app port: pasta may deliver those from titan's mapped address,
so the app's answers must pass), DNS (port 53) to any address, every public address. Nothing in the pod can OPEN a
connection to a private address. Dropped: all private/special IPv4 and IPv6 ranges, which includes titan
itself as seen from the pod (pasta's gateway / mapped host addresses) and the LAN. Locally dropped packets fail at
connect() with EPERM, which the self-test below checks; it exits non-zero (the launcher then refuses to start
dev) if the rules didn't load or a private address is still reachable.
"""
import errno
import socket
import subprocess
import sys

V4_BLOCK = ["0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
            "192.0.0.0/24", "192.0.2.0/24", "192.88.99.0/24", "192.168.0.0/16", "198.18.0.0/15",
            "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4"]
V6_BLOCK = ["::/128", "::1/128", "::ffff:0:0/96", "64:ff9b::/96", "64:ff9b:1::/48", "100::/64", "2001:db8::/32",
            "fc00::/7", "fe80::/10", "fec0::/10", "ff00::/8"]
TABLE = "titan_devfw"


def ruleset():
    return f"""table inet {TABLE} {{
  chain out {{
    type filter hook output priority filter; policy accept;
    oifname "lo" accept
    ct state established,related accept
    meta l4proto {{ udp, tcp }} th dport 53 accept
    ip daddr {{ {", ".join(V4_BLOCK)} }} counter drop
    ip6 daddr {{ {", ".join(V6_BLOCK)} }} counter drop
  }}
}}
"""


def gateways():
    """default gateways of the pod (pasta: titan's own gateway address, mapped to titan)"""
    out = []
    for fam in ("-4", "-6"):
        try:
            r = subprocess.run(["ip", fam, "route", "show", "default"], capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            continue
        for line in r.stdout.splitlines():
            p = line.split()
            if "via" in p:
                out.append(p[p.index("via") + 1])
    return out


def blocked(addr, port, connect=None):
    """True if connecting is refused by the local filter (EPERM/EACCES)."""
    fam = socket.AF_INET6 if ":" in addr else socket.AF_INET
    if connect is None:
        def connect(a, p):
            s = socket.socket(fam, socket.SOCK_STREAM)
            s.settimeout(3)
            try:
                s.connect((a, p))
            finally:
                s.close()
    try:
        connect(addr, port)
    except PermissionError:
        return True
    except OSError as e:
        return e.errno in (errno.EPERM, errno.EACCES)
    return False


PROBES = [("10.0.0.1", 80), ("172.16.0.1", 80), ("192.168.0.1", 80), ("192.168.1.1", 443), ("169.254.1.2", 80),
          ("169.254.169.254", 80), ("100.64.0.1", 80), ("fe80::1", 80), ("fd00::1", 80)]


def selftest(gws, connect=None, log=print):
    ok = True
    for addr, port in [(g, 80) for g in gws] + [(g, 22) for g in gws] + PROBES:
        if "%" in addr:
            continue
        b = blocked(addr, port, connect)
        log(f"dev_fw: {addr}:{port} {'blocked' if b else 'REACHABLE'}")
        ok = ok and b
    return ok


def main():
    r = subprocess.run(["nft", "-f", "-"], input=ruleset(), text=True, capture_output=True)
    if r.returncode != 0:
        print("dev_fw: nft failed:", r.stderr.strip(), file=sys.stderr)
        return 1
    listed = subprocess.run(["nft", "list", "table", "inet", TABLE], capture_output=True, text=True)
    if listed.returncode != 0 or "drop" not in listed.stdout:
        print("dev_fw: rules not in place", file=sys.stderr)
        return 1
    if not selftest(gateways()):
        print("dev_fw: a private address is reachable - refusing", file=sys.stderr)
        return 1
    print("dev_fw: firewall in place (titan, LAN and private ranges blocked; public internet + DNS open)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
