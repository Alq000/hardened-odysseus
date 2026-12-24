# Full upstream test suite on the titan-patched tree (2026-12-24)

Goal: run all 1308 upstream test files (one pytest per file, `ulimit -v 6000000`) on a clean worktree with
odysseus-patches.py applied, and sort every failure into: caused by a titan patch (fix it or document "by design"),
fails on plain upstream too, or sandbox environment (e.g. no `playwright` for node).

## Fixed so far
- **titan_instructions (patches 13/20)** crashed with AttributeError when the memory store has no `memory_file`
  (test fakes, other stores) or the request has no `headers` (internal callers). Both now fall back to the safe
  answer: nothing counts as user-written / not the memory page.
  - before: `before_fix_memory_tests.txt` (6 failed, 10 passed); after: `after_fix_memory_tests.txt` (16 passed).
  - diff: `odysseus-patches.diff (also patch 49)`.

## Triage (in progress)
- `test_containment_process_tree.py` (2): environment. The killed processes are left as zombies (`[sleep] <defunct>`,
  parent 1) because PID 1 in this sandbox is `sleep infinity`, which never reaps children; the test's `gone(pid)` sees
  a zombie as alive. Not a titan or upstream bug.
- `test_codeql_security_js.py`, `test_document_*` (rich editor, save status, toolbar...): environment, node can't
  find the `playwright` package in this sandbox.
- `test_chatgpt_subscription_usage_js.py` (2): environment, node's WebAssembly can't allocate under `ulimit -v`.
- Same failure count on plain upstream (42 files in part 1): not titan's; see `part1_failing_files_on_upstream.txt`
  vs `part1_failing_files_on_titan.txt` (titan = all patches applied, after the fixes here).

### Caused by titan patches (part 1: test files a-l)
| test | patch | verdict |
|---|---|---|
| test_chat_processor_pinned_memory (6), test_memory_routes_session_owner (1) | 13/20 | FIXED (see above) |
| test_env_reference (4): titan's ODYSSEUS_FIXED_TOOLS / ODYSSEUS_EXTRACT_IDLE_S not in the config reference | new 49 | FIXED: patch 49 adds both to the reference notes and regenerates the page (`before/after_patch49_env_reference.txt`: 4 failed -> 15 passed) |
| test_agent_rounds_exhausted::test_approval_continuation_cannot_fallback_into_host_shell | 15 | by design: an approved action that fails with an ordinary error goes back to the model instead of ending the turn. The test's security checks (only the approved tool runs, no host_shell) still pass; it fails only on the missing "could not run" final message. Any other tool the model picks next goes through its own approval. |
| test_chat_route_tool_policy (1) | 16 | by design: Odysseus's private_browser is replaced by titan's br_* browser |
| test_agent_loop::test_web_search_followup_keeps_prior_browser_subject_anchor | 29b | by design: searches keep the model's own words (no words glued from the user message) |

### Part 2 (test files m-z): titan-only failures
| test | patch | verdict |
|---|---|---|
| test_tool_policy (4) | 29 | by design (known): searches keep the model's own words |
| test_request_authority::test_browser_fallback_..., test_product_turn_contract_route (1) | 16 | by design: private_browser replaced by br_* |
| test_request_authority::test_unknown_intent_has_no_generic_execution_floor | 24 | by design: create/update_document are always admitted (Odysseus still asks before writing) |
| test_popup_opener_isolation_js (1) | 35 | by design: the HTML runner no longer opens a same-origin popup with document.write at all (sandboxed artifact frame instead), so the popup-opener check has nothing to find |
| test_nested_invocation_ownership::test_real_agent_teacher_boundary_and_provider_count (3) | ? | UNRESOLVED: with all patches the provider is called once (by the teacher run) instead of twice. Teacher escalation needs a hosted "teacher" endpoint, which titan doesn't have (no internet for models), so the feature is unused there; parked in BACKLOG to bisect. |

All other part-2 failures are identical on plain upstream (`part2_failing_files_on_upstream.txt`).

## Summary
- 1297 test files run per file (patches 1-46 tree: `fullsuite_per_file_patches1-46.txt`, raw per-file listing kept locally, not in the public copy); failing files re-run on
  the full patch set (1-49) and on plain upstream.
- Fixed: 3 titan-caused failures groups (patches 13/20 hardening, new patch 49).
- By design: patches 15, 16, 24, 29, 29b, 35 (each documented above).
- Unresolved: teacher-escalation test (feature unused on titan).
- Environment-only: playwright missing, zombie reaping, node wasm under ulimit.
