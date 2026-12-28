"""The launchers (odysseus, cc) run against fake podman/nginx/ip/nvidia-smi/python3 (tests/fakebin.py), which
record every call. Checked:
  - the exact commands, real and dev mode (and phone mode), against tests/golden/*.txt. After an intended change:
        UPDATE_GOLDEN=1 python3 -m pytest -q tests/test_launchers.py    then read the golden diff before committing;
  - podman rules that broke things before, narrowed 12-26 to what titan's podman actually does (verified there:
    `devctl rebuild` removes the dev pod and creates it fresh with a keep-id app container that has SETUID/SETGID caps
    and no --user - it came up and has run since; the GPU workbench has run keep-id + nvidia.com/gpu=all since 12-24):
      R1  a container that joins a pod must not set a --userns other than keep-id (auto/host/nomap/private clash with
          the pod's user namespace; keep-id is verified to work);
      R2  --userns keep-id starts the container as the mapped uid, not root: an image that starts as root and drops
          privileges (asks for SETUID/SETGID/CHOWN) needs --user, unless it is told to run as exactly that uid
          (-e PUID=<the keep-id uid>), so it has nothing to drop;
      (R3 "keep-id + CDI GPU fails in crun" dropped: false on titan since 12-24, the cc-gpu workbench uses it daily)
  - the phone server listens on the WireGuard address only, allows only the listed peers, and needs the login.
Run:  python3 -m pytest -q /work/titan-browser/tests/test_launchers.py"""
import json, os, re, shlex, shutil, stat, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")
GOLDEN = os.path.join(HERE, "golden")

# Known breaks of the rules above in the CURRENT code, each needing the user's decision (see the evidence README).
# A new break anywhere else fails the test.
KNOWN = {}   # 12-26: R1/R2 narrowed and R3 dropped after verification on titan (see the top)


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
        userns = next((a[i + 1] for i, x in enumerate(a) if x == "--userns"), None)
        n = name_of(a)
        if "--pod" in a and userns and not userns.startswith("keep-id"):
            out.add(("R1", n))
        caps = " ".join(a[i + 1] for i, x in enumerate(a) if x == "--cap-add")
        kuid = re.search(r"uid=(\d+)", userns or "")
        kuid = kuid.group(1) if kuid else None
        told = kuid is not None and f"PUID={kuid}" in [a[i + 1] for i, x in enumerate(a) if x == "-e"]
        if userns and userns.startswith("keep-id") and re.search(r"SETUID|SETGID|CHOWN", caps) and "--user" not in a \
                and not told:
            out.add(("R2", n))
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


def test_dev_login_switch_turns_odysseus_auth_on_in_dev_only(env):
    """'cc dev-login on' leaves ~/cc/dev/login-on; the dev app then runs with Odysseus's login, like the real one"""
    (env["home"] / "cc/dev").mkdir(parents=True, exist_ok=True)
    (env["home"] / "cc/dev/login-on").touch()
    p, calls = run(env, ["start"], {"ODY_DEV": "1"})
    assert p.returncode == 0, p.stderr
    app = next(c["argv"] for c in calls if c["tool"] == "podman" and "--name" in c["argv"] and name_of(c["argv"]) == "dev-app")
    assert "AUTH_ENABLED=true" in app and "AUTH_ENABLED=false" not in app
    check_rules(calls)


def test_cc_dev_login_on_off_restarts_dev_with_the_flag(env):
    (env["home"] / "cc/dev").mkdir(parents=True, exist_ok=True)
    p, calls = run(env, ["dev-login", "on"], script="cc")
    assert p.returncode == 0, p.stderr
    assert (env["home"] / "cc/dev/login-on").exists()
    import time
    for _ in range(50):                                          # dev_up starts the launcher in the background
        calls = [json.loads(l) for l in open(env["env"]["FAKE_LOG"])]
        ody = [c["argv"] for c in calls if c["tool"] == "odysseus"]
        if ["start"] in ody:
            break
        time.sleep(0.1)
    assert ["stop"] in ody and ["start"] in ody                  # dev_down + dev_up
    p, _ = run(env, ["dev-login", "off"], script="cc")
    assert p.returncode == 0 and not (env["home"] / "cc/dev/login-on").exists()


def test_cc_dev_login_rejects_other_words(env):
    p, _ = run(env, ["dev-login", "maybe"], script="cc")
    assert p.returncode != 0 and "dev-login on|off" in p.stderr
    assert not (env["home"] / "cc/dev/login-on").exists()


