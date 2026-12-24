# Patch 46: no "External operation … not independently verified" line after the agent browser or mail reads

## Is the line useful? (checked against the eval answers)
- It appeared on **38 of 166** answers (qwen4 baseline 20/92, glm53 run 18/74 finished so far).
- **37 of those 38 answers were correct.** The other one (qwen4 B03.r2) failed because the model sent an empty reply; the line had nothing to do with it.
- It was always triggered by the agent browser's tools: `br_open` / `br_read` / `br_scroll` change nothing. `br_click` / `br_type` already pass through titan's approval card and show in the live preview.
- It never pointed at a real problem.

## Change
`src/agent_runtime/effect_adapters.py`, in the same list patches 21/22/25/27/38 extend: the browser tools (`br_open`, `br_read`, `br_scroll`, `br_screenshot`, `br_back`, `br_check_site`, `br_click`, `br_type`, `br_press`, `br_new_password`) and `mail_list` / `mail_read` no longer count as unverified remote effects.

**`mail_send` keeps the line.** An email can't be taken back, and "the server said sent, nobody checked delivery" is still a fair thing to say.

## Tests
- `tests/test_titan_external_notice.py` (new, shipped with the patch): the real effect journal with titan's tool names.
  - With patch 46: 7 passed (`regression_test_with_patch.txt`).
  - Without it: the 6 browser/mail cases fail, i.e. they are flagged (`regression_test_without_patch.txt`).
  - `mail_send` is flagged either way.
- `tests_patched_tree.txt`: 132 passed (every Odysseus test about effect adapters / disclosures).
- `patch_apply_clean_tree.txt`: applies cleanly; a second run is idempotent.
  - First version: it changed the line that patch 38 uses as its "already applied" marker, so the second run failed.
  - Fixed by adding the names on a line before it.

## Not yet verified
A live chat in the dev Odysseus showing the answer without the line. The Python half goes live after the running benchmark.
