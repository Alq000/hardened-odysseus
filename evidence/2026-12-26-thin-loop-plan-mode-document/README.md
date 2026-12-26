# The thin agent loop now honours plan mode, an approved plan, the open document and uploaded files (patch 57, staged)

## Why
Third gap found while preparing the thin loop as the default (after the UI events and the route context). Odysseus's
loop receives these as parameters, not as messages, and acts on them itself (`src/agent_loop.py`); the
alternative loops ignored them:

| Odysseus feature | what Odysseus's loop does | thin loop before |
|---|---|---|
| **plan mode** | denies every mutating built-in tool (`plan_mode_disabled_tools()`), drops all MCP tools, and puts `PLAN_MODE_DIRECTIVE` ("propose a plan, do not change anything") first | **ignored: could act in plan mode** |
| **approved plan** | pins `build_active_plan_note(plan)` every turn so the agent works through it and ticks steps | ignored |
| **document open in the editor** | adds an `ACTIVE DOCUMENT` block (full text with line numbers, untrusted-data wrapper) next to the request, so "fix the typo in line 2" works | ignored: the model didn't see the document |
| **uploaded files** | adds a manifest of the files the user attached (id, name, MIME type, size, path; up to 20) next to the request and tells the model to `read_file` them (`_uploaded_files_context_message`) | ignored: the model didn't know what was attached |

Plan mode is the important one: a user in plan mode expects nothing to change.

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed (`turn.py.diff`)
- Plan mode: the turn adds `plan_mode_disabled_tools()` to its denied tools, offers no MCP tools, refuses an MCP or
  denied tool call before anything runs ("Plan mode: only read-only tools are available until the user approves the
  plan."), and puts Odysseus's `PLAN_MODE_DIRECTIVE` first in the system prompt.
- Approved plan: Odysseus's own `build_active_plan_note()` text at the end of the system prompt.
- Open document: the same `ACTIVE DOCUMENT` block for plain documents, wrapped with Odysseus's
  `untrusted_context_message`, inserted just before the user's latest message.
- Uploaded files: Odysseus's own `_uploaded_files_context_message()` manifest, inserted just before the user's
  latest message.
- New test file (patch 57): `test_titan_harness_plan_doc.py`.

## Review fix (later on 12-26)
A call blocked in plan mode sent only a `tool_output` event; it now sends `tool_start` first, so the UI shows a normal
tool card with the plan-mode message as its result. The plan-mode test now checks the event order (fails without the fix,
passes with it); full patch set on a clean tree: 110 titan + 28 upstream ownership tests pass.

## Tests (`tests.txt`)
- Before patch 57: 5 of the 7 new tests fail (the 2 that pass check that normal mode and email drafts are unchanged).
- After, on a clean upstream tree with the full patch set: **all 104 titan tests pass** (`tests/test_titan_*.py`),
  including the plan-mode block with `execute_tool_block` replaced by a function that fails the test if called.
- Patch set applies to a clean tree; a second run changes nothing.

## Not done / not verified
- Not ported: Odysseus's email-draft and PDF-form document modes and the document writing style (those stay with
  Odysseus's loop for now; the thin loop just doesn't add a document block for them).
- Staged, not in the dev instance yet (it would restart the app during tonight's GPU queue). After the queue: a dev
  check of plan mode on the thin loop (ask it to write a file in plan mode, expect a checklist and no file) and of
  "fix line 2" with a document open.
