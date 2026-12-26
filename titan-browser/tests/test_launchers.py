"""The launchers (odysseus, cc) run against fake podman/nginx/ip/nvidia-smi/python3 (tests/fakebin.py), which
record every call. Checked:
  - the exact commands, real and dev mode (and phone mode), against tests/golden/*.txt. After an intended change:
        UPDATE_GOLDEN=1 python3 -m pytest -q tests/test_launchers.py    then read the golden diff before committing;
  - podman rules that broke things before:
      R1  a container that joins a pod (--pod) must not set --userns (the pod owns the user namespace);
      R2  --userns keep-id starts the container as uid 1000, not root: one whose image starts as root and drops
          privileges itself (it asks for SETUID/SETGID/CHOWN capabilities) must say --user explicitly;
      R3  keep-id together with a GPU (CDI --device nvidia.com/gpu=...) fails in crun;
  - the phone server listens on the WireGuard address only, allows only the listed peers, and needs the login.
Run:  python3 -m pytest -q /work/titan-browser/tests/test_launchers.py"""
import json, os, re, shlex, shutil, stat, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")
GOLDEN = os.path.join(HERE, "golden")

# Known breaks of the rules above in the CURRENT code, each needing the user's decision (see the evidence README).
# A new break anywhere else fails the test.
KNOWN = {
    ("R1", "dev-app"): "dev app: --userns keep-id with --pod (only hit when the dev pod is created fresh)",
    ("R2", "dev-app"): "dev app: keep-id + SETUID/SETGID caps without --user",
    ("R3", "cc-gpu"): "cc GPU workbench: keep-id + nvidia.com/gpu=all - in use and working on titan since 12-24",
}


@pytest.fixture()
def env(tmp_path):
    home = tmp_path / "home"; home.mkdir()
    fake = tmp_path / "fake"; fake.mkdir()
    bin_ = tmp_path / "bin"; bin_.mkdir()
    for t in ("podman", "nginx", "ip", "nvidia-smi", "python3", "odysseus", "shellcheck", "less"):
        w = bin_ / t
        w.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(os.path.join(HERE, "fakebin.py"))} {t} "$@"\n')
        w.chmod(0o755)
    seccomp = tmp_path / "seccomp.json"
    seccomp.write_text(json.dumps({"syscalls": [{"names": ["chroot", "setns", "read"], "action": "SCMP_ACT_ERRNO"}]}))
    e = {"HOME": str(home), "PATH": f"{bin_}:/usr/bin:/bin", "FAKE_LOG": str(fake / "log.jsonl"), "FAKE_DIR": str(fake),
         "FAKE_REAL_PY": sys.executable, "ODY_SHARE": FILES, "ODY_SECCOMP_DEFAULT": str(seccomp), "LANG": "C.UTF-8",
         "XDG_RUNTIME_DIR": str(tmp_path / "run")}
    # what an installed titan has: the real instance initialized, the speed bar, the dev copies for cc
    app = home / ".local/share/odysseus"; app.mkdir(parents=True)
    (app / "initialized").touch(); (app / "image").write_text("localhost/odysseus:abc1234-p123456\n")
    (home / ".local/share/odysseus-nginx").mkdir(parents=True)
    (home / ".local/share/odysseus-nginx/bar.js").write_text("//")
    (home / "cc/work/odysseus").mkdir(parents=True)
    (home / "cc/work/titan-browser/files").mkdir(parents=True)
    (home / "cc/work/titan-browser/files/bar.js").write_text("//")
    return {"env": e, "home": home, "fake": fake, "tmp": tmp_path}


def run(env, argv, extra=None, script="odysseus"):
    e = dict(env["env"], **(extra or {}))
    p = subprocess.run(["bash" if script == "cc" else "sh", os.path.join(FILES, script)] + argv, env=e,
                       capture_output=True, text=True, timeout=60)
    calls = [json.loads(l) for l in open(env["env"]["FAKE_LOG"])] if os.path.exists(env["env"]["FAKE_LOG"]) else []
    return p, calls


