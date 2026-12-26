# Cache canary false alarm on qwen4 → canary and titan gate now compare meaning, not wording

## What happened
The qwen4 Phase 2 race stopped in the openai_agents arm: "prefix cache gives different answers than a
cache-bypassed request". Every answer, cached or not, said **RFC 2606**, which is correct
(`race_canary_false_alarms.jsonl`). The canary compared the **first 8 words exactly**. At temperature 0 on qwen4
with 2 GPUs, the cached and bypassed sides still word things differently, and do so systematically: cached prefers
"**RFC 2606** reserves…", bypassed prefers "The top-level domain **.example** is reserved by…". The cached prefix
is computed with other batch shapes, so the float rounding differs and greedy decoding picks a different opening.
The canary worked for glm53 (36 healthy checks today and both real incidents caught), but this prompt on qwen4 tripped it.

Real corruption looks different (`real_corruption_glm53_checks.jsonl`): bypassed = `tool:br_open` 3/3, cached =
"It looks like your message came through empty" / "" / "Hi! I'm ready to help". The model never saw the question.

## Three bugs fixed
1. **Harness canary** (`evals/harness/cache_canary.py`): an answer is OK if it matches the bypassed answers in kind
   (same tool name, or text) and, for text, has a word-set Jaccard of at least 0.25 with them, compared over the whole
   answer instead of the first 8 words.
   Live on the request that tripped it, 5 times: **5/5 healthy** (`new_canary_live_qwen4.txt`: same varied
   wording, now 3/3 vs 3/3). The recorded real corruption (text vs `tool:br_open`, or unrelated text) is still caught.
2. **Harness self-heal** (`run.py`): a "reset" that returned HTTP 404 (no dev endpoints, e.g. qwen4) followed by
   a healthy recheck was counted as "repaired", and good tasks were redone. Now it counts as a one-off mismatch:
   the tasks stand. Stub test, 6 scenarios (`selfheal_stub_test.txt`, script `evals/harness/selfheal_stub_test.py`).
3. **Redo double-counting** (`run.py`): a canary redo moved the result folder but not the task's proxy records, so
   the redone tasks counted the old and the new model calls (2 calls / 22K tokens instead of 1 / 11K). Both are
   moved now. The 5 affected openai_agents tasks were redone cleanly (1 call / 11,132 tok). odysseus and thin
   had no redo.

## Same risk in titan's gate (staged for promote, `llm_gate.py`)
The gate's cache watch compared the first 6 words. With the measured systematic rephrasing it could flag a healthy
qwen4 server, and its repair path ends in `cache_bad` (every chat gets 503 until a restart). Now: same tool calls and word
overlap of at least 0.25 over a 48-token probe (was 16). Tests (`gate_tests.txt`): **35 passed**. The new
"systematic rephrasing" test **fails on the old gate** (it would have flagged it); the new "answers another
question" corruption test passes on both.

## Files changed
- evals/harness/cache_canary.py, evals/harness/run.py, evals/harness/selfheal_stub_test.py (new)
- titan-browser/files/llm_gate.py, titan-browser/tests/test_llm_gate_cache.py (promote item, NEEDS-KING)
