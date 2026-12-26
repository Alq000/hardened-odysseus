# The thin agent loop now keeps the context Odysseus prepares for a turn (patch 56)

## Why
Second gap found while preparing the thin loop as the default (the first was the UI events,
`2026-12-26-thin-loop-ui-events`). The alternative loops replace Odysseus's system prompt with their own short one
and keep only user/assistant messages from what Odysseus prepares. Checked against a real request of the race's
Odysseus arm and against `src/chat_processor.py`:

| context block Odysseus prepares | sent as | kept by the thin loop before? |
|---|---|---|
| Odysseus's own agent rules (`## Rules`, `## Web rules`, ...) | system, added **inside** Odysseus's loop | never reaches the thin loop (on purpose: replaced by titan's short prompt) |
| the user's **preset prompt** | system (route) | **no: dropped** |
| **pinned standing instructions** (titan patch 13) | system (route) | **no: dropped** |
| **workspace instructions** (AGENTS.md) and client directives | system (route) | **no: dropped** |
| **image-edit hint** ("use edit_image with image_id = the upload") | system (route) | **no: dropped** |
| **deep-research directive** (ask clarifying questions first) | system (route) | **no: dropped** |
| untrusted-content policy | system (route) | no (titan's prompt has a one-line version) |
| keyword-picked standing instructions | user (trusted note) | yes |
| recalled memories, skills list, MCP tool notes | user (untrusted-data wrapper) | yes |

So on the thin loop, a preset, instructions the user pinned in Odysseus's settings ("always answer in German", ...),
a project's AGENTS.md, the image-edit hint and the research directive were silently ignored. The eval set can't see
most of this: its chats start with no preset, memories or instructions.

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed (`titan_harness.diff`)
- `turn.py`: `Turn._route_context()` collects every system message the chat route prepared, in order, and
  `Turn.system_prompt()` = titan's short prompt + today's date + that context. Odysseus's own agent rules are built
  inside its loop (`src/agent_loop.py`), so they are not part of it.
- `thin.py`, `oai_agents.py`, `pyd_ai.py`: all use `turn.system_prompt()` (each built the prompt itself before);
  unused imports removed.
- `tests/test_titan_harness.py`: one assertion encoded the old assumption ("no incoming system text may reach the
  model"); it now checks that titan's prompt comes first, the route context follows, and there is one system message.
- New test file (patch 56): `test_titan_harness_instructions.py`.
- A first version (this morning) carried over only the pinned standing instructions; reading the chat route showed
  the other blocks, so it was widened before promotion.

## Tests (`tests.txt`)
- Before patch 56: 3 of the 4 new tests fail (the 4th checks that `_history` still drops system messages, unchanged).
- After, on a clean upstream tree with the full patch set: new + existing harness tests **28 passed**.
- Patch set applies to a clean tree; a second run changes nothing.

## Status
- The dev instance runs the first, narrower version (pinned standing instructions only) since 06:03; the widened
  version is staged and goes into dev after the overnight GPU queue (applying it now would restart the app mid-run).
  Tonight's confirmatory thin-loop run therefore can't benefit from the image-edit hint (a few image tasks), so if
  anything it underestimates the thin loop.
- Not yet checked end to end in a dev chat (after the queue: pin "answer in German", pick a preset, ask on the thin
  loop; expect both honoured).
