# BACKLOG 1.3: loop breaker → empty reply → HTTP 502 (eval B03 r2, qwen4)

**Chain, from the eval proxy's raw log (failed_request_and_raw_response.json):**
1. br_scroll returned the same text as br_read (BACKLOG 1.2, fixed separately in br_server.py), so the loop breaker
   fired ("unchanged_tool_results") and set `_force_answer`: the next round has no tools.
2. Its instruction ("Stop using tools and give the best final answer…") is a system message. llm_core merges every
   system message into the first one, so the instruction ended up at the end of message 0, about 14K tokens before
   the model's position. The request ends with a tool result.
3. The model (no tools offered) tried another tool call anyway. vLLM returned 40 completion tokens with every
   content delta empty: the tool-call markup was swallowed. Odysseus saw no substantive output, reported
   "All model candidates returned no substantive output" (502), and the user got "Model request failed".

**Fix, patch 36 (src/agent_loop.py, in `_candidate_request`):** on a forced-answer round with no tool schemas
whose request ends with a tool result, append a short user-role note ("[Note from the agent harness, not the user]
Tools are off for this reply…") to the request copy only. History and persistence are unchanged. This covers every
`_force_answer` path (loop breaker, budget, …) in one place.

**Verified:** the patch applies to a clean tree (patch_apply_clean_tree.txt); a second run is idempotent; the
result compiles; it is identical to the staged copy apart from these 11 lines.
**Not yet verified (after the glm53 benchmark):** replay of this exact request with and without the note against
qwen4 and glm53 (does the model answer in text?), plus a live B03 rerun.

**Side finding (for 2.5.5):** the same merging means any mid-turn system note rewrites the system prompt, so the
prefix cache is lost from there on. In the qwen4 baseline, 19 of 160 agent calls (12%) had a different system
prompt from the previous call in the same turn.
