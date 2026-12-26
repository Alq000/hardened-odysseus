# Per-chat status (patch 32) works with the thin loop: replay of all 184 glm53 race streams

## Why
The thin loop is about to become the default (BACKLOG 2.7). Patch 32's per-chat status (`src/titan_status.py`, read
by the polybar/status export) works out each chat's state from the events in the stream. Its test replays only one
stream from Odysseus's own loop, so it doesn't show whether the thin loop's events give the same states.

## What was run
Every recorded stream of the glm53 race, thin arm and Odysseus arm (92 each), replayed event by event through
`titan_status.observe()` (`replay_status.py`, run from /work/odysseus with `src/titan_status.py` as staged).


## Result (`replay_output.txt`)
| | thin | Odysseus loop |
|---|---|---|
| streams | 92 | 92 |
| showed "thinking" / "writing" | 92 / 88 | 78 / 69 |
| tasks with tool calls that never showed "tool" | **0** | **0** |
| showed "approval" (gate) | 31 | 33 |
| final state | done 82, **waiting 10** | done 92 |

- No stream got stuck in thinking/tool/prep; every task that used tools showed the tool state.
- The 10 "waiting" endings are the turns where the model asked the user a question (H01, H03, H04, T01, T04, T05,
  X07; `asked=True` in all 10). The thin loop sends the question as `final_response` and then the `ask_user`
  event, so the chat ends as "waiting" (= "needs your answer"). Odysseus's loop sends `final_response` last, so the
  same situation ends as "done". For a status bar the thin result is the more useful one; the web UI gets
  `final_response` either way (checked in thin.py: emitted before `ask_user`).
- The slowest single event took 0.8 ms (thin) and 5.9 ms (Odysseus loop, a long event); the existing test's limit
  is 200 µs on average per event, and that still passes.

## Not verified
- Not live in dev: the dev launcher doesn't mount /titan-status (as before). Patch 32 is staged in the patch set.
