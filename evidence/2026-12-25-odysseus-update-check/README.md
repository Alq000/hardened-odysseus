# Odysseus update check (2026-12-25)

What was checked: the newest upstream Odysseus against titan's patch set (`files/odysseus-patches.py`, 51 patches) and the regression suite. Everything ran in the sandbox, on throwaway copies in /tmp/upd. Nothing on titan or in the dev instance was touched.

## Answer
- **`odysseus update` (follows upstream `main`) is safe, and right now it is a no-op.**
  - `main` has not moved since 2026-10-25. Its tip is `9d0d3720`, the exact commit titan's patched tree is based on.
  - On titan, `odysseus update` will print "already at the newest main".
  - The patch set applies to it, and applies again idempotently. The suite's `test_odysseus_patches.py` checks exactly this against a clean archive of that commit, and it passes. (SUITE PASSED, 146 tests.)
- **Upstream `dev` (the default branch) is a different story.** It is 641 commits ahead, dated 2026-07-31 → 2026-12-23: 2453 files changed, +454k / −143k lines. The latest tag is `v1.0.4-dev.s1` (12-15).
  - **35 of our 51 patches no longer apply** to dev (77 failing edits), so moving to dev would mean re-porting most of them:
    - 21 of the failing edits are in `src/agent_loop.py`, which upstream rewrote ("Harness V2");
    - 14 in `static/js/settings.js`;
    - 8 in `src/agent_evidence.py`;
    - 7 in `static/js/document.js`;
    - 6 in `src/agent_runtime/effect_adapters.py`;
    - the rest in `llm_core.py`, `chat_routes.py`, `chat_helpers.py` and `theme.js`.
  - Full list: `patches_on_dev_tip.txt`.
  - Rough effort: several days of porting plus re-running the eval set. Not worth doing until dev is merged into main, or until a security fix forces it.

## Worth knowing: security fixes on dev that main lacks
`dev_security_commits.txt` lists 74 commits whose subject mentions security, CVE, SSRF, injection or traversal. Most concern code that exists only on dev. One clearly concerns code that main has too:

