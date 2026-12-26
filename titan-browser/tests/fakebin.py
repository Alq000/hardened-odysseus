#!/usr/bin/env python3
"""Stand-ins for podman, nginx, ip, nvidia-smi, odysseus (for cc) and python3, for the launcher regression tests
(tests/test_launchers.py). Each tool is a 2-line shell wrapper in a temporary bin folder on PATH that runs this file
with the real Python (a python3 shebang would find the fake python3 itself). Every call
is appended to $FAKE_LOG as one JSON line {"tool": ..., "argv": [...]}; nothing real is started.

python3: a script from the package ($ODY_SHARE/*.py, or cc's $HOME/.local/share/cc/*.py) is a service the launcher
starts in the background: recorded, not run. Everything else (-c, -, other scripts) runs on the real Python
($FAKE_REAL_PY), because the launchers use Python for small jobs (seccomp profile, peer check)."""
import json, os, socket, sys

tool, argv = sys.argv[1], sys.argv[2:]       # called by a wrapper: python3 fakebin.py TOOL ARGS...
E = os.environ


def record(t=tool, a=argv):
    with open(E["FAKE_LOG"], "a") as f:
        f.write(json.dumps({"tool": t, "argv": a}) + "\n")


def vol(args, target):
    """the host side of -v HOST:TARGET[:opts]"""
    for i, x in enumerate(args):
        if x == "-v" and i + 1 < len(args):
            host, _, rest = args[i + 1].partition(":")
            if rest.split(":")[0] == target:
                return host
    return None


def make_socket(path):
    s = socket.socket(socket.AF_UNIX)
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    old = os.getcwd(); os.chdir(os.path.dirname(path))   # relative: pytest's temp paths exceed the 108-byte limit
    try:
        s.bind(os.path.basename(path))   # the file stays a socket after close: enough for [ -S ]
    finally:
        os.chdir(old)
    s.close()


if tool == "python3":
    share = [p for p in (E.get("ODY_SHARE"), os.path.join(E.get("HOME", "/nonexistent"), ".local/share/cc")) if p]
    script = next((a for a in argv if not a.startswith("-")), None)
    if script and script.endswith(".py") and any(os.path.dirname(os.path.abspath(script)) == os.path.abspath(p)
                                                 for p in share):
        rest = argv[argv.index(script) + 1:]
        record("python3-service", [os.path.basename(script)] + rest)
        if os.path.basename(script) == "br_proxy.py" and rest[:1] == ["unix"]:
            make_socket(rest[1])                              # the browser's proxy comes up: its socket
        sys.exit(0)
    os.execv(E["FAKE_REAL_PY"], [E["FAKE_REAL_PY"]] + argv)

record()