def norm(env, s):
    s = s.replace(str(env["home"]), "~").replace(str(env["tmp"]), "$TMP").replace(FILES, "$SHARE")
    return re.sub(r"memlock=-?\d+:-?\d+", "memlock=$ML:$ML", s)       # ulimit -Hl of the machine running the test


def transcript(env, calls):
    """podman in call order (all foreground); nginx and the background services sorted (they race each other)."""
    pod = [norm(env, shlex.join(["podman"] + c["argv"])) for c in calls if c["tool"] == "podman"]
    rest = sorted(norm(env, shlex.join([c["tool"]] + c["argv"])) for c in calls if c["tool"] != "podman")
    return "\n".join(pod + ["# --- other calls (sorted)"] + rest) + "\n"


def golden(name, text):
    path = os.path.join(GOLDEN, name + ".txt")
    if os.environ.get("UPDATE_GOLDEN") == "1" or not os.path.exists(path):
        os.makedirs(GOLDEN, exist_ok=True)
        open(path, "w").write(text)
        if os.environ.get("UPDATE_GOLDEN") != "1":
            pytest.fail(f"no golden file yet: wrote {path} - read it, then run again")
    want = open(path).read()
    if text != want:
        import difflib
        d = "".join(difflib.unified_diff(want.splitlines(True), text.splitlines(True), "golden", "now"))
        pytest.fail(f"the commands changed ({name}); if intended: UPDATE_GOLDEN=1 and review\n{d}")


def name_of(argv):
    return argv[argv.index("--name") + 1] if "--name" in argv else "?"


def rule_breaks(calls):
    out = set()
    for c in calls:
        a = c["argv"]
        if c["tool"] != "podman" or a[:1] != ["run"]:
            continue
        joined = " ".join(a)
        userns = next((a[i + 1] for i, x in enumerate(a) if x == "--userns"), None)
        n = name_of(a)
        if "--pod" in a and userns:
            out.add(("R1", n))
        caps = " ".join(a[i + 1] for i, x in enumerate(a) if x == "--cap-add")
        if userns and userns.startswith("keep-id") and re.search(r"SETUID|SETGID|CHOWN", caps) and "--user" not in a:
            out.add(("R2", n))
        if userns and userns.startswith("keep-id") and re.search(r"--device nvidia\.com/gpu", joined):
            out.add(("R3", n))
    return out


def check_rules(calls):
    breaks = rule_breaks(calls)
    new = {b for b in breaks if b not in KNOWN}
    assert not new, f"podman rule broken: {sorted(new)}"
    return breaks


# ---------------------------------------------------------------------------------------------------------- odysseus
def test_real_start_exact_commands(env):
    p, calls = run(env, ["start"])
    assert p.returncode == 0, p.stderr
    golden("odysseus-start-real", transcript(env, calls))
    assert check_rules(calls) == set()                       # the real instance breaks no rule
    conf = open(env["fake"] / "nginx.conf").read()
    assert re.findall(r"^\s*listen (\S+);", conf, re.M) == ["127.0.0.1:7001"]
    assert "phone access" not in p.stdout                    # off without phone.env
    last = [c["argv"] for c in calls if c["tool"] == "podman"][-1]
    assert last == ["rm", "-f", "-t", "5", "ody-browser"]   # the stop trap reaches br_stop (it used to abort before)


def test_dev_start_exact_commands(env):
    p, calls = run(env, ["start"], {"ODY_DEV": "1"})
    assert p.returncode == 0, p.stderr
    golden("odysseus-start-dev", transcript(env, calls))
    check_rules(calls)
    conf = open(env["fake"] / "nginx.conf").read()
    assert sorted(re.findall(r"^\s*listen (\S+);", conf, re.M)) == ["127.0.0.2:7101", f"unix:{env['home']}/cc/dev/web/web.sock"]
    app = next(c["argv"] for c in calls if c["tool"] == "podman" and "--name" in c["argv"] and name_of(c["argv"]) == "dev-app")
    assert "AUTH_ENABLED=false" in app and not any(str(env["home"] / ".local/share/odysseus/data") in x for x in app)


