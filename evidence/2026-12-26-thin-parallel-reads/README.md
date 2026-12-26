# Parallel read-only tool calls in the thin loop (titan patch 69), off by default

## 1. What exists (checked in code)
- **Odysseus's own loop runs tool calls one at a time.** `src/agent_loop.py:32234` (`for i, block in enumerate(tool_blocks):`)
  starts each call as a task (`:33562` `_tool_task = asyncio.create_task(_run_tool())`), only to stream progress
  events, and awaits it (`:33573` `desc, result = await _tool_task`) before the next call. No gather.
- **trigger_research does search in parallel internally.**
  - `src/deep_research.py:1148-1149`: "Search all queries in parallel", `asyncio.gather(*search_tasks)`.
  - `:1210-1225`: page fetch and extraction under `asyncio.Semaphore(self.extraction_concurrency)` and `gather`.
  - Concurrency defaults to 3, max 12 (`:382`), and is capped at 2 for local model servers (`:463`).
  - So deep research is already parallel; ordinary agent rounds are not.

## 2. Change (src/titan_harness/thin.py, written by patch 50; setting `titan_parallel_reads`, default false)
- `_batches()` splits one reply's calls, in order, into batches. A call joins a parallel batch only if all three hold:
  1. Its name is a read-only tool: web_search, web_fetch, br_read, br_screenshot, ws_read_file, ws_list_files,
     ws_view_image, read_file, ls, glob, grep, pdf_extract, extract_text, inspect_media, youtube_tool. (Titan's MCP
     tools all report the same capability class, so capabilities alone can't tell reads from writes; hence a name
     list.)
  2. The approval gate allows it right now (`decision_for`).
  3. Unless it is the first call of the batch, its capabilities can't be blocked by results arriving before it (no
     `POST_EXTERNAL_BLOCKED_EFFECTS`). This keeps the gate deciding every call exactly as it would serially. Example:
     web_fetch (network_egress) can start a batch but never join one behind a search, because the search result
     could arm the gate.
- Everything else runs alone, in order: writes, installs, clicks, mail, ask_user, anything needing approval. A batch
  never crosses a write.
- Results: the batch is run with `asyncio.gather`. UI chunks and tool messages are then emitted in the model's
  original call order, so the next prompt is byte-identical to serial execution (cache-safe).
- Approval flow, plan mode, and the patch 67/68 logic are unchanged (same per-call code path).

## Tests (`test_titan_harness_parallel.py`, 6 tests, fake model + slow fake tools)
1. 3 searches of 0.6 s each finish in < 1.2 s (serial ≥ 1.8 s) and start within 0.3 s of each other.
2. Off by default: strictly one after the other.
3. Finishing order fast < medium < slow, yet the tool messages go back as c0, c1, c2 with the right contents, and the
   UI cards come out in order.
4. search + write + search: strictly sequential.
5. A call the gate doesn't allow is not batched: the two searches run, the fetch becomes the usual approval card,
   and the turn ends there as before.
6. Batch shapes: [fetch, search, search] → one batch of 3; [search, fetch] → 1+1; [search, write, search] → 1+1+1;
   [br_read, ws_read_file] → 2; [br_click, br_read] → 1+1.

Results:
- The old thin.py fails 3 of the 6 (`before.txt`). The 3 that pass are the serial-behaviour tests.
- Clean tree, patches applied twice: 170 passed (`clean-tree-tests.txt`).

## 4. Still to do (needs the GPUs)
Measure on the research and browse tasks (R*, B*, X04, X08) with thin and the setting on vs off: wall time per
round and success. Planned after the app-building arms. Until then this is unit-tested only.
