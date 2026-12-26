# Phase 2 decision: the thin loop becomes the default (titan patch 61)

## Confirmatory run (GLM-5.3-Flash, 46 tasks × 2, 2026-12-26 09:42–13:19; `report.md`)
Arms: Odysseus's loop (race, effort max), thin (confirm run, with the output-cap fix), thin (old race run).

| | Odysseus loop | thin (confirm) | thin (race) |
|---|---|---|---|
| success | 88.0% | **100.0%** (92/92) | 93.5% |
| wall time / task | 112.1 s | 118.8 s | 80.0 s |
| prompt tokens | 44.3K | 42.5K | 33.2K |
| generated tokens | 1,570 | 1,767 | 1,152 |

- Paired over tasks, thin (confirm) minus Odysseus: success **+12.0 pp [4.3, 20.7]**.
- With the dev-only owner failures left out of both: **+5.8 pp [1.2, 11.6]**. Both confidence intervals exclude 0.
- Wall time +6.8 s [−16.7, 29.1], not significant.
- Tasks that flipped to thin: R15, T02, T04, T05, W02, W04, X01, X07. None flipped the other way.

Caveats:
- The two arms ran on different days, two days apart. The GPU clocks were checked by report.py.
- Both arms are scored with the current scorer (the Odysseus arm was rescored 12-26).
- The old race thin arm's lower token counts include the 4096 output-cap artifact (fixed before the confirm run).

## Decision
Thin becomes the default loop. Patch 61 adds a new setting key, `titan_agent_loop` (default "thin"). The old
`titan_agent_backend` is ignored: Odysseus saves every default into the settings file, so changing the old key's
default would never reach existing installs. To go back: Settings JSON `"titan_agent_loop": "odysseus"`.

What thin has gained since the race, so it matches what Odysseus's loop gives the model:
- patches 55–57: UI events, the route context, plan mode, the open document, the uploads list;
- 59: an approved action that dispatch rejects ends the turn;
- 62: message stats and the Continue button;
- 63: skills and integrations;
- 64: email context;
- 65: date and time;
- 66: workspace rules and AGENTS.md.

## Verification
- Clean tree with all patches, applied twice: 164 passed (titan tests + upstream ownership tests, including the
  authority test, which now selects "odysseus" explicitly where it needs that loop). See
  `patch61-clean-tree-tests.txt`.
- Not yet live in dev: postqueue.sh applies all staged patches, then runs the thin dev checks.

## Note for eval scripts
After patch 61 is in dev, scripts that want Odysseus's loop must set `titan_agent_loop`. thin_checks.py and
postqueue's app-building step already pick whichever key exists; overnight.sh still uses the old key, which is fine
only until the patches are applied.
