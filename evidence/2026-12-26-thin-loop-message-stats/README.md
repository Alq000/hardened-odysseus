# Message stats (footer tok/s, popup speed / TTFT / context %) and the Continue button on the thin loop (patch 62, staged)

## Why
Found while preparing the thin loop as the default (BACKLOG 2.7). Odysseus's message footer and "Message stats"
popup (`static/js/chatRenderer.js` ~2675-2760) read fields from the turn's `metrics` event. In the race, the thin
loop's metrics lacked most of them (`metrics_fields_race.txt`):

| UI element | field it reads | Odysseus loop | thin before |
|---|---|---|---|
| footer label | `tokens_per_second` | yes | **missing** (the footer fell back to the response time) |
| popup Speed / "Speed (wall)" | `tokens_per_second`, `tps_source` | yes | **n/a** |
| popup TTFT | `time_to_first_token` | yes | missing |
| popup / meter Context % | `context_percent` (+ `context_length`) | yes | missing |
| popup Rounds | `agent_rounds` | (Odysseus) | thin sent `rounds` |
| token counts marked "~" (estimated) | `usage_source` | "real" | missing, so shown as estimates although they were real |
| Total | `total_tokens` | yes | missing |

Switching the default loop would have quietly emptied the stats you see under every answer.

Also: at the round limit Odysseus's loop sends `rounds_exhausted`, and the UI shows "Reached the N-step limit — not
finished. Continue ▸" (chat.js ~4522). The thin loop gave a final answer but never sent it, so there was no Continue
button. It now sends it (the limit is your `agent_max_rounds` setting; the route passes it to every loop).

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed (`patch62.diff`)
- `Turn.metrics()` (shared by all alternative loops) adds the fields from what the loop passes: total tokens,
  usage_source "real" when the server reported usage, `agent_rounds`, tokens/s = output tokens / wall time with
  `tps_source: "computed"` (the same fallback Odysseus's loop uses when the backend reports no timings),
  `context_length` from Odysseus's own `budget_context_for_model()` and `context_percent` from the last round's
  prompt (not the sum over rounds, as Odysseus), and the time to first token.
- thin.py marks the first streamed token (`turn.token_seen()`), passes the last round's prompt size, and now also
  passes token counts when the turn ends with a question to the user or after the last round (before: none).

## Tests (`tests.txt`, `test_titan_harness_stats.py`)
5 new tests (plain answer, tool round, question to the user, unknown context window, round limit): all 5 fail
before, pass after; full patch set on a clean tree: 115 titan + 28 upstream ownership tests pass; idempotent.

## Not verified yet
- No screenshot: the popup needs the patch live in dev (after tonight's GPU queue; then a thin-loop chat, click the
  footer). Endpoint label/round models (model provenance line) are still not sent by the thin loop; the route adds
  `model` itself.
- openai_agents / pydantic_ai get the shared fields but no TTFT (they don't call token_seen); both are dropped options.