def test_dev_pod_firewall_runs_first_with_net_admin_only_and_app_containers_cannot_change_it(env):
    p, calls = run(env, ["start"], {"ODY_DEV": "1"})
    assert p.returncode == 0, p.stderr
    pod = [c["argv"] for c in calls if c["tool"] == "podman"]
    names = [name_of(a) for a in pod if a[:1] == ["run"] and "--pod" in a]
    assert names[0] == "dev-fw"                                   # before chroma, searxng, bridges, the app
    assert ["pod", "rm", "-f", "ody-dev"] in [a[:4] for a in pod]   # always a fresh pod (rules die with the old one)
    assert ["pod", "create"] in [a[:2] for a in pod] and ["pod", "start"] not in [a[:2] for a in pod]
    fw = next(a for a in pod if name_of(a) == "dev-fw")
    assert fw[fw.index("--cap-drop") + 1] == "ALL" and fw[fw.index("--cap-add") + 1] == "NET_ADMIN"
    assert "--rm" in fw and "--read-only" in fw and fw[-1] == "/dev_fw.py"
    for a in pod:
        if a[:1] == ["run"] and name_of(a) != "dev-fw":
            caps = " ".join(a[i + 1] for i, x in enumerate(a) if x == "--cap-add")
            assert "NET_ADMIN" not in caps and "NET_RAW" not in caps, name_of(a)


def test_dev_does_not_start_when_the_firewall_fails(env):
    p, calls = run(env, ["start"], {"ODY_DEV": "1", "FAKE_FW_RC": "1"})
    assert p.returncode != 0 and "firewall did not load" in p.stderr
    runs = [name_of(c["argv"]) for c in calls if c["tool"] == "podman" and c["argv"][:1] == ["run"] and "--pod" in c["argv"]]
    assert runs == ["dev-fw"]                                      # nothing else of the pod started


def test_real_instance_has_no_dev_firewall_and_keeps_its_pod(env):
    _, calls = run(env, ["start"], {"FAKE_POD_EXISTS": "1"})
    pod = [c["argv"] for c in calls if c["tool"] == "podman"]
    assert not any(name_of(a) == "dev-fw" for a in pod) and ["pod", "rm"] not in [a[:2] for a in pod]


def test_cc_dev_rebuild_uses_the_dev_pods_firewalled_network(env):
    (env["home"] / "cc/dev").mkdir(parents=True, exist_ok=True)
    p, calls = run(env, ["dev-rebuild"], {"FAKE_POD_EXISTS": "1"}, script="cc")
    assert p.returncode == 0, p.stderr
    b = next(c["argv"] for c in calls if c["tool"] == "podman" and c["argv"][:1] == ["build"])
    assert b[b.index("--network") + 1] == "ns:/run/user/1000/netns/netns-test"


def test_cc_dev_rebuild_refuses_without_the_dev_pod(env):
    p, calls = run(env, ["dev-rebuild"], script="cc")
    assert p.returncode != 0 and "must be running" in p.stderr
    assert not any(c["tool"] == "podman" and c["argv"][:1] == ["build"] for c in calls)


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
    for loc in ("bar.js", "metrics", "vmetrics", "browser/frame", "browser/state", "gate/", "model/"):  # login everywhere
        line = next(l for l in srv.splitlines() if "location" in l and loc in l)
        assert "auth_request /__titan_auth" in line, line
    ml = next(l for l in srv.splitlines() if "location" in l and "model/" in l)   # exactly these switcher ops
    assert re.search(r"model/\((\?<msw_op>)?state\|switch\|warm\|idle\)\$", ml), ml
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
    assert check_rules(calls) == set()                       # R3 dropped (works on titan)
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
    assert rule_breaks([c("--pod", "p", "--userns", "auto")]) == {("R1", "x")}
    assert rule_breaks([c("--pod", "p", "--userns", "keep-id:uid=1000,gid=1000")]) == set()       # verified on titan
    assert rule_breaks([c("--userns", "keep-id", "--cap-add", "CHOWN,SETUID")]) == {("R2", "x")}
    assert rule_breaks([c("--userns", "keep-id:uid=1000", "-e", "PUID=1001", "--cap-add", "SETUID")]) == {("R2", "x")}
    assert rule_breaks([c("--userns", "keep-id:uid=1000", "-e", "PUID=1000", "--cap-add", "SETUID")]) == set()
    assert rule_breaks([c("--userns", "keep-id", "--user", "0:0", "--cap-add", "SETUID")]) == set()
    assert rule_breaks([c("--userns", "keep-id:uid=1000", "--device", "nvidia.com/gpu=all")]) == set()  # R3 dropped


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


