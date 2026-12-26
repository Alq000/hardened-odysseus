# Thin loop: per-round thinking budget (patch 67) and "test before you finish" nudge (patch 68), plus the app-building eval set

Both options are OFF by default. They exist so the app-building experiment can measure them; neither is turned on
for real use until the numbers say so.

## Why
- On GLM-5.3 a tool round takes a median of 20 s at effort max and 12 s at high. Most of that is thinking, plus a
  ~8.5 s wait before the first token. Today the adaptive tier (patch 41) is decided once per turn, and any task with
  tools gets full thinking on every round. You asked for "adaptive inside the turn".
- The model tends to write a whole program in one go and stop without testing it.

## Changes (src/titan_harness/thin.py, written by patch 50; settings via the new patch 67/68 block)
- **`titan_round_thinking_budget` (int, 0 = off), patch 67.** Round 1, and any round right after a failed tool,
  keeps full thinking. A routine follow-up round (all tools in the previous round worked) sends vLLM's per-request
  `thinking_token_budget`. That is a sampler setting: the prompt is untouched, so the prefix cache holds. Changing
  `reasoning_effort` per round would break the cache, because GLM's template puts the effort in the first prompt
  line. The metrics carry `round_thinking_budgets` per round.
- **`titan_test_nudge` (bool), patch 68.**
  - Trigger: the model is about to finish, it changed files (write_file/edit_file/apply_patch/ws_write_file/
    ws_edit_file) since its last run (ws_run_bash/ws_run_python/bash/python), and rounds are left.
  - Action: thin appends one note ("…you have not run or tested them since the last change. Run a quick test…") and
    continues the loop.
  - At most once per turn, appended after the conversation (cache kept). Metrics: `test_nudged`.
  - UI caveat: the first "done" text has already streamed, so the user sees it followed by the test round and the
    final answer.

## Tests (`test_titan_harness_rounds.py`, 5 tests, fake model server)
1. Off by default: no budget sent, no nudge.
2. Budgets are absent, 256, absent, 256 over the rounds: full, routine, after a failed tool, routine.
3. Nudge after an untested write: the note reaches the model, it tests, it answers.
4. No nudge after a test, and only one nudge per turn.
5. The first message is identical every round and every request extends the previous one (cache-safe).

Results:
- The old thin.py fails 3 of the 5 (`before.txt`). With patches 67/68 all 5 pass.
- Clean tree, patches applied twice: 164 passed, i.e. 136 titan tests plus 28 upstream ownership tests
  (`clean-tree-tests.txt`).

## Not verified yet
That GLM's vLLM build honours `thinking_token_budget` per request. I read it in the code, but no live request has
been checked yet. The app-building run checks it from the proxy logs (thinking length on routine rounds).

## App-building set (`appbuild-harness/`, evals/appbuild)
Six tasks:
- command-line calculator (own parser, no eval);
- tkinter GUI calculator;
- interactive single-file web unit converter;
- to-do app with JSON persistence;
- tic-tac-toe with `winner()` and a playable game;
- a calculator follow-up turn adding `ans` and `history`.

Grading:
- After the model finishes, the harness asks it to run ONE exact grader command. It checks that exact command in
  the tool_start event and grades from the real tool output, never from the model's words.
- The web page is decoded locally and tested with agent-browser: required ids, 1 mi→1.609 km, swap→0.6214, 10 ft→3.048
  m, no page errors. A screenshot is saved.
- Per run it records pass, sub-checks, model time, rounds, test runs, "tested after last write" and output tokens.
- Grader self-test: reference solutions pass every check (CLI, history, to-do, tic-tac-toe, web). Broken solutions
  fail: eval-based calc, wrong `winner()`, missing to-do app, and a page with a JS error and missing ids.
- The Tk grader could not be tried here (no Tk in this sandbox). It runs for the first time in the workspace
  container during the real run.

Planned arms, all on the thin loop, GLM-5.3, 6 tasks × 2 repeats, after the overnight queue:
1. effort max;
2. effort high;
3. high + round budget 256;
4. high + round budget 256 + test nudge.