def test_dev_instance_never_touches_real_data(env):
    _, calls = run(env, ["start"], {"ODY_DEV": "1"})
    real = str(env["home"] / ".local/share/odysseus")
    for c in calls:
        for x in c["argv"]:
            assert not (real + "/") in x and x != real, (c, x)


def test_existing_pod_is_started_not_recreated(env):
    _, calls = run(env, ["start"], {"FAKE_POD_EXISTS": "1"})
    pods = [c["argv"][:2] for c in calls if c["tool"] == "podman" and c["argv"][:1] == ["pod"]]
    assert ["pod", "start"] in pods and ["pod", "create"] not in pods


def test_dev_refuses_other_commands(env):
    p, calls = run(env, ["init"], {"ODY_DEV": "1"})
    assert p.returncode != 0 and "only knows" in p.stderr and calls == []


def host_map(conf):
    m = re.search(r"map \$http_host \$ody_host_ok \{ default 0; (.*?) \}", conf)
    assert m, "no Host allow-list map"
    return sorted(re.findall(r"'([^']+)' 1;", m.group(1)))


@pytest.mark.parametrize("mode,extra,hosts", [
    ("real", {}, ["127.0.0.1:7001", "localhost:7001"]),
    ("dev", {"ODY_DEV": "1"}, ["127.0.0.2:7101", "dev:7101", "localhost:7101"]),
])
def test_only_our_host_names_reach_the_server(env, mode, extra, hosts):
    """DNS rebinding: a site that points its own name at 127.0.0.1 must get 421, not the overlay endpoints."""
    p, _ = run(env, ["start"], extra)
    assert p.returncode == 0, p.stderr
    conf = open(env["fake"] / "nginx.conf").read()
    assert host_map(conf) == sorted(hosts)
    servers = conf.split("  server {")[1:]
    assert servers and all("if ($ody_host_ok = 0) { return 421; }" in s for s in servers)


# ------------------------------------------------------------------------------------------------------------ phone
def phone(env, text, mode=0o600):
    d = env["home"] / ".config/odysseus"; d.mkdir(parents=True, exist_ok=True)
    f = d / "phone.env"; f.write_text(text); f.chmod(mode)


WG = {"FAKE_WG_ADDR": "10.7.0.1/24", "FAKE_WG_IF": "wg0"}


def test_phone_server_binds_the_wireguard_address_only(env):
    phone(env, "PHONE_IF=wg0\nPHONE_PEERS=10.7.0.2/32\n")
    p, calls = run(env, ["start"], WG)
    assert p.returncode == 0, p.stderr
    assert "phone access ON at http://10.7.0.1:7001" in p.stdout
    golden("odysseus-start-real-phone", transcript(env, calls))
    conf = open(env["fake"] / "nginx.conf").read()
    # every listen in the whole config: loopback and the WireGuard address, never a wildcard, LAN or IPv6 any
    assert sorted(re.findall(r"^\s*listen (\S+);", conf, re.M)) == ["10.7.0.1:7001", "127.0.0.1:7001"]
    assert not re.search(r"listen\s+(\*|0\.0\.0\.0|\[::\]|7001)", conf)
    srv = conf[conf.index("listen 10.7.0.1:7001"):]
    assert "10.7.0.1:7001" in host_map(conf) and "if ($ody_host_ok = 0) { return 421; }" in srv
    assert re.search(r"allow 10\.7\.0\.2/32;\s*deny all;", srv)
    for loc in ("bar.js", "metrics", "vmetrics", "browser/frame", "browser/state", "gate/"):   # login everywhere
        line = next(l for l in srv.splitlines() if "location" in l and loc in l)
        assert "auth_request /__titan_auth" in line, line
    app = next(c["argv"] for c in calls if c["tool"] == "podman" and name_of(c["argv"]) == "ody-app")
    assert "AUTH_ENABLED=true" in app and any(x.startswith("ALLOWED_ORIGINS=") and "http://10.7.0.1:7001" in x for x in app)


