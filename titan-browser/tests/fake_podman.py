#!/usr/bin/env python3
"""A stand-in for podman in the ws_mcp tests: no containers; `exec -i NAME argv` runs argv on this machine in the
chat's work folder with the kernel's paths redirected (TITAN_PY_DIR / TITAN_PY_WORK). Only what ws_mcp's Python
path uses is implemented."""
import os, subprocess, sys
a = sys.argv[1:]
work, prefix = os.environ["WS_WORK"], os.environ.get("WS_NAME_PREFIX", "ws-")
if a[:2] == ["container", "exists"] or a[0] in ("create", "start"):
    sys.exit(0)
if a[:2] == ["image", "exists"]:
    sys.exit(1)
if a[:2] == ["container", "inspect"]:
    print("true"); sys.exit(0)
if a[0] == "exec":
    i = 1
    while a[i].startswith("-"):
        i += 1
    env = a[i][len(prefix):]
    argv = a[i + 1:]
    if argv[0] == "python3":
        argv[0] = os.environ["FAKE_PY"]
    d = os.path.join(work, env)
    e = dict(os.environ, TITAN_PY_DIR=os.path.join(os.environ["FAKE_PYDIR"], env), TITAN_PY_WORK=d)
    sys.exit(subprocess.run(argv, cwd=d, env=e).returncode)
sys.exit(f"fake podman: unsupported {a}")
