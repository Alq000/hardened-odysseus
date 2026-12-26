# Teacher takeover read the wrong "user request" with titan's patches (patch 58, staged)

## What was wrong
Upstream's `tests/test_nested_invocation_ownership.py::test_real_agent_teacher_boundary_and_provider_count` (3 cases)
failed only on the titan-patched tree (BACKLOG 1.14, parked since the 12-24 full-suite run).
- **Bisect** (patch file applied block by block on clean copies, 6 steps): the first failing block is **patch 6**.
  Patch 6 moves the per-turn context (date/time, skills list, open document, ...) into ONE user-role message after
  the latest message, so the prompt prefix stays identical for the model server's cache.
- **Cause** (debug prints in a throwaway tree): when the student model gives up ("I can't do this."), Odysseus hands
  the turn to a teacher model. `run_teacher_inline` takes the user's request from the *last user-role message*,
  which with patch 6 is the context block, not the request. The teacher's note then leads with the date/skills text,
  and the teacher's own run is refused: `The exact operation is outside server request authority.` The teacher
  never answers.
- **Impact on titan:** teacher escalation is off on titan (needs `teacher_enabled` + a teacher model), so nothing
  broke in use. It would break the moment the feature is switched on.

## Fix (`teacher_escalation.py.diff`, one line)
Skip messages marked `_agent_injected` when looking for the request. Upstream already marks its own injected
messages that way (`"_agent_injected": "context"`, agent_loop.py ~13276), and patch 6's context message carries the
same mark, so this follows upstream's own convention.

## Tests (`tests.txt`)
| tree | test_nested_invocation_ownership.py |
|---|---|
| clean upstream | 28 passed |
| + titan patches without 58 | **3 failed**, 25 passed |
| + titan patches with 58 | **28 passed** (and all 104 titan tests), patch set applied twice: idempotent |

All 32 upstream test files that mention "teacher", on the patched tree: 1561 passed, 9 failed, all already known:
test_tool_policy ×4 (documented expected), test_live_fallback_round_attribution ×3 (fail on clean upstream too),
test_request_authority ×2 (patches 16/24 by design, see evidence/2026-12-24-full-upstream-suite).

## Not verified
- No live teacher run (it needs a second model configured as teacher in dev). Staged in the patch set; not applied to
  the dev instance yet (no Python edits while the GPU queue runs).
