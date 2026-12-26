# The thin loop now uses your skills and API integrations (patch 63, staged)

## Why
Another gap found while preparing the thin loop as the default (BACKLOG 2.7). Inside its own loop
(`src/agent_loop.py` ~14940-15130), Odysseus adds three blocks next to the request, all wrapped as untrusted data:
| block | what | thin before |
|---|---|---|
| **skills** | your saved skills (procedures Odysseus learned or you wrote) that match the request, with steps, pitfalls and checks; the use counter goes up | **missing**: skills, including the ones titan's skill extraction keeps producing, were never used |
| **integrations** | the enabled API integrations (for the `api_call` tool) | missing |
| MCP catalogue | a prose list of the MCP tools | not needed: the tool schemas the thin loop sends already carry it |

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed (`patch63.diff`)
`Turn._add_skills_and_integrations()` (shared by the alternative loops) does what Odysseus's loop does:
- skills: same preferences (Brain > Skills: on/off, auto-approve = published only when off, minimum confidence,
  how many, default 3), same matcher (`SkillsManager.get_relevant_skills`, threshold 0.25), same text, same
  `record_use`; wrapped with `untrusted_context_message("skills", ...)`, never in the system prompt;
- integrations: `get_integrations_prompt()`, wrapped the same way;
- both go just before your latest message; any error just leaves them out.
Not ported: Odysseus's one-line index of all skills (from its base prompt builder) and its per-chat "skills off"
switch on the session object (the Brain-level switch is respected).

## Tests (`tests.txt`, `test_titan_harness_skills.py`)
- 3 new tests (skill goes next to the request as untrusted data and counts a use; preferences; integrations and
  failures): all fail before, pass after. Full patch set on a clean tree: 118 titan + 28 upstream ownership tests.
- 30 upstream test files that mention skills: 910 passed, the same 11 failures with and without patch 63, all
  known (`upstream_skill_tests_failures.txt`: 6 titan by design / documented, 2 environment, 3 need playwright,
  which this sandbox lacks; they fail on clean upstream too).

## Not verified
- No live check yet (the dev instance has no skills; after the queue: add one in Brain > Skills, ask a matching
  question on the thin loop, see it used).
