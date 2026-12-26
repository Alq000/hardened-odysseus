# titan-browser regression suite + `cc promote` gate (task 1)

**One command:** `bash tests/run` (from the package root). Output: `suite_run.txt`.
`SUITE PASSED`: 11 shell scripts, 34 Python files, 141 tests passed, 1 skipped (matplotlib isn't installed in the sandbox).

| step | what |
|---|---|
| bash -n | every shell script: files/* with an sh/bash shebang, install, tests/run |
| shellcheck | the same scripts, severity warning and up (0.12.0) |
| python compile | every .py in files/ and tests/ (no bytecode written, so the package can stay read-only) |
| pytest | all of tests/, see below |

## New tests
- **`tests/test_launchers.py` (20 tests): the launchers against fake tools** (`tests/fakebin.py`: podman, nginx, ip,
  nvidia-smi, python3, shellcheck, less, odysseus). Every call is recorded.
  - **Exact commands:** golden files (`titan-browser/tests/golden/`, regenerated for the public launchers) for `odysseus start` real, dev and real+phone, `cc gpu-start glm53`, and `cc` sandbox start.
    podman calls are kept in order; the background services and nginx are sorted (they race).
    After an intended change: `UPDATE_GOLDEN=1`, then review the golden diff.
  - **The podman rules:**
    - R1: no `--userns` on a container that joins a pod;
    - R2: keep-id starts as uid 1000, so a container that needs root to drop privileges must say `--user`;
    - R3: keep-id + GPU CDI fails in crun.

    A checker test proves each rule is detected.
  - **Phone:**
    - nginx listens only on 127.0.0.1:7001 and the WireGuard IP (no wildcard, LAN or [::]);
    - `allow <peer>; deny all;`;
    - auth_request on every titan endpoint;
    - AUTH on and the phone origin allowed;
    - each config mistake (chmod, injection, LAN peer, missing peers) stops the start before any pod is created;
    - WireGuard down = phone off;
    - never in dev mode.
  - **Dev isolation:** no command of the dev start touches `~/.local/share/odysseus`.
  - **cc:** gpu-start refuses when the GPUs aren't lent; `gpu lend` refuses busy GPUs; the sandbox start uses the internal network and no DNS.
  - **`cc promote`:** refuses when the suite fails or when shellcheck finds something, and asks only after the suite passed.
- **`tests/test_gate_proxy_ctl.py` (34 tests):** allow/deny for each of the three servers, run as real processes.
  - **gate:**
    - once / chat / deny;
    - "chat" carries over to new chats only;
    - writes need X-Titan-Dial plus an allowed Origin (and the phone origin works);
    - the ask socket can't decide or set policy;
    - no CORS preflight;
    - sockets are 0600.
  - **cc_proxy:**
    - refused: plain HTTP, port 80, unlisted names, raw IPs (even public ones), `[::1]`, look-alike names, the bare domain under a wildcard, and a listed name that resolves to loopback;
    - listed names get past the list check;
    - the list reloads.
  - **cc_ctl:**
    - GPU actions are refused unless lent;
    - the exec argv goes only into `podman exec cc-gpu`;
    - bad image, argv, detach name or timeout runs nothing;
    - logs only from the menu, with n clamped;
    - socket is 0600.
- **`tests/test_odysseus_patches.py` (3 tests):** `git archive HEAD` of the Odysseus source.
  - The patches apply ("all applied").
  - A 2nd run changes no file (idempotent).
  - A moved anchor (an upstream reformat of completion.py) stops with an "upstream changed" message naming the file.

## Real bugs the suite found (fixed)
1. **`odysseus` stop trap:** `kill … 2>/dev/null; br_stop` under `set -e` aborted when a service had already exited.
   Ctrl+C reaches the services too, so the agent's browser container kept running after "stopping".
   Now `|| true`. The demo below reintroduces it, and the suite catches it.
2. **`grep -q` in a pipe under `pipefail` (shellcheck SC2337):** a SIGPIPE to nvidia-smi could read as "GPUs free"
   (`cc gpus_free`) or "not busy" (`glm53` / `qwen4` gpus_busy). That's a timing race in a safety check. Also h3img's auto_alive.
   Now command substitution / here-strings.
3. Smaller shellcheck items in h3img (masked return value, source directive) and the unused REPO variable (marked).
4. Two flaky or environment-dependent tests:
   - the status-export "unchanged file" test depended on timing (failed about 1 in 3 under load); it now waits for the file to settle;
   - the matplotlib test is skipped where matplotlib is missing.

## `cc promote` now runs the suite first
- **shellcheck runs on titan.** It's static analysis, so it's safe; it needs `sudo pacman -S shellcheck`.
- **Everything else runs in a throwaway container:** no network, cap-drop ALL, read-only, staged package and Odysseus source mounted read-only, keep-id + `--user 1000:1000`.
- Only after `SUITE PASSED` does it show the diff and ask. On failure it prints
  `REFUSED: the regression suite failed - nothing was installed`. The stage is removed; the diff and log are kept.

**The install being refused, shown** (`promote_refused.txt`, `promote_refused_suite.log`):
- `cc promote` ran on a copy of the package with the stop-trap bug put back. podman was the fake, which ran the
  real suite on the staged copy instead of the container.
- 4 launcher tests failed, then `REFUSED ... nothing was installed`, rc=1. It never asked "Type yes".
- The same flow on the unchanged package (`promote_passed_then_asked.txt`): `SUITE PASSED`, then the diff and the question (answered "no": "not installed").

## For the user to decide
The tests encode the podman rules, and the CURRENT code breaks them in two places, listed as known exceptions in `KNOWN`. Any new break fails:
- **R1 + R2, dev app (`odysseus`, `DEV_APP`):** `--userns keep-id:uid=1000,gid=1000` on `dev-app`, which joins the `ody-dev` pod.
  It only runs when the dev pod is created fresh (`ODY_DEV=1 odysseus recreate`, `cc dev-rebuild`). If R1 holds, that path is broken.
- **R3, `cc gpu-start`:** `--userns keep-id:uid=1000,gid=1000 --user 1000:1000` with `--device nvidia.com/gpu=all`.
  This container has run on titan all day (12-24/25) and works. So either the rule applies only to a different form (bare keep-id? other images?), or titan uses runc for it.

I didn't change either one blind: I can't run podman here. Tell me which way the rules are meant, and I'll fix the
code or narrow the rule.

## Files changed (all titan-side; reach titan via cc promote)
`files/cc` (suite gate; SC2337 fix), `files/odysseus` (test hooks ODY_SHARE / ODY_SECCOMP_DEFAULT with today's
defaults; stop trap fix; REPO marker), `files/glm53`, `files/qwen4` (SC2337), `files/h3img` (SC2337 + small items),
new `tests/run`, `tests/fakebin.py`, `tests/test_launchers.py`, `tests/test_gate_proxy_ctl.py`,
`tests/test_odysseus_patches.py`, `tests/golden/*`, and fixes to `tests/test_odysseus_status.py` and `tests/test_ws_python.py`.
Diffs: this commit in the repo history.
