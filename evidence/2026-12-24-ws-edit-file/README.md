# ws_edit_file + known-tool lists (BACKLOG 1.9, and a gap in patch 34 found on the way)

**Why:** in eval X01 r1, after a failing test, the model had no way to edit part of a file in titan's workspace. It
called `ws_edit_picture` as if it were a file editor, then gave up. Upstream has `edit_file`; titan's sandbox only
had `ws_write_file` (rewrite everything).

**Changes:**
- files/ws_mcp.py (titan-only, needs promote): new tool `ws_edit_file(path, old_text, new_text, replace_all)`.
  - The edit runs inside the chat's own container (`python3 -I -c`, arguments as JSON on stdin, never in argv).
  - old_text must occur exactly once unless replace_all is set. File mode is kept. The write is atomic
    (tmp + replace).
  - Clear errors for not found (with a CRLF hint), ambiguous, missing file, binary file and empty old_text.
    `..` is refused by `inside()`.
- Patch 38 (Odysseus):
  - ws_edit_file, ws_show_file and ws_video_remember go into titan's known-sandbox-tool lists (tool_capabilities,
    effect_adapters). Before, they were `known=False`: every effect, so an approval prompt each call, plus an
    "External operation … not verified" line. ws_show_file (patch 34) had this gap too.
  - `_titan_ws_alias` maps ws_edit_file to `edit_file`, so the fact-checker records the edit.

**Tested:**
- ws_edit_file_tests.txt: 5 new tests (container simulated by running the same argv locally) plus the 5
  ws_show_file tests: 10 passed.
- After patch 38, every ws_* tool titan offers is known=True. An edit through ws_edit_file satisfies a required
  artifact.
- upstream_tests_patched_tree.txt: 569 + 116 upstream tests (evidence, completion, identity, effects,
  capabilities, titan_show, titan_status) pass on a clean tree with patches 1–38.

**Not yet verified:** a live chat in dev using ws_edit_file. That needs the dev workspace server, which runs titan's
ws_mcp.py, not this copy, so it only goes live after promote. Checking the dev Odysseus side after the benchmark.