@pytest.mark.parametrize("text,mode,extra,msg", [
    ("PHONE_IF=wg0\nPHONE_PEERS=10.7.0.2/32\n", 0o644, WG, "must be chmod 600"),
    ("PHONE_IF=wg0\nPHONE_PEERS=10.7.0.2/32\nPHONE_IF=$(touch /tmp/pwn)\n", 0o600, WG, "only PHONE_IF"),
    ("PHONE_IF=wg0\nPHONE_PEERS=192.168.1.0/24\n", 0o600, WG, "not inside the WireGuard network"),
    ("PHONE_IF=wg0\n", 0o600, WG, "PHONE_PEERS= missing"),
])
def test_phone_config_mistakes_stop_the_start(env, text, mode, extra, msg):
    phone(env, text, mode)
    p, calls = run(env, ["start"], extra)
    assert p.returncode != 0 and msg in p.stderr, p.stderr
    assert not any(c["tool"] == "podman" and c["argv"][:2] == ["pod", "create"] for c in calls)


def test_phone_off_when_wireguard_is_down(env):
    phone(env, "PHONE_IF=wg0\nPHONE_PEERS=10.7.0.2/32\n")
    p, _ = run(env, ["start"])                               # wg0 has no address
    assert p.returncode == 0 and "phone access OFF" in p.stdout
    conf = open(env["fake"] / "nginx.conf").read()
    assert re.findall(r"^\s*listen (\S+);", conf, re.M) == ["127.0.0.1:7001"]


def test_phone_never_in_dev(env):
    phone(env, "PHONE_IF=wg0\nPHONE_PEERS=10.7.0.2/32\n")
    p, _ = run(env, ["start"], dict(WG, ODY_DEV="1"))
    assert "10.7.0.1" not in open(env["fake"] / "nginx.conf").read()


# ---------------------------------------------------------------------------------------------------------------- cc
@pytest.fixture()
def ccenv(env):
    h = env["home"]
    (h / "cc/run").mkdir(parents=True); (h / "cc/run/gpu-lent").write_text("1766600000")
    (h / ".local/bin").mkdir(parents=True)
    (h / ".local/bin/glm53").write_text("COMMIT=597920a" + "0" * 33 + "\n")
    (h / "cc/proxy").mkdir(parents=True); (h / "cc/proxy/allow.txt").write_text("github.com\n")
    (h / ".local/share/cc").mkdir(parents=True)
    return env


def test_cc_gpu_start_exact_commands(ccenv):
    p, calls = run(ccenv, ["gpu-start", "glm53"], script="cc")
    assert p.returncode == 0, p.stderr
    golden("cc-gpu-start", transcript(ccenv, calls))
    assert check_rules(calls) == {("R3", "cc-gpu")}
    gpu = next(c["argv"] for c in calls if c["tool"] == "podman" and name_of(c["argv"]) == "cc-gpu")
    assert "--network" in gpu and gpu[gpu.index("--network") + 1].startswith("cc-net:") and "--dns" in gpu


def test_cc_gpu_start_refuses_when_not_lent(ccenv):
    os.unlink(ccenv["home"] / "cc/run/gpu-lent")
    p, calls = run(ccenv, ["gpu-start", "glm53"], script="cc")
    assert p.returncode != 0 and "not lent" in p.stderr
    assert not any(c["tool"] == "podman" and c["argv"][:1] == ["run"] for c in calls)


def test_cc_lend_refuses_busy_gpus(ccenv):
    os.unlink(ccenv["home"] / "cc/run/gpu-lent")
    p, _ = run(ccenv, ["gpu", "lend"], {"FAKE_GPU_APPS": "4242"}, script="cc")
    assert p.returncode != 0 and "in use" in p.stderr
    assert not (ccenv["home"] / "cc/run/gpu-lent").exists()


