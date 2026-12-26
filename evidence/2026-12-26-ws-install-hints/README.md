# ws_install: a failed install now says why, so the model stops retrying blindly (ws_mcp.py, staged)

## Why
Found while checking whether the thin loop needs Odysseus's loop-breaker (see "Also checked" below). In the race,
qwen4's thin run of H02 (three logos, no image model) made **7 ws_install calls, 6 of them failed**, and each one
asks the user for approval. In one of them apt really installed `libcairo2`, but the model had chained its Python
check onto the install; the check failed, so the whole step was thrown away and the only feedback was
`[install failed: exit code 1; the environment is unchanged]`.

Across all eval runs (`race_stats.txt`): 27 ws_install calls, 7 failed, all in the two H02 logo runs:
| cause | calls |
|---|---|
| `apt-get install` without `apt-get update` ("Unable to locate package") | 2 |
| install worked, a chained check failed, so everything was discarded | 1 |
| wrote into /work during the install (/work is read-only then): rsvg-convert output, curl font download (glm53) | 3 |
| broken `cp` command | 1 |

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed (`ws_mcp.py.diff`)
- The tool description adds one sentence: put only install steps in ws_install and check the result with
  ws_run_bash afterwards, because if any part fails nothing is kept.
- A failed install now ends with a `[hint: ...]` line (`install_hint()`):
  - always: the whole command is one step, nothing from it was kept (not even the parts that worked), so install
    only and check with ws_run_bash;
  - "Unable to locate package" without `apt-get update` in the command: start with `apt-get update && `;
  - "Read-only file system" / curl "ERROR on write": /work is read-only during ws_install, so install into the
    system and make/download files in /work with ws_run_bash.
- Nothing else changes: same sandbox, same approval, same rollback. `example_output.txt` shows what the model now
  gets back for the race's first failed call.

## Tests (`tests.txt`)
- New `tests/test_ws_install_hint.py` (podman and the approval gate faked): before the change 4 of 5 fail (the one
  that passes checks that a successful install is unchanged); after, 5/5.
- Whole titan-browser suite: 156 passed, 1 skipped.

## Also checked: does the thin loop need Odysseus's loop-breaker? No
Exact repeated tool calls (same tool, same arguments) in the race (`repeats.py`, run from evals/runs on the race folders):
| run | tasks with a repeat | repeated calls | max rounds |
|---|---|---|---|
| thin glm53 | 7/92 | 7 | 8 |
| Odysseus glm53 | 8/92 | 8 | 21 |
| thin qwen4 | 1/92 | 1 | 20 |
| Odysseus qwen4 | 3/92 | 4 | 12 |

Never more than one exact repeat per task on the thin loop. The one thin task that hit the 20-round cap (qwen4 H02.r2)
wasn't stuck: it tried different ways to render SVGs (the failed installs above), fell back to matplotlib and passed
in 131 s (Odysseus's loop: 1619 s on glm53 for the same task). The round cap (20, then one answer without tools)
covers runaway loops; a loop-breaker isn't needed before the thin loop becomes the default.

## Not verified
- ws_mcp.py runs on titan as the user: **not live in dev**; it takes effect after `cc promote`. Whether models
  actually follow the hint is unmeasured: H02 needs a real workspace with network on titan.
- Changing the description changes the ws_* tool schema once (one prefix-cache miss per chat after promote).
