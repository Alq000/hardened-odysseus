"""dev_fw.py (the dev pod's firewall): the nftables rules and the self-test that refuses to start dev if a private
address is reachable. nft itself only runs on titan (inside the dev pod); here the rule text and the logic."""
import errno, ipaddress, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "files"))
import dev_fw as F


def test_rules_drop_every_private_range_and_keep_lo_dns_public():
    r = F.ruleset()
    assert 'oifname "lo" accept' in r and "th dport 53 accept" in r and r.count("drop") == 2
    assert r.index("dport 53") < r.index("drop")                # DNS before the drops
    assert "ct state established,related accept" in r           # nginx's connections to the app get their answers
    assert r.index("established") < r.index("drop")
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "127.0.0.0/8",
                "fc00::/7", "fe80::/10", "::ffff:0:0/96", "::1/128"):
        assert net in r
    for net in F.V4_BLOCK + F.V6_BLOCK:
        ipaddress.ip_network(net)                                 # all valid networks


def test_every_probe_address_is_inside_a_blocked_range():
    nets = [ipaddress.ip_network(n) for n in F.V4_BLOCK + F.V6_BLOCK]
    for addr, _ in F.PROBES:
        a = ipaddress.ip_address(addr)
        assert any(a.version == n.version and a in n for n in nets), addr


def test_public_addresses_are_not_blocked():
    nets = [ipaddress.ip_network(n) for n in F.V4_BLOCK + F.V6_BLOCK]
    for addr in ("1.1.1.1", "151.101.0.223", "140.82.112.3", "2606:4700:4700::1111"):
        a = ipaddress.ip_address(addr)
        assert not any(a.version == n.version and a in n for n in nets), addr


def test_selftest_passes_only_when_everything_private_is_refused():
    def all_blocked(a, p):
        raise PermissionError(errno.EPERM, "Operation not permitted")
    lines = []
    assert F.selftest(["192.168.1.1"], all_blocked, lines.append)
    assert any("192.168.1.1:80 blocked" in l for l in lines)

    def gateway_open(a, p):
        if a == "192.168.1.1":
            return None                                            # connected: the filter is missing
        raise PermissionError(errno.EPERM, "x")
    lines = []
    assert not F.selftest(["192.168.1.1"], gateway_open, lines.append)
    assert any("REACHABLE" in l for l in lines)


def test_refused_or_timeout_is_not_mistaken_for_blocked():
    def refused(a, p):
        raise ConnectionRefusedError(errno.ECONNREFUSED, "refused")   # a real host answered: NOT our filter
    assert not F.blocked("10.0.0.1", 80, refused)

    def timeout(a, p):
        raise TimeoutError("timed out")
    assert not F.blocked("10.0.0.1", 80, timeout)
