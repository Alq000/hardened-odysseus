# Patch 48: the system prompt stays the same between agent rounds

## Problem (qwen4 baseline proxy logs)
- In 14 of 152 follow-up agent calls, the system prompt lost its "Document rules" section at character ~2,300 of ~4,500.
- Cause: Odysseus re-assembles the prompt every round from that round's tool retrieval, and the rule sections follow the retrieved tools. titan offers a **fixed** tool set (patch 8, `ODYSSEUS_FIXED_TOOLS`, which includes `create_document` / `update_document`), so the tools sent never changed. Only the prompt text did.
- Cost: everything after the change is recomputed. With Qwen's chat template the tool schemas come after the system text, so that's roughly the whole ~10K-token tool block plus the conversation.
- 2 more calls (R12) gained cookbook/skill rules, because that task's tool set itself grew. This patch can't fix that case.

## Fix
`_assemble_prompt` (agent_loop): when a fixed tool set is configured, the tools from it that the prompt knows about are added to the retrieved set (still minus disabled ones). Tool notes and rule sections then come out the same every round. Without `ODYSSEUS_FIXED_TOOLS` nothing changes.

## Tests
- `e2e48.txt`: round 1 retrieved the document tools, round 2 didn't (as in the logs), titan's launcher default fixed set.
  - Fixed set on: **byte-identical** prompts in both normal and compact mode, and the Document rules are present.
  - Fixed set off: unchanged upstream behaviour (prompts differ).
  - Cost: round 1's prompt gains the notes for always-offered tools it hadn't retrieved: +465 characters (~130 tokens) in compact mode, paid once and then cached.
- `tests_patched_tree.txt`: 238 passed, 4 failed. All 4 are in `test_tool_policy.py` and fail identically without patch 48: they check upstream search-query wording that patch 29 deliberately changed.
- `patch_apply_clean_tree.txt`: applies cleanly; idempotent.

## Not yet verified
Cache hit rate on a live run: part of the A/B after the benchmark, together with patches 42/44.
