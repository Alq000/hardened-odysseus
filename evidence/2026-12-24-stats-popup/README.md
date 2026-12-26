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

**Browser check (12-24, patches 1-51 live in dev):** the popup on an existing glm53 eval reply
(`01-stats-popup-existing-reply.png`, cropped to the popup) shows patch 40's **Prefill (est.)** row: 767 tok/s
(round 1's 66.9K input tokens / 16.7 s model wait; most of the prompt came from the prefix cache, hence "est." and the
tooltip). The **Thinking** and **Tools** rows need the server half (src/titan_timing.py), which records them for new
replies only; this reply predates it. **Still pending:** a screenshot on a new reply (needs a model turn; the GPU server
is busy with the cache hunt).

## Update 12-24 16:40: checked on new replies, two fixes
- New reply on Odysseus's loop (qwen4): Thinking, Tools and Prefill (est.) rows are filled in (`02-stats-popup-new-reply.png`).
  **Bug found:** "Thinking 0.0s · ~214 tok". Odysseus's completion gate (src/agent_runtime/completion.py, upstream) holds
  answer and thinking deltas back until the turn ends, so the route's timer saw them all in one burst.
  **Fix:** the route binds its timer in a context variable and the outermost gate (parent journal None, so not
  subagents) feeds it the live events; the route's delayed copy is then ignored. Alternative loops (no gate) are unchanged.
  After: "Thinking 1.0s · ~61 tok", still shown after a page reload (`03-stats-popup-live-thinking-after-reload.png`).
- **Prefill (est.)** showed 109,583 tok/s when the prompt came from the prefix cache. An estimate above 20,000 tok/s (far
  above any real prefill on 2x3090; vLLM logged about 1.2K/s average for qwen4, glm53 767) now reads "prompt mostly cached".
- Tests: tests/test_titan_timing_live.py (2 new) + test_titan_timing + titan_harness: 18 passed. The upstream
  completion-gate tests: 169 passed. The patch set applies to a clean tree and the live tree matches it apart from .env.example.
- Diffs: titan_timing_live.diff, completion_live.diff, chat_routes_bind.diff, chatRenderer_prefill.diff.
