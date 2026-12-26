# Thin loop: current date and time (titan patch 65)

## Problem
The thin loop's system prompt has only the server's date, with no time and no timezone. Odysseus's loop adds the
current date and time in the user's timezone (the browser's, as recorded by the chat route) as a user-role message
next to the request. That matters for questions like "what time is it", "remind me in 2 hours" or "tomorrow".

## Change
`Turn._add_datetime()` uses Odysseus's own `current_datetime_context_message()` and inserts the message before the
request. The system prompt stays byte-identical from turn to turn, so the prefix cache keeps working.

The patch 57, 63 and 64 tests count context messages, so each now has an autouse fixture that turns the clock
message off. The new test file covers the clock itself.

## Results
- New test: fails on the patch 64 turn.py (1 failed, 1 passed); passes with patch 65.
- Clean tree, patches applied twice: 155 passed, i.e. 127 titan tests plus 28 upstream ownership tests
  (`clean-tree-tests.txt`).
- Not verified live yet: the dev tree is not touched during the overnight eval. A live "what time is it" check is
  planned after the queue.
