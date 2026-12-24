# glm53 baseline: repeat 2 collapse = corrupted vLLM prefix cache (and recovery)

## What happened
The glm53 baseline (46 tasks x 2 repeats) finished all 92 runs, at 57.6%:
- repeat 1: 38/46 (82.6%);
- repeat 2: 15/46 (32.6%).

Repeat 2 passed R01–R11 (last pass finished 02:32). From R12.r2 (02:40) almost every task failed.

The model answered prompts like "I notice there's no question or request in your message", or called unrelated tools. The requests were byte-identical to the repeat-1 requests that had passed.

## What it was NOT
- **The usage-limit interrupt.** The Claude Code session gaps were 03:07–03:26 and 03:28–04:01. Both started after the collapse, and the harness itself kept running throughout.
- **Settings changes.**
  - The model setting stayed the same before and after every task (the harness records it each time).
  - Odysseus offered the same 37 tools.
  - The app never reloaded.
  - No staged Python was applied to the live tree.
- **The server going down.** Health checks returned 200 the whole time, with no errors in its log after startup.

## Proof that it is the prefix cache
One logged request was replayed at temperature 0 (the first B01.r2 request; expected answer: call `br_open`):

| server state | cache allowed | cache bypassed (`cache_salt`) |
|---|---|---|
| before restart (session analysis 04:1x) | 0/3 correct (manage_memory / "can't find the paper" / "what would you like to do") | 3/3 correct |
| before restart, harness rerun of B01.r2 via `--resume` | wrong ("no question in your message"), 8704/13715 prompt tokens from cache | – |
| after server restart (`canary_after_restart.txt`) | **3/3 correct** | 3/3 correct |

The same tokens give correct answers when the cache is bypassed and wrong ones when cached blocks are reused. So the cache was serving wrong KV blocks.

`POST /reset_prefix_cache` returned 404: it needs the dev-mode endpoints, which are deliberately off. Restarting the server cleared it.

The root cause inside vLLM / the exl3 kernels is **unverified**.

## Recovery
- `harness/run.py` now has:
  - `--resume RUN_DIR`: skips finished runs and redoes interrupted ones;
  - `--redo KEYS` and `--redo-from KEY`: old results are moved to `_superseded/`, never deleted.
- The run was resumed with `--redo-from R12-vllm-release.r2`:
  - 57 runs kept (all of repeat 1 plus R01–R11 of repeat 2);
  - 35 rerun on the healthy server.
- The rerun results and the corrected report are added below when the run finishes.

## New tool
`harness/cache_canary.py PROXY_JSON --expect-tool NAME` replays one request N times with the cache and N times without it. It prints HEALTHY or SUSPECT (exit 0 or 1).

**Built into the harness:** `run.py --canary-every N` (default 10) replays the run's first agent request every 10 tasks. It writes the outcome to `canary.jsonl` in the run folder.

If most cache-bypassed answers agree and most cached answers don't, the run stops with the exact `--resume` command to continue after a server restart. A single random wobble doesn't stop it.

Tested offline with a stubbed model call (`harness_canary_test.txt`):
- healthy → keeps going;
- cached 0/3 vs bypassed 3/3 → stops.

It hasn't run live yet: the current resumed run was started before this was added.

## Files
- `canary_after_restart.txt`: canary output after the restart.
- `b01_rerun_before_restart.txt`: the bad answer and cache counters from the B01.r2 rerun before the restart.
- `harness_canary_test.txt`: offline test of the harness hook.
- Changed: `evals/harness/run.py` (resume, `--canary-every`), `evals/harness/cache_canary.py` (new), `evals/harness/profile.py` (prints the /tokenize error body).

## Second occurrence (06:0x, end of the repeat-2 resume)
- Canary right after the resume finished (`python3 harness/cache_canary.py <glm53-baseline-run>`):
  cached `["text:", "text:", "text:"]` (0/3) vs cache-bypassed `["tool:br_open" x3]` (3/3) -> SUSPECT.
- The resume had been started before the built-in canary existed, so it ran unguarded. One visible symptom:
  X04.r2 got a thinking-only reply with an empty answer.
- Server restarted (canary HEALTHY 3/3 / 3/3); repeat 2 from H04 onward is redone with `--canary-every 5`.
- Uptime before going bad: ~4 h the first time, ~1.5 h this time.
