# BACKLOG 1.4: "The task is incomplete: required artifacts lack successful mutation evidence" on files that exist

**Symptom:** in the qwen4 baseline, 7 of the 12 runs whose prompt names an output file (W01, W02 ×2, W04 ×2, X01 ×2)
got Odysseus's "The task is incomplete … Missing artifacts: …" notice, even though the model had written those
files successfully. In X01 r1 the answer was also stitched from repeated round texts (the "garble").

**Root causes (both in Odysseus's fact-checker, src/agent_evidence.py and src/agent_runtime/identity.py):**
1. The paths don't match. titan's sandbox tools report `/work/<file>`; upstream's virtual workspace is `/workspace/<file>`
   (`artifact_identity` folds `/workspace/x` into `workspace:x`). So `/work/duration.py` never matched the required
   `duration.py`. Patches 21/23 already map ws_* tools to native ones but kept the `/work/` path.
2. The test run isn't recognised. `python3 test_duration.py` (a unittest.main() script) is not counted as a test
   run; only pytest and `-m unittest` are. So "write tests and run them" prompts stayed "needs verification".

**Fix, patch 37:**
- `_titan_virtual()` makes `/work/x` count as `/workspace/x` on both sides of `_artifact_path_matches_required`, the one
  matcher used by evaluate(), the prose-claim check and later-effect tracking. Answer text that says /work/x still
  matches.
- `is_test_command` also accepts `python[3] [dir/]test_*.py` / `*_test.py`.

**Tested (no live code touched; the benchmark is running):**
- simulation_before_after.txt: the real events of all 12 qwen4 runs, with requirements inferred from the real
  prompts, through the real `completion_answer`. Incomplete notices go from 7 to 1. The remaining one (X01 r1) is
  true: its last test run exited 1.
  W01/W02/W04 → satisfied; X01 r2 → verified.
- patched_code_on_eval_runs.txt: the same check using the patched files from a clean tree (no monkeypatching).
- upstream_tests_patched_tree.txt: 569 upstream tests for evidence, completion and identity pass on the patched tree.
- patch_apply_clean_tree.txt: patches 1–37 apply to a clean tree; a second run is idempotent.

**Not yet verified:** a live rerun of W01/W02/W04/X01 in dev after the benchmark (planned).
**Impact on the Phase 1 numbers:** these notices are an Odysseus harness loss, not a model loss. The report will
list it.
