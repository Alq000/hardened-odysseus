# BACKLOG 3.8: Message stats popup - thinking time/tokens, tool time, prefill speed (patch 40)

**Before:** the popup showed tokens, speed, time, prep, model wait, TTFT, rounds and tool calls. It said nothing
about how long the model thought, how long tools took, or how fast the prompt was read.

**Change:**
- New `src/titan_timing.py` `Timer` observes the agent stream in chat_routes. It reads the already-parsed event dict,
  so there is no extra JSON work.
  - Thinking time: from the first thinking delta until the answer, a tool call or the next step starts.
  - Thinking tokens: number of thinking deltas, about one token each, so shown with "~".
  - Tool wall time: overlapping tool calls are counted once. A tool still waiting for approval isn't counted.
  - `summary()` is merged into the reply's metrics, so it is saved with the message and shows again after a reload.
- `chatRenderer.titanStatRows(metrics)` adds rows after TTFT:
  - Thinking `12.3s · ~1,234 tok`.
  - Tools `4.0s`.
  - Prefill: backend-reported when the backend gives it. Otherwise "Prefill (est.)" = round 1 input tokens / model
    wait, with a tooltip noting that a cached prompt prefix inflates it.
  - Rows appear only when there is data. Values must be numbers, so nothing from the metrics can inject HTML.
- **Not done:** cached prompt tokens / cache hit %. vLLM only reports `prompt_tokens_details.cached_tokens` with
  `--enable-prompt-tokens-details`, which titan's launchers (glm53/qwen4) don't pass. That flag is a launcher
  change, parked in NEEDS-KING.

**Tested:**
- timing_tests.txt: 3/3. A synthetic stream with overlapping tools and a tool left waiting for approval; replay of a
  real glm53 stream (thinking-token count equals the number of thinking deltas, under 20 µs per event).
- js_helper_tests.txt: 7/7 (all rows, backend vs estimated prefill, empty, tiny wait, string values ignored).
- tests_patched_tree.txt: 67 passed, 1 failed. The failure
  (test_chat_route_tool_policy::test_clean_preview_only_offers_browser_for_explicit_or_typed_warm_turns) also fails
  on the dev tree without patch 40. It predates this change and is logged as BACKLOG 1.10.
- The patch applies to a clean tree and is idempotent. chatRenderer.js in the clean tree is identical to the live dev
  copy (the JS part is live now; the Python part is staged until the benchmark ends).

**Pending:** a screenshot of the popup on a real reply after the benchmark. The server half must be live first.
