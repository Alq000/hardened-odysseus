# Patches 1-51 live in the dev Odysseus (12-24 ~12:05)

## What
`python3 titan-browser/files/odysseus-patches.py /work/odysseus` on the live dev tree. Afterwards the tree equals a
clean upstream worktree with the same script applied (`diff -rq`, only `.env.example` and runtime folders differ;
one stale string from an older patch-30 edit was synced). The app reloaded by itself and answers 200; the patch-50
setting `titan_agent_backend` is present (default `odysseus`). Not installed in dev: patch 50's two SDK requirements
(needs `devctl rebuild`); without them the alternative backends fall back to Odysseus's loop.

## Why now, and how the paused benchmark stays valid
The glm53 baseline redo (paused for the cache hunt) ran on the old tree. Before applying, the exact old tree was saved
(`/work/snapshots/odysseus-baseline-1224-1205`: tracked diff + untracked files) with `restore.sh`, tested on a scratch
worktree (restored tree identical to the live one, an extra file removed). The redo resumes only after
`bash /work/snapshots/restore.sh`.

## Checks with the patches live
- Browser checks: artifacts sandbox (35), theme backgrounds (31), figures (33), stats popup (40), Files drawer (47) -
  see their evidence folders.
- `dogfood/uicheck.py` on 6 existing chats: all OK - no page errors, console errors, failed requests or raw markup
  (`uicheck_6_chats.md`).
- Found and fixed on the way: bar.js preview polling storm (`2026-12-24-preview-poll-storm`).
