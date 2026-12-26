# The thin agent loop now sends the chat UI's events (patch 55, staged)

## Why
The agent-loop race (`2026-12-24-phase2-race`) scores answers and tool calls, not the chat UI. Before the thin loop
can become the default, it has to drive the same UI as Odysseus's own loop. A code audit of the events each loop
sends showed the gap:

| UI event | Odysseus's loop (`src/agent_loop.py`) | thin loop, before |
|---|---|---|
| `tool_start`, `tool_output`, `agent_step`, `final_response`, `ask_user`, `metrics`, thinking/answer deltas | yes | yes |
| `web_sources`: source chips under a web search | yes | **no** (and the raw `<!-- SOURCES: … -->` marker stayed in the tool text) |
| `doc_stream_open` / `doc_stream_delta` / `doc_update`: the document editor opens and fills live | yes | **no** |
| `doc_suggestions`: suggested edits in the editor | yes | **no** |
| `ui_control`: UI changes requested by a tool | yes | **no** |
| `plan_update`: the plan panel updates | yes | **no** |
| `generated_image`: inline image card | yes | **no** |
| `compacted`, `tool_progress`, loop-breaker / completion-gate notices | yes | no (see "Not done") |

So on the thin loop the tools ran, but the editor, plan panel, source chips and image cards would have stayed empty.

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
`src/titan_harness/turn.py` (written by patch 50; shared by every alternative loop): after each tool result,
`_ui_events` sends the same events, in the same order and with the same fields, as Odysseus's loop:
web sources (and strips the marker from the model's copy, as Odysseus does), the editor stream (only after a
successful document tool, using Odysseus's own `_document_stream_events`), `doc_update` / `doc_suggestions`,
`ui_control`, `plan_update`; `_image_events` sends `generated_image` after the tool card. Same for approved-action
continuations. Diff: `turn.py.diff`. New test file (patch 55): `test_titan_harness_ui_events.py`.

## Tests (`tests.txt`)
- On a clean upstream tree with all patches: the 7 new tests + the existing harness and authority tests,
  **24 passed**.
- The same 7 tests against the old `turn.py`: **7 failed**.
- The patch set applies to a clean tree and a second run changes nothing.

## Not done / not verified
- **Not in the dev instance yet**: applying it would reload the app while tonight's GPU queue runs, and would change
  the thin loop between runs. It goes into dev after the queue, followed by a browser check of the editor, plan
  panel and source chips on the thin loop (screenshots).
- Tonight's confirmatory thin-loop run measures the loop without patch 55. The only model-visible difference is
  the stripped sources marker in web-search results.
- Not ported: live tool progress (`tool_progress`) and Odysseus's loop-breaker / completion-gate machinery.
- **Context size is mostly covered already:** session compaction (`maybe_compact`) and history trimming
  (`trim_for_context`) run in the chat route (`routes/chat_helpers.py` ~1270-1282) before either loop starts, so
  the thin loop gets them too. Only growth *within* one turn is uncompacted, and the thin loop bounds it: at most
  20 rounds × 24,000 characters per tool result, about 130K tokens in the worst case. That fits GLM-5.3-Flash's
  262K window; for a smaller window it would need a test before the default changes.
