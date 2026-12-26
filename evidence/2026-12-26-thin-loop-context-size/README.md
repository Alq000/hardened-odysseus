# The thin loop doesn't need in-turn compaction: measured prompt sizes vs the model's context

## Why
Odysseus's own loop can compact the conversation in the middle of a long agent turn; the thin loop can't (it was
not ported). Before the thin loop becomes the default (BACKLOG 2.7): can a thin turn outgrow the context?

## Measured (`prompt_peaks.txt`, from the race's proxy logs: the largest prompt of each task)
| race run | median peak prompt | largest |
|---|---|---|
| thin, glm53 | 11.1K tokens | 30.7K (B03 Wikipedia clicking) |
| Odysseus loop, glm53 | 14.0K | 28.2K |
| thin, qwen4 | 11.6K | 26.7K |
| Odysseus loop, qwen4 | 14.4K | 27.5K |

glm53 serves a 262,144-token context (`context_length.txt`, the eval server = titan's image and profile).

## Worst case by construction
A thin turn has at most 20 tool rounds, and each tool result is cut at 24,000 characters (`MAX_RESULT_CHARS` in
turn.py), roughly 6-8K tokens. 20 × 8K + ~12K base ≈ 172K tokens, still under 262K. History from earlier turns is
trimmed and compacted by Odysseus's route before the loop starts, as for Odysseus's own loop.
The largest real thin turn used 12% of the context.

## Conclusion
In-turn compaction isn't needed for the local models. If a model with a short context (e.g. 32K) were used with the
thin loop, a long browsing turn could overflow; that's not a titan configuration today.

## Not verified
- qwen4's context comes from `--max-model-len auto` (fits to the KV memory); not read from a live qwen4 server today.
  Earlier notes record 256K for both local models.

## Also checked: `tool_progress` events (not ported to the thin loop) - nothing lost in titan's setup
Odysseus sends `tool_progress` only for its built-in bash, web search/fetch steps and YouTube; for MCP tools (all of
titan's ws_* and br_*) the progress callback only reaches a fallback path (`src/tool_execution.py` ~1433-1462).
In the glm53 race the **Odysseus loop sent 0 tool_progress events in 92 tasks**; its longest tool calls were
ws_install 20 s, ws_run_bash 15.5 s, web_search 6.8 s (thin: web_search 14.2 s, ws_run_bash 8.4 s). Media jobs
(minutes) aren't in the eval set and can't run in dev; they are MCP tools too, so neither loop sends tool_progress for them
(no difference expected; not seen live).
