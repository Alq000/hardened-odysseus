# 2.5.5: harness notes stay in place (patch 42). Measurement pending.

**Problem (measured on the qwen4 eval baseline, eval proxy counters):** Odysseus adds mid-turn instructions as
system messages (loop breaker, "assess the returned sources", "web_fetch is available", …). llm_core merges every
system message into the first one, which puts the instruction thousands of tokens away from where the model is
reading and rewrites the system prompt.

| agent calls | count | prefix-cache hits | recomputed per call |
|---|---|---|---|
| first call of a task | 66 | 74% | ~3.7K tokens |
| later call, system prompt unchanged | 81 | 86% | ~2.3K |
| later call, system prompt changed | 13 | 16% | ~8.4K |

That is about 80K extra recomputed prompt tokens per 66-task run. Separately, a "Document rules" section is
dropped from the middle of the system prompt in later rounds (8 of the 13 calls). That needs a stable per-turn
system prompt, which is a separate item.

**Fix, patch 42 (off unless `TITAN_TRAILING_NOTES=1`):** in llm_core's three send paths, a system message that comes
after the conversation has started is sent where it was added, as a user-role message starting with
"[Note from the agent harness, not the user]". The leading system prompt stays byte-stable.

**Tested (no GPU, nothing live):**
- e2e_messages_sent.txt: the real `llm_core.stream_llm` against a local fake OpenAI server. Unset: note merged into
  the system prompt, as upstream does. Set: system prompt unchanged, and the note follows the tool result.
- tests_patched_tree.txt: 224 tests (titan messages/thinking/timing, llm_core) pass on a clean tree with patches
  1–42. The patch applies to a clean tree and is idempotent (3 sites).
- One upstream test file (test_llm_core_reasoning_content_fallback.py) runs the whole agent loop and needs more than
  6 GB RAM. It fails with MemoryError under a 6 GB cap on plain upstream and on the patched tree alike
  (heavy_upstream_test_memoryerror_patched.txt). Without a cap, the combined run was OOM-killed while the benchmark
  was using the machine. Under a 4 GB cap on its own it passed 3/3 once. This is not related to the patch.

**Not verified yet:** an A/B on the eval set with the switch on vs off (cache hit rate, pass rate, time; GPU
clocks and power recorded).
