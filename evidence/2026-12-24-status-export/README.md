# Status export for polybar and dashboards (BACKLOG 3.7, part 1)

**New:** `odysseus_status.py`, a small stdlib-only daemon that the launcher starts next to Odysseus. It publishes
the state of Odysseus, the models, the agent's browser, the gate, h3img, the GPUs and RAM in two forms:

- `$XDG_RUNTIME_DIR/odysseus/status.json`: rewritten atomically, and only when a value changes.
- `status.sock`: a unix socket that pushes one JSON line on every change.

`odysseus_status.schema.md` documents every field. `odysseus-status-polybar` is an example polybar module that
follows the stream instead of polling.

## Files changed (titan-browser; reaches titan only through cc promote)
- `files/odysseus_status.py` (new): the daemon.
- `files/odysseus_status.schema.md` (new): field reference.
- `files/odysseus-status-polybar` (new): example module. It needs `socat` and `jq`, both in the official Arch repos.
- `files/br_server.py`: records which br_* tool is running and the last one, exposed as `activity` in /state.
  See br_server.diff.
- `files/h3img_client.py`: writes `~/.local/share/h3img/progress.json` with the job, kind, status line and render
  item i/n. See h3img_client.diff.
- `files/odysseus` (launcher): starts the daemon and stops it on exit. In dev it writes to `~/cc/dev/status`.
  See launcher.diff.
- `install`: installs the new files. Note that install.diff also contains the earlier Feature A lines.

## Tested
| What | Result | File |
|---|---|---|
| Daemon against fake unix-socket servers (vLLM /v1/models + /metrics, gate /pending, browser /state), a fake Odysseus /api/health, an h3img queue and progress.json, and Odysseus's chat report | 4 new tests pass; all 14 in titan-browser pass | tests.txt |
| Push stream: changed model, gate and browser state arrive as a new line | pass | tests.txt |
| Nothing changes → the file is not rewritten | pass | tests.txt |
| Model socket missing → `stopped`; socket present but not answering → `starting` | pass | tests.txt |
| Output directory permissions | 0700 | tests.txt |
| Real GPUs through NVML (in the GPU workbench, during the glm53 benchmark) | both 3090s: temperature, power, limit, utilization, VRAM, SM clock, throttle reasons | nvml_workbench.txt |
| Cost with every source live, measured over 60 s | 0.23% of one core, 25 MB RSS | cpu_memory.txt |
| Polybar jq filter on real daemon output | see the screenshot and the output file | 01-polybar-line.png, polybar_filter_output.txt |
| h3img `progress()` and `write_status()` | progress.json holds job, step and item/of, which are cleared when the status text changes | checked by hand |

A full example document is in sample_status.json. Its tok/s is high only because the fake counter jumps.

## Not done or unverified
- **Per-chat states** (prep, thinking, writing, tool, approval, done) need Odysseus patch 32, which is queued until
  the benchmark ends because it is a Python edit. Until then `odysseus.chats` is empty and `odysseus.state` only
  reports whether Odysseus is up.
- **The launcher and install changes have not been run.** They only run on titan after promote: the launcher is
  not live in dev, and podman is not available here. `bash -n` passes.
- **br_server activity** has been compiled but not exercised in a real browser container; that only happens after
  promote.
- **h3vid** reports at job level only; there is no per-chunk progress yet.

## Part 2: per-chat states (Odysseus patch 32, staged)
- `src/titan_status.py` is hooked into the chat stream (chat_routes `_safe_stream`, the one place every chat run
  passes, detached runs included). It writes `/titan-status/odysseus.json`. States:
  - prep, thinking, writing;
  - tool (with the tool's name);
  - approval (with the waiting tool), waiting;
  - done, error, stopped (the user stopped the run).

  Each chat also carries its model and output tok/s.
- Writes are atomic, immediate on important changes and at most once a second otherwise. Token events are matched
  by substring (no JSON parse per token).
- **No-op without the mount.** The launcher mounts `$APP/status-in` (mode 1733, like the inbox) at /titan-status,
  and odysseus_status.py reads it as `STATUS_IN`.
- **Tests (patch32_tests.txt):** 3 pass.
  - A full turn: prep, thinking, tool web_search, back to prep, writing, approval br_click, then done.
  - Stopped vs done; disabled when the folder is missing.
  - Replay of a real recorded glm53 eval stream: ends in a final state, under 200 µs per event.
- **Clean-tree check:** the patch file applies all of 31–35 cleanly and the result matches dev and the staged copies.
- **Not live in dev:** the dev launcher doesn't mount /titan-status, so dev's Odysseus treats the hook as a no-op.
  It shows up end-to-end on titan after promote: `jq .odysseus.chats "$XDG_RUNTIME_DIR/odysseus/status.json"`.
- No chat titles are written; only ids, states and the model.