def test_cc_sandbox_start_exact_commands(ccenv):
    p, calls = run(ccenv, ["shell"], script="cc")
    assert p.returncode == 0, p.stderr
    golden("cc-up", transcript(ccenv, calls))
    check_rules(calls)
    main = next(c["argv"] for c in calls if c["tool"] == "podman" and name_of(c["argv"]) == "cc-main")
    assert "--dns" in main and main[main.index("--dns") + 1] == "none"
    assert main[main.index("--network") + 1].startswith("cc-net:")     # the internal network only
    assert not any(x.startswith(str(ccenv["home"] / ".local/share/odysseus")) for x in main)   # not your Odysseus
    net = [c["argv"] for c in calls if c["tool"] == "podman" and c["argv"][:2] == ["network", "create"]]
    assert net == []                                                   # they exist (fake): only checked


def test_rule_checker_catches_each_rule():
    def c(*a):
        return {"tool": "podman", "argv": ["run", "-d", "--name", "x"] + list(a) + ["img"]}
    assert rule_breaks([c("--pod", "p", "--userns", "keep-id")]) >= {("R1", "x")}
    assert rule_breaks([c("--userns", "keep-id", "--cap-add", "CHOWN,SETUID")]) == {("R2", "x")}
    assert rule_breaks([c("--userns", "keep-id", "--user", "0:0", "--cap-add", "SETUID")]) == set()
    assert rule_breaks([c("--userns", "keep-id:uid=1000", "--device", "nvidia.com/gpu=all")]) == {("R3", "x")}
    assert rule_breaks([c("--pod", "p", "--device", "nvidia.com/gpu=all")]) == set()


# ------------------------------------------------------------------------------------------------------ cc promote
@pytest.fixture()
def promo(ccenv):
    h = ccenv["home"]
    for d in ("cc/base/titan-browser", "cc/work/titan-browser"):
        (h / d / "tests").mkdir(parents=True, exist_ok=True)
        (h / d / "install").write_text("#!/bin/sh\necho INSTALLED\n")
        (h / d / "tests/run").write_text("#!/bin/sh\nexit 0\n")
    (h / "cc/work/titan-browser/files/new.py").write_text("x = 1\n")              # the change to promote
    (h / ".local/share/odysseus/src").mkdir(parents=True)
    return ccenv


def test_cc_promote_refuses_when_the_suite_fails(promo):
    p, calls = run(promo, ["promote"], {"FAKE_SUITE_RC": "1"}, script="cc")
    assert p.returncode != 0 and "REFUSED: the regression suite failed - nothing was installed" in p.stderr
    assert "Type yes" not in p.stdout                                  # never got to the question
    assert not any(c["tool"] == "odysseus" for c in calls)              # no stop / rebuild / recreate
    assert (promo["home"] / "cc/base/titan-browser/files").exists() is False   # pristine copy untouched


def test_cc_promote_refuses_on_shellcheck_findings(promo):
    p, calls = run(promo, ["promote"], {"FAKE_SHELLCHECK_RC": "1"}, script="cc")
    assert p.returncode != 0 and "REFUSED" in p.stderr
    assert not any(c["tool"] == "podman" and "/pkg/tests/run" in c["argv"] for c in calls)


def test_cc_promote_runs_the_suite_sandboxed_then_asks(promo):
    p = subprocess.run(["bash", os.path.join(FILES, "cc"), "promote"], env=dict(promo["env"]), input="no\n",
                       capture_output=True, text=True, timeout=60)
    calls = [json.loads(l) for l in open(promo["env"]["FAKE_LOG"])]
    s = next(c["argv"] for c in calls if c["tool"] == "podman" and "/pkg/tests/run" in c["argv"])
    assert s[s.index("--network") + 1] == "none" and "--read-only" in s and "ALL" in s
    vols = [s[i + 1] for i, x in enumerate(s) if x == "-v"]
    assert all(v.endswith(":ro") for v in vols) and len(vols) == 2       # package + Odysseus source, read-only
    assert "Type yes" in p.stdout and "not installed" in p.stderr
    assert not any(c["tool"] == "odysseus" for c in calls)