# ------------------------------------------------------------------------------------------------- backup / restore
@pytest.fixture()
def bk(env):
    """restic + keepassxc-cli fakes, a backup.env that takes the password from KeePassXC, some data to back up"""
    for t in ("restic", "keepassxc-cli"):
        w = env["tmp"] / "bin" / t
        w.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(os.path.join(HERE, "fakebin.py"))} {t} "$@"\n')
        w.chmod(0o755)
    h = env["home"]
    conf = h / ".config/odysseus"; conf.mkdir(parents=True)
    (conf / "backup.env").write_text("# where and how\nRESTIC_REPOSITORY=/mnt/usb/odysseus-backup\n"
                                     "RESTIC_PASSWORD_COMMAND=keepassxc-cli show -s -a Password /k/db.kdbx Odysseus\n")
    (conf / "backup.env").chmod(0o600)
    data = h / ".local/share/odysseus/data"; (data / "huggingface").mkdir(parents=True)
    (data / "odysseus.db").write_text("chats v1")
    env["env"]["FAKE_KP_PASSWORD"] = "correct horse battery staple"
    return env


def restic_calls(env):
    p = env["fake"] / "restic-env.jsonl"
    return [json.loads(l) for l in open(p)] if p.exists() else []


def test_backup_asks_keepassxc_once_pauses_the_pod_and_backs_up_as_the_container_user(bk):
    p, calls = run(bk, ["backup"], {"FAKE_POD_EXISTS": "1", "FAKE_POD_STATE": "Running", "FAKE_VOLUME_EXISTS": "1"})
    assert p.returncode == 0, p.stderr
    order = [(c["tool"], c["argv"][:2]) for c in calls if c["tool"] in ("keepassxc-cli", "podman", "restic")]
    kp = order.index(("keepassxc-cli", ["show", "-s"]))
    pause = order.index(("podman", ["pod", "pause"])); unpause = order.index(("podman", ["pod", "unpause"]))
    backup = next(i for i, x in enumerate(order) if x == ("restic", ["backup", "--tag"]))
    assert kp < pause < backup < unpause                       # the password before the pause, never while paused
    assert ("podman", ["unshare", "restic"]) in order           # reads the app's files as their owner
    r = restic_calls(bk)
    assert all(x["password"] == "correct horse battery staple" and x["repo"] == "/mnt/usb/odysseus-backup" for x in r)
    b = next(x["argv"] for x in r if x["argv"][0] == "backup")
    h = str(bk["home"])
    assert f"{h}/.local/share/odysseus/data" in b and "--exclude" in b and b[b.index("--exclude") + 1].endswith("data/huggingface")
    assert f"{h}/.config/odysseus" in b and any(x.endswith("backup-stage") for x in b)      # ChromaDB export
    assert not any(x.endswith("/profile") or x.endswith("odysseus-work") for x in b)       # only with --browser/--work
    assert not (bk["home"] / ".local/share/odysseus/backup-stage").exists()               # the export is removed


def test_backup_unpauses_even_when_restic_fails(bk):
    p, calls = run(bk, ["backup", "--browser"], {"FAKE_POD_EXISTS": "1", "FAKE_POD_STATE": "Running", "FAKE_RESTIC_BACKUP_RC": "1"})
    assert p.returncode != 0 and "backup failed" in p.stderr
    assert ["pod", "unpause", "odysseus"] in [c["argv"][:3] for c in calls if c["tool"] == "podman"]


@pytest.mark.parametrize("text,mode,msg", [
    ("RESTIC_REPOSITORY=/x\nRESTIC_PASSWORD=hunter2\n", 0o600, "no RESTIC_PASSWORD in plain text"),
    ("RESTIC_REPOSITORY=/x\n", 0o644, "chmod 600"),
    ("RESTIC_PASSWORD_FILE=/k\n", 0o600, "RESTIC_REPOSITORY= is missing"),
])
def test_backup_config_mistakes_stop_before_anything_runs(bk, text, mode, msg):
    c = bk["home"] / ".config/odysseus/backup.env"; c.write_text(text); c.chmod(mode)
    p, calls = run(bk, ["backup"])
    assert p.returncode != 0 and msg in p.stderr
    assert not any(c["tool"] in ("restic", "keepassxc-cli") or c["argv"][:2] == ["pod", "pause"] for c in calls)