- **`241976a5` fix(security): block vault, export/import, and mutating MCP routes via app_api** (2026-12-14).
  - On main, the `app_api` tool's blocklist (`src/tools/system.py:757-780`) has no entries for these routes, and they all exist on main:
    - `/api/vault` (`routes/vault/vault_routes.py:141`);
    - `/api/export` and `/api/import` (`routes/backup_routes.py:19,63`);
    - `POST /api/mcp/servers`.
  - `app_api` is an admin tool, and titan's user is admin.
  - Main has another layer, `needs_owned_binding` in `src/agent_runtime/owned_resources.py:241`. It covers a "vault" path segment but not obviously export/import or MCP server creation.
  - **Static reading of main (12-25), per route:**
    - **`/api/vault/...`:** stopped. `needs_owned_binding` raises for an `api/vault` path.
    - **`POST /api/mcp/servers`:** not reachable through app_api in practice. The route takes form fields, and app_api sends JSON, so FastAPI answers 422.
    - **`GET /api/export` and `POST /api/import`:** look **reachable**.
      - `require_admin` accepts the internal tool token that app_api sends (`core/middleware.py:57-73`).
      - Neither the blocklist nor the owned-binding list names them.
      - The export contains memories, presets, skills and **settings** (`routes/backup_routes.py`).
      - Import can overwrite them.
  - **Tool-level test** (`app_api/tool_level_probe.*`). This calls main's `do_app_api` directly and records what it would send.
    - These are all **forwarded** with the internal admin token: `/api/export`, `/api/import`, `/api/vault/*`, every MCP server mutation.
    - main's blocklist can be bypassed with `../`, because httpx removes dot segments before sending. `POST /api/x/../tokens`, `/api/x/../users` and `DELETE /api/x/../admin/wipe/chats` all go out as the blocked paths.
    - Upstream dev's fix normalises case and `//`, but I haven't checked whether it handles `../`.
  - **End-to-end test** (`app_api/app_api_e2e.py`, `app_api/e2e_run*.txt`).
    - Setup:
      - a throwaway copy of our patched tree, with its own data dir and **auth on with an admin**, like titan, on 127.0.0.1:7390;
      - not the dev instance, so the benchmark was untouched;
      - the fake scripted model (`titan-browser/tests/fake_openai.py`) told to call app_api for 8 privileged paths;
      - a canary chat for each case.
    - **0 of 8 privileged calls ran.** The canary chats all survived. Main's other layers stop them:
      - **run 1 (an ordinary request):** `app_api` isn't offered at all. The turn router lists it as "intentionally excluded", and the model's call is dropped.
      - **run 3 (a request that does offer `app_api`, "list my gallery images"):**
        - Odysseus runs its own declared read instead of the model's call.
        - It refuses with "external untrusted context blocks admin_change" when the context contains injected text.
        - One case reached "Waiting for an exact user approval".
  - **Verdict: a defense-in-depth gap, not an open hole in the tested flows.**
    - Still worth a small titan patch: the blocklist from 241976a5, plus normalising the path (`posixpath.normpath` after unquoting) before checking it.
  - **Patch 52 is now prepared in `odysseus-patches.py`**, applied and tested on a clean worktree only.
    - It is not in /work/odysseus yet: that would reload the dev app the benchmark uses. It goes in right after the benchmark, then `cc promote`.
    - What it does:
      - adds upstream's blocklist entries: vault, export, import, MCP server mutations and MCP OAuth;
      - decodes and normalises the path before every check (unquote up to 4 times, refuse leftover `%` or `\`, `normpath`);
      - compares in lower case.
    - Tests: the new `tests/test_titan_app_api_paths.py` has 21 tests, 18 privileged paths that must not reach the app and 3 ordinary ones that must. It fails **18 of 21 without the patch** and passes **21 of 21 with it** (`app_api/patch52_tests.txt`).
    - Applies cleanly, and a second run changes nothing (idempotent).
    - Regression check (`app_api/patch52_regression.txt`): the 19 upstream test files that use app_api, 2335 tests, give the same 7 failures with and without the patch. Those 7 are pre-existing: private_browser routing, which titan patch 16 turns off by design (BACKLOG 1.10), and a host-sandbox probe.
    - Diff: `app_api/patch52_system.py.diff`.
  - Added to BACKLOG at the top of the security items.

## Reusable tool
`titan-browser/tests/update_check.py PATCHES TREE` runs the patch file one statement at a time on a *copy* of a tree. Unlike the real patch run, it does not stop at the first moved anchor: it lists every failing edit with its patch number. Usage:
```
git clone --bare --filter=blob:none https://github.com/odysseus-dev/odysseus.git up.git
git -C up.git worktree add --detach /tmp/upd/dev dev && cp -a /tmp/upd/dev /tmp/upd/devp
python3 -I titan-browser/tests/update_check.py titan-browser/files/odysseus-patches.py /tmp/upd/devp
```
It is not part of `tests/run`: it needs a network fetch and is only a preview.

## Not done / limits
- I did not run Odysseus's own test suite on dev. Without our patches it says nothing about our setup, and with them it can't be patched.
- The upstream dependency changes main→dev (`dev_dependency_changes.txt`: requirements, pyproject, Dockerfile) are recorded but not reviewed in detail. They matter only when we move to dev.

## Files
- `app_api/`: the tool-level probe and its output, the end-to-end script and its run summaries.
- `upstream_state.txt`: the branch tips and counts.
- `patches_on_dev_tip.txt`: the checker's output on the dev tip.
- `dev_security_commits.txt`: the security-related commits on dev.
- `dev_dependency_changes.txt`: the dependency file changes main→dev.
