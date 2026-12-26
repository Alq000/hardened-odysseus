# Runs lost to the dev instance, not the model: reports now separate them, and what that means for the race (+ patch 59)

## Finding
In the dev instance (no login, auth off) every *approved* owner-bound action (manage_memory, search_chats) fails:
"Approved action has no sealed owned resource identity" (cause: evidence/2026-12-24-memory-approval; titan runs with
a login and isn't affected). Before today only X07 and one T04 run were known. A survey of all runs shows it's
**~6-7 runs per arm** on glm53 (T04, T05, X07 both repeats, sometimes H04) and **25 of the 31 failed "asks" checks**
across all runs. That's 7 pp of every arm's score measuring the dev instance.

## Report change (`report.py.diff`)
`report.py` flags a run whose answer contains that message (`dev_env_fail`) and adds a second success row in the
paired comparison and in race mode: success **without** dev-env failures (per task, each arm's mean over its other
runs; a task is left out if either arm has none). The raw row stays.

## What it changes (`race_glm53.md`, `race_qwen4.md`)
| comparison | success raw | without dev-env failures | runs dropped (A / B) |
|---|---|---|---|
| glm53 thin vs Odysseus loop | +5.4 pp [−3.3, 15.2] | **0.0 pp [−7.0, 7.0]** | 6 / 0 |
| glm53 pydantic_ai vs Odysseus loop | +2.2 | −4.7 [−12.8, 2.3] | 6 / 0 |
| qwen4 thin vs Odysseus loop | +4.3 [−2.2, 10.9] | +1.1 [−3.3, 5.6] | 3 / 0 |
| glm53 effort high vs max | 0.0 | +1.2 [−4.7, 7.0] | 6 / 7 |

**Why the alternative loops lose no runs to it** (`flows.txt`): they hit exactly the same rejection (the gate holds in
both; their later unapproved retries are refused too: "Owned operations require an owner"). But Odysseus's loop
then ENDS the turn with "The approved manage_memory action could not run: ..." (agent_loop.py ~25587, on purpose:
"report the authoritative failure instead of asking the model to improvise"), while the thin loop handed the
failure back to the model, which asked the user - and passed the task.

**So the race's success lead for the thin loop came from this dev bug.** On titan (login on) the two loops are
equal on success. The decision to make the thin loop the default still stands on what is significant: far fewer
prompt tokens (−11K per task on glm53), faster, and streamed answers (2.2.2), not on success.

## Patch 59: the thin loop now behaves like Odysseus's loop here (`patch59.diff`, `test_titan_harness_approved.py`)
Upstream's reason is a security one: the user approved one exact action; if dispatch rejects it (blocked, or it
needs a new approval), the model shouldn't improvise a different action in its place. The alternative loops now
do the same: `Turn.run_approved()` ends the turn with Odysseus's message when the approved action comes back
blocked/approval-required (an action that runs, or fails normally, still goes back to the model), in thin,
openai_agents and pydantic_ai.
- Tests (`tests_patch59.txt`): new test fails before (thin), after 106 titan tests + 28 upstream ownership tests
  pass; the patch set applied over a pre-59 tree upgrades the files (idempotent).
- Effect on evals in dev: the thin loop will now also lose those runs (as Odysseus's loop does): the raw score drops
  ~6 runs, the "without dev-env failures" row is the one to read.

## Not verified
- openai_agents / pydantic_ai variants of the test are skipped (packages not installed in this test env).
- Staged, not applied to dev (GPU queue running). tonight's confirm-thin run still uses the old behaviour; its
  "without dev-env failures" row is unaffected by that difference.