if tool == "podman":
    a = argv
    if a[:1] == ["unshare"]:                                  # run the command for real (its fakes record themselves)
        os.execvp(a[1], a[1:])
    if a[:2] == ["pod", "inspect"]:
        if "{{.InfraContainerID}}" in a:
            if E.get("FAKE_POD_EXISTS") != "1":
                sys.exit(125)
            print("infra123"); sys.exit(0)
        print(E.get("FAKE_POD_STATE", "Exited")); sys.exit(0)
    if a[:1] == ["inspect"] and "{{.NetworkSettings.SandboxKey}}" in a:
        print("/run/user/1000/netns/netns-test"); sys.exit(0)
    if a[:2] == ["volume", "exists"]:
        sys.exit(0 if E.get("FAKE_VOLUME_EXISTS") == "1" else 1)
    if a[:2] == ["volume", "export"] and "-o" in a:
        with open(a[a.index("-o") + 1], "w") as f:
            f.write("chroma volume tar")
        sys.exit(0)
    if a[:2] == ["image", "exists"] or a[:2] == ["network", "exists"]:
        sys.exit(0)
    if a[:2] == ["network", "inspect"]:
        print("true"); sys.exit(0)
    if a[:2] == ["pod", "exists"]:
        sys.exit(0 if E.get("FAKE_POD_EXISTS") == "1" else 1)
    if a[:2] == ["container", "exists"]:
        sys.exit(1)                                           # nothing exists yet: the create paths run
    if a[:1] == ["inspect"]:
        print("false"); sys.exit(0)                           # not running
    if a[:1] == ["run"]:
        if "/pkg/tests/run" in a:                             # cc promote's regression suite container
            if E.get("FAKE_RUN_SUITE") == "1":                # really run it on the mounted package (the demo)
                import subprocess
                env = dict(E, ODY_UPSTREAM=vol(a, "/upstream") or "", SUITE_SKIP_SHELLCHECK="1",
                           PATH=E.get("FAKE_REAL_PATH", "/usr/bin:/bin"))
                sys.exit(subprocess.run(["bash", os.path.join(vol(a, "/pkg"), "tests/run")], env=env).returncode)
            sys.exit(int(E.get("FAKE_SUITE_RC", "0")))
        if "--name" in a and a[a.index("--name") + 1] == "dev-fw":
            sys.exit(int(E.get("FAKE_FW_RC", "0")))           # the dev pod's firewall
        if "--entrypoint" in a and a[a.index("--entrypoint") + 1] == "id":
            print("1001"); sys.exit(0)                        # the browser image's pwuser
        brs = vol(a, "/run/br")
        if brs and a[-1] == "serve":                          # the agent's browser comes up: its two sockets
            make_socket(os.path.join(brs, "br.sock")); make_socket(os.path.join(brs, "view.sock"))
        sys.exit(0)
    sys.exit(0)                                               # rm, pod create/start/stop, logs, build ...

if tool == "nginx":
    if argv[:1] == ["-V"]:
        sys.stderr.write("nginx version: nginx/1.28.0\nconfigure arguments: --with-http_auth_request_module\n")
        sys.exit(0)
    if "-c" in argv:                                          # keep the generated config for the assertions
        conf = argv[argv.index("-c") + 1]
        with open(conf) as f, open(os.path.join(E["FAKE_DIR"], "nginx.conf"), "w") as g:
            g.write(f.read())
    sys.exit(0)

if tool == "ip":                                              # ip -4 -o addr show dev IF
    dev = argv[argv.index("dev") + 1] if "dev" in argv else ""
    addr = E.get("FAKE_WG_ADDR", "")
    if addr and dev == E.get("FAKE_WG_IF", "wg0"):
        print(f"5: {dev}    inet {addr} scope global {dev}\\       valid_lft forever preferred_lft forever")
    sys.exit(0)

if tool == "restic":                                          # backups (odysseus backup/restore)
    with open(os.path.join(E["FAKE_DIR"], "restic-env.jsonl"), "a") as f:
        f.write(json.dumps({"argv": argv, "password": E.get("RESTIC_PASSWORD"), "repo": E.get("RESTIC_REPOSITORY")}) + "\n")
    if argv[:2] == ["cat", "config"]:
        sys.exit(int(E.get("FAKE_RESTIC_OPEN_RC", "0")))
    if argv[:1] == ["backup"]:
        sys.exit(int(E.get("FAKE_RESTIC_BACKUP_RC", "0")))
    if argv[:1] == ["restore"]:                               # the snapshot = a prepared folder tree, absolute paths
        import shutil
        target = argv[argv.index("--target") + 1]
        shutil.copytree(E["FAKE_RESTIC_SNAPSHOT"], target, dirs_exist_ok=True, symlinks=True)
    sys.exit(0)

if tool == "keepassxc-cli":
    print(E.get("FAKE_KP_PASSWORD", "")); sys.exit(0)

if tool in ("shellcheck", "less"):
    if tool == "less":
        sys.stdout.write(open(argv[-1]).read())
    sys.exit(int(E.get("FAKE_SHELLCHECK_RC", "0")) if tool == "shellcheck" else 0)

if tool == "nvidia-smi":
    out = E.get("FAKE_GPU_APPS", "")
    if out:
        print(out)
    sys.exit(0)

sys.exit(0)                                                   # odysseus (called by cc), anything else