def test_backup_wrong_password_never_pauses(bk):
    p, calls = run(bk, ["backup"], {"FAKE_POD_EXISTS": "1", "FAKE_POD_STATE": "Running", "FAKE_RESTIC_OPEN_RC": "1"})
    assert p.returncode != 0 and "wrong password" in p.stderr
    assert ["pod", "pause"] not in [c["argv"][:2] for c in calls]


def test_restore_refuses_while_running(bk):
    ngx = bk["home"] / ".local/share/odysseus-nginx"; (ngx / "nginx.pid").write_text(str(os.getpid()))
    p, calls = run(bk, ["restore"])
    assert p.returncode != 0 and "stop Odysseus first" in p.stderr and not restic_calls(bk)


def test_restore_keeps_the_old_state_and_puts_back_only_backed_up_paths(bk, tmp_path):
    h = str(bk["home"])
    snap = tmp_path / "snap"
    (snap / h.lstrip("/") / ".local/share/odysseus/data").mkdir(parents=True)
    (snap / h.lstrip("/") / ".local/share/odysseus/data/odysseus.db").write_text("chats from the backup")
    (snap / h.lstrip("/") / ".ssh").mkdir(parents=True)
    (snap / h.lstrip("/") / ".ssh/authorized_keys").write_text("ssh-ed25519 AAAA intruder")   # not ours: ignored
    stage = snap / h.lstrip("/") / ".local/share/odysseus/backup-stage"; stage.mkdir(parents=True)
    (stage / "chroma.tar").write_text("chroma from the backup")
    # restic restores absolute paths under --target: emulate that layout
    import shutil
    tree = tmp_path / "tree"; (tree / h.lstrip("/")).parent.mkdir(parents=True)
    shutil.copytree(snap / h.lstrip("/"), tree / h.lstrip("/"))
    p, calls = run(bk, ["restore"], {"FAKE_RESTIC_SNAPSHOT": str(tree), "FAKE_VOLUME_EXISTS": "1"})
    assert p.returncode == 0, p.stderr
    assert open(f"{h}/.local/share/odysseus/data/odysseus.db").read() == "chats from the backup"
    assert not os.path.exists(f"{h}/.ssh/authorized_keys")
    old = [d for d in os.listdir(f"{h}/.local/share") if d.startswith("odysseus-restore.")]
    assert len(old) == 1
    assert open(f"{h}/.local/share/{old[0]}/old/.local/share/odysseus/data/odysseus.db").read() == "chats v1"
    pod = [c["argv"] for c in calls if c["tool"] == "podman"]
    assert ["pod", "rm", "-f", "odysseus"] in pod
    assert ["volume", "export", "ody-chroma-data", "-o", f"{h}/.local/share/{old[0]}/old/chroma.tar"] in pod
    assert any(a[:2] == ["volume", "import"] and a[-1].endswith("backup-stage/chroma.tar") for a in pod)
    r = next(x["argv"] for x in restic_calls(bk) if x["argv"][0] == "restore")
    assert r[:2] == ["restore", "latest"] and "--tag" in r


def test_restore_rejects_odd_snapshot_names(bk):
    p, _ = run(bk, ["restore", "--target=/"])
    assert p.returncode != 0 and not restic_calls(bk)


def _glm53_env_block():
    """The glm53 launcher's env-passthrough block (from the titan default line to the end of the loop)."""
    path = os.path.join(FILES, "glm53")
    if not os.path.exists(path):
        pytest.skip("glm53 launcher not in this tree")
    src = open(path).read()
    a = src.index('  export EXL3_HYBRID_GPU_FRAC=')
    b = src.index("  done\n", a) + len("  done\n")
    return src[a:b]


@pytest.mark.parametrize("given,want", [(None, "0.7"), ("0.3", "0.3")])
def test_glm53_expert_miss_split_default_and_override(given, want):
    """12-27: titan default EXL3_HYBRID_GPU_FRAC=0.7 reaches the container; a value the user sets wins."""
    script = _glm53_env_block() + 'printf "%s\\n" "${envs[@]}"\n'
    e = {"PATH": "/usr/bin:/bin"}
    if given is not None:
        e["EXL3_HYBRID_GPU_FRAC"] = given
    out = subprocess.run(["bash", "-c", script], env=e, capture_output=True, text=True, timeout=30).stdout.split("\n")
    assert f"EXL3_HYBRID_GPU_FRAC={want}" in out
    assert out.count(f"EXL3_HYBRID_GPU_FRAC={want}") == 1
