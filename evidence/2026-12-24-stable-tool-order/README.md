# Patch 44: one tool order on every agent round (prefix cache keeps the tool schemas)

## Problem (qwen4 baseline profile)
The first agent round of a turn offers the tools sorted by name, with sorted JSON keys (the turn contract sorts them). Rounds 2+ come from another path, in registration order and with a different key order.

Same 37 tools, different bytes: the prompt diverged about 3 characters into the tool block. vLLM then recomputed the whole ~10K-token tool block on every later round.

It happened in 20 task runs of the qwen4 baseline (every task that used `web_fetch`). In R12 the tool set itself also grew (37 to 51 tools), which this patch can't fix. Together with the 2 harness-note breaks (patch 42), the profile counted 88.6K recomputed tokens over 89 follow-up calls.

## Fix
`llm_core`: a helper `_t44_canonical_tools()` sorts tools by name and keys (JSON round-trip with `sort_keys`). It's applied at the two places the OpenAI-compatible and Ollama payloads get `tools`.
- Round 1 is unchanged: it was already in this order.
- `_alias_harmony_tools` keeps its contract: 2 upstream tests require it to keep order and identity. My first version put the sort inside that function and broke those tests, so I moved it.

## Tests
- `e2e44_*.txt`: the real tool lists of round 1 and round 2 of qwen4 R08.r1, sent through the real `stream_llm` to a fake OpenAI server:
  - patched: tool blocks **byte-identical** (38339/38339 characters in common);
  - unpatched: they diverge at character 3.
- `tests_patched_tree.txt`: 345 passed (llm_core*, harmony, ollama and titan tests; all patches applied to a clean tree).
- `tests_payload_related.txt`: 555 passed (every test file that builds tool payloads or calls `stream_llm`).
- `patch_apply_clean_tree.txt`: applies to a clean tree; a second run is idempotent.

## Not yet verified
- Cache hit rate on a real run: an A/B on the eval set after the benchmark, comparing cache hit % and prompt-time per follow-up call.
- Whether the order shift changes tool choice in rounds 2+: the eval A/B covers that too. Round 1 already used this order.

## Files
`titan-browser/files/odysseus-patches.py` (patch 44, see `odysseus-patches.diff`).
