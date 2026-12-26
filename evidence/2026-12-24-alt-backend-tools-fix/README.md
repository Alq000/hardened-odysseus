# Patch 50 (alternative agent backends): tools were denied and their results weren't saved. Fixed before the Phase 2 race.

## What was wrong (found by the pre-race smoke test, qwen4)
1. **Every tool call was denied** for thin / openai_agents / pydantic_ai: "The exact operation is outside server
   request authority." (`denied_events_before.txt`). Odysseus binds the server request authority with the
   `@with_request_authority` decorator on `stream_agent_loop`, and the alternative path skips that function, so
   no authority was bound and `execute_tool_block` correctly denied everything (fail-closed). Tasks without tools
   passed (R02), but W01 failed on all three backends (`smoke_before.txt`).
2. **Tool results weren't saved** with the reply (no `tool_events` in the final metrics event), so reloaded chats
   showed no tool cards and the harness saw 0 tool calls. Results shaped as stdout/stderr also showed empty
   output in the live tool card (`smoke_mid.txt`: tools run, the model answers correctly, every grounded check fails).

## Fix (src/titan_harness, patch 50 in odysseus-patches.py)
- `__init__.py stream_for`: wraps the alternative stream in the **same** `with_request_authority` decorator with
  `stream_agent_loop`'s signature (`init_stream_for.txt`). The backends get exactly the grants Odysseus's own loop
  would get, no more and no less; approvals and exact-approval continuations use the same code path.
- `turn.py` (`turn.py.diff`): the tool card output also reads stdout+stderr. `metrics()` now carries `tool_events`
  (with screenshots removed, the same as Odysseus's saved events), so the reply is saved with its tool cards.

## Tests
- Smoke on the dev Odysseus, qwen4, 10 tool tasks (B01, W01, X01-X08) x 3 backends: **30/30 pass**
  (`smoke_after.txt`; before: 3/30, with only X07 passing).
- Saved chat metadata now has the real tool outputs (`saved_tool_events_after.txt`: fib.py output through 6765).
- Patch set 1-51 applies to a clean upstream worktree, and the live tree matches it apart from `.env.example` (`clean_tree_patch_apply.txt`).
- After the race, a real chat in the dev UI on the pydantic_ai loop: both tool cards (ws_write_file, ws_run_bash) shown
  live and **still there after a page reload** (`pydantic_ai_chat_tool_cards_after_reload.png`). Minor: after the
  reload the cards are listed under the answer (live: above it).
- The regression test is now in the dev tree too: tests/test_titan_harness_authority.py + test_titan_harness.py, 13 passed.

## Impact
The earlier backend tests (harness-backends evidence) only covered tool-free paths and the toolmode switch. Any
race before this fix would have measured "no tools" for the three alternative arms.

## Regression tests (tests/test_titan_harness_authority.py, added to patch 50)
The older patch-50 tests mocked `execute_tool_block`, so they could not see the missing authority. New tests:
authority bound and scoped to owner/session/workspace; the route's authority is used unchanged (no added grants);
the odysseus backend is untouched; tool_events are saved without screenshots; the card output handles each result shape.
- fixed tree: **8 passed**
- tree built from the previous patch file: **5 failed** (authority None, no tool_events, empty stdout)
