# Concurrent eval runner (same tasks, same repeats, same scoring; several chats at once)

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
- `evals/harness/prun.py` (new). It runs the same tasks.toml tasks and repeats as run.py, with the same requests,
  approvals, timeout, scoring and result.json fields, but N chats at the same time. run.py itself is unchanged
  (the running overnight queue imports it).
  - Tokens come from each response's own `usage`, which is exact even when calls overlap.
  - `cache_hit_rate` is null for tasks whose calls overlapped, unless the server sends `cached_tokens`
    (vLLM `--enable-prompt-tokens-details`). It is never a mixed-up number.
  - Gate cards are approved per chat. The cache canary runs every N finished tasks, only once all chats are idle.
    A "repaired" verdict sets aside and requeues every task finished since the last healthy check.
  - Resumable (`--resume <run>`). run.json records `concurrency`.
- `evals/harness/proxy.py`: optional `/s/<slot>/v1` prefix with a per-slot tag, and each record keeps the response's
  `usage`. Old behaviour unchanged. The running proxy only picks this up after a restart between runs.

## What stays comparable / what doesn't
- Same: success, checks, tool calls and errors, prompt/generated tokens.
- Not comparable with serial runs: `wall_s` (chats share the GPUs). Experiments about time (patch 69 parallel reads,
  effort time) stay on run.py.
- Open risk: Odysseus's 30-60 s side-call timeouts under load. Must be checked before use.

## Tested
- Offline, with run.py's I/O stubbed (`tests.txt`, 4/4):
  - concurrency 3 reached, all 12 keys done, result.json has all of run.py's fields;
  - tokens taken from usage, not the mixed counters;
  - canary only while drained, and a repair requeues and still uses all chats;
  - a fatal error stops with a resume command, and the resume finishes;
  - cache rules.
- The proxy against a fake upstream on spare ports: slot tags, global tag, bad slot/tag rejected, prefix stripped,
  usage recorded.

Two bugs the tests caught and I fixed: idle workers quit when the queue looked empty, so a cache-repair redo ran on
one chat; and a wrong expectation about how many tasks get redone.

## Not yet verified (needs the GPUs + an idle dev Odysseus)
1. Restart the proxy with this version.
2. Validation: the same subset with run.py and with prun.py at concurrency 2. Compare success, tool errors,
   timeouts and http errors. Switch over only if they match.
3. Measure the real tasks/hour gain.

## Validation plan (fixed in advance, user rules of 2026-12-26)
- `PREREG.md`: 12 tasks × 2 repeats.
  - Serial (run.py) then concurrency 2 (prun.py), back to back, same server/settings/effort high.
  - Proxy restarted once before both arms.
  - Pass only if: concurrent passes >= serial passes, and timeouts, tool errors, and HTTP errors + client-gone are
    not higher. Wall time and cache rate are not part of the rule.
- `validate.sh` runs it after the overnight queue and postqueue finish (it is not part of either). Each arm is
  resumable.
- `validate.py` applies the rule mechanically. Self-test on fake runs (`validator-selftest.txt`): one lost pass
  → FAILED.
- Concurrency 2 only, to start. No experiment switches to concurrent until the user has seen the validation result.

## Found 2026-12-26: the server handles one request at a time
- The image profile (/opt/glm53/configs/2x3090-256k-agent.env) has MAX_NUM_SEQS=1, and the running server has
  `--max-num-seqs 1`. Concurrent chats on it would only queue, and queueing is what triggers Odysseus's side-call
  timeouts.
- So the validation starts with step 0 (PREREG.md):
  1. Restart MY sandbox server with `servers/glm53-cc.sh`: MAX_NUM_SEQS=3 (fallback 2) and
     `--enable-prompt-tokens-details` (exact per-request cached tokens, also under overlap). Dry run in the
     workbench: exactly one line of the image's serve script changes, and it still parses.
  2. `throughput.py`: 1/2/3 simultaneous requests.
  3. Choose N by a fixed rule: stay serial if 2 requests give < 1.30× the aggregate throughput.
- Expectation, honestly: GLM's experts are offloaded to CPU RAM. Different requests pick different experts, so
  batching shares less than on a dense model, and the gain may be small. The throughput step decides.
- Nothing of the user's changes: this is my eval server. The real titan profile stays at 1.
