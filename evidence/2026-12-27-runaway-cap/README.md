# Runaway reply cap for the thin agent loop (titan patch 72) + clearer missing-argument error (ws_mcp)

## What happened (found in the GUI self-check A/B, 2026-12-27)
- `gui-rule / A2-calc-tk.r2`: after "Empty workspace. Writing the calculator now." the model started one tool call and
  never finished it. The GPU server generated steadily at ~25-28 tok/s for **2 h 38 min** (07:40 -> 10:18), with the
  KV cache growing 9 % -> 97 %, until the context was full (`vllm-log-excerpt.txt`). That is roughly 230K tokens.
  Nothing was streamed to the chat, because tool-call arguments are not shown while they stream. Odysseus recorded only
  69 output tokens (`stalled-run-metrics.txt`), because the final usage never arrived.
- Cause: the thin loop deliberately sends **no max_tokens** when the user set none. A fixed 4096 had cut glm53 off
  mid-thought in the 12-25 race. The httpx timeout (1200 s) is an idle timeout, so a reply that keeps streaming never
  hits it.
- Same run, `gui-rule / A3-web-converter.r3`: `ws_write_file` was called twice without `path`. The answer was only
  `error: 'path'`; the model sent the same call again, and the loop breaker ended the turn.

## Changes
- `src/titan_harness/thin.py` (patch 50's file, edited in place in odysseus-patches.py, marked titan patch 72):
  - if the user set no limit and the context has room for it, send `max_tokens = RUNAWAY_CAP` (32768);
  - otherwise send nothing, as before: vLLM rejects a max_tokens that doesn't fit, and the remaining context is the
    bound then anyway;
  - the user's own limit always wins.
  - Why 32768: the largest output of a **whole turn** in all 66 recorded appbuild/eval turns is 25.8K tokens (p50 2.6K).
    A single call is smaller still, so a healthy reply never hits the cap. Odysseus's own loop uses the same 32768
    preset default.
  - Diff: `thin.diff`. New test: `tests/test_titan_harness_runaway.py` (written by patch 72).
- `files/ws_mcp.py` (titan side, **not live in dev**: needs `cc promote`): before running a tool, required arguments
  from the tool's schema are checked. A missing one gets `error: ws_write_file needs the argument(s) path; call it
  again with all of them`. Diff: `ws_mcp-missing-args.diff`. Test: `tests/test_ws_missing_args.py`.

## Tests
- `tests-odysseus.txt`: runaway + thin-loop rounds + harness + parallel tests: **23 passed**. The cap is checked
  against a real local HTTP fake server: sent at 262K context, absent at 32K context, absent when the context is
  unknown, and the user value is kept.
- `tests-ws.txt`: 3 passed. Full titan-browser suite: 200 passed, 1 skipped.
- The patch set applies to a clean tree ("all applied"); the clean tree equals the dev tree except for `__pycache__`.

## Not verified
- No live repeat of the runaway: it is rare, 1 of about 70 recorded turns. The cap does not change the prompt, so the
  prefix cache is unaffected.
