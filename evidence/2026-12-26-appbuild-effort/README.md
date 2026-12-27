# App-build tasks: reasoning effort arms (glm53, 6 apps x 2 runs = 12 per arm, serial)

| arm | pass % | checks % | time s | output tok |
|---|---|---|---|---|
| max (template default) | 91.7 | 99.2 | 766.9 | 11,533 |
| high | 83.3 | 90.8 | 299.4 | 3,983 |
| high + per-round thinking budget 256 | 91.7 | 99.2 | 250.0 | 3,403 |
| high + budget 256 + test nudge | 83.3 | 98.3 | 262.4 | 3,503 |

One run = 8.3 points, so pass-rate differences of one run are noise. Clear result: high-effort arms take about a third
of max's time with checks within noise. high+budget matches max on every metric at 3.1x less time and 100% of runs
tested after their last write. arms.sh = how each arm was set (settings titan_round_thinking_budget, titan_test_nudge).

## Correction after reading every failure (12-26 23:10)
All 5 A1-calc-cli "fails" (max r1, high r2, high-budget r1, nudge r1+r2) were GRADER FALSE POSITIVES: the no_raw_eval
check was a regex for `eval(`, and every one of those calculators only had it in its docstring ("No eval():
hand-written recursive-descent parser"). All their 9 real behaviour checks passed. Fixed: checks.py now parses the
file with ast and looks for a real call to eval/exec (grader-fix.diff; tested on all 8 calculators: all True; controls
`eval(input())` and `builtins.eval(...)` -> False, comment-only -> True).

The only real failure: high A4-todo-cli r2 put a WORKING app in a subfolder (todo/todo.py instead of todo.py in the
workspace) and made one stray empty ws_edit_picture call. The grader looks in the workspace root -> exists false ->
0/1 checks, which is the whole 99.2 -> 90.8 gap.

| arm | pass (corrected) | checks % (corrected) | faster than max (paired runs) | median time vs max |
|---|---|---|---|---|
| max | 12/12 | 100 | - | 1.00 |
| high | 11/12 | 91.7 | 12/12 | 0.35 |
| high + budget 256 | 12/12 | 100 | 12/12 | 0.33 |
| high + budget + nudge | 12/12 | 100 | 12/12 | 0.35 |

Significance: pass rates are NOT distinguishable (12/12 vs 11/12: Fisher exact p = 1.0; spotting a 5-point drop needs
several hundred runs per arm). Time IS: every arm with high beat max on all 12 paired runs (sign test p = 0.0005).

## The high A4 run, checked (12-26 23:20)
Rebuilt its final todo.py from the logged tool calls (write + its own patch) in /tmp/a4/todo and ran the real A4
grader there: exists, lists all three, done marked, persisted file, remove works, no traceback = all true. Its first
version had a real bug (remove printed "Removed" but didn't delete); the model's own test caught it, it patched and
re-tested. So the only defect left is the location: todo/todo.py instead of todo.py in the workspace root.

## The empty ws_edit_picture call (12-26 23:30)
Reconstructed from the run's streamed events: the model thought "Bug found ... I never did del items[n-1] ... Fix it",
wrote "Fixing and re-testing:", then called ws_edit_picture with {} (no arguments). After the tool returned "not available", its next text
was "Wrong tool (I meant a workspace edit, not a picture edit). Applying the fix directly:" and it patched the file
with a python script via ws_run_bash. So it was a tool-name slip (meant ws_edit_file, next to ws_edit_picture in the
tool list), not an attempt at something. Cost: one round, ~17 s. Occurrences of ws_edit_picture across all saved
eval runs: this one only.

## Does it look at its own work? (ws_view_image = it screenshots its app and looks at the picture)
Web converter: 7 of 8 runs looked (max 1/2, high 2/2, high+budget 1/2, nudge 2/2, several looked 2-4 times).
Tk calculator: 1 of 8 (max r1 only); the high arms tested their GUI calculators by scripted button presses only.
The rebuilt apps for trying them yourself: evidence/2026-12-26-appbuild-apps.
