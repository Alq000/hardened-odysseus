# 2.5.1 adaptive thinking: the hook (patch 41). Measurement pending.

**What it does:** with `TITAN_ADAPTIVE_THINKING=1`, each chat message gets a tier from `src/titan_thinking.py`'s
classifier (regex rules, about 26 µs, tuned on the eval and answer-fit prompts):
- **none** → `thinking_token_budget = TITAN_THINK_BUDGET_NONE` (0).
- **short** → `TITAN_THINK_BUDGET_SHORT` (512).
- **full** → no cap.

Messages right after a tool-using reply, or with attachments, are always "full"; short follow-ups inherit a higher
earlier tier. An explicit "thinking off" from the user is respected and never turned on. The tier and budget are
added to the reply's metrics (`thinking_tier`, `thinking_budget`).

**Why only the budget (design decision, from reading the models' own templates):**
- GLM-5.3-Flash's template has no `enable_thinking`. Its only control, `reasoning_effort`, is printed as the first
  line of the prompt ("Reasoning Effort: …").
- Qwen4's encoder (`encoding_qwen4.py`) inserts "Reasoning effort is set to …" as the first system message, and
  "off" also re-renders past assistant turns.

Switching either per turn would rebuild the prompt from token 0, so the whole prefix cache would be lost every time
the tier changes. vLLM's `thinking_token_budget` is applied in the sampler, so the prompt stays byte-identical.

**Hooks:** chat_routes (decide after the model is final; set a context variable at stream start; add the tier to
the metrics) and llm_core's streaming payload builder (local endpoints only, never hosted APIs).

**Tested (no GPU, nothing live):**
- e2e_payload.txt: the real `llm_core.stream_llm` against a local fake OpenAI server that records the request body.
  No decision → no field; none → 0; short → 512; full → no field.
- titan_thinking tests: 6/6 (inert unless enabled, explicit off respected, agentic follow-up stays full, hosted
  endpoints never get the field).
- tests_patched_tree.txt: 206 tests (llm_core, thinking, titan) pass on a clean tree with patches 1–41.

**Not verified yet, after the glm53 benchmark:**
1. That this vLLM build honours `thinking_token_budget` with titan's launch flags. It may need `--reasoning-config`;
   test with a direct curl on the GPU workbench.
2. That the context variable reaches the agent's model calls in the running app (dev restart with the env var).
3. The measurement the task asks for: answer-fit + eval set, adaptive vs always-on. Thinking/answer tokens, time,
   scores; GPU clocks and power recorded.
