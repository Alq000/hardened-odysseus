# Finding: Odysseus's own loop doesn't stream the answer to the user (upstream completion gate)

**What:** `with_completion_gate` (src/agent_runtime/completion.py, upstream, no titan patch) holds every answer delta
and every thinking delta back until the turn ends, so it can rewrite or replace the answer when its completion check
fails. Then it replays them at once. The UI's "streaming" is a replay of a finished answer.

**Measured** (events.jsonl = what the browser receives, qwen4 race runs; `measure.py`, `first_word.py`):
| loop | answers delivered as one burst (<0.2 s) | first answer word (median) | first word at (% of turn) |
|---|---|---|---|
| odysseus | 49/70 (70%) | 3.8 s | 100% |
| thin | 0/89 | 2.4 s | 64% |
| pydantic_ai | 0/88 | 2.5 s | 59% |
| openai_agents | 0/88 | 3.0 s | 67% |

glm53 baseline (Odysseus's loop): 40/64 answers (62%) delivered as a burst; the hidden answer generation is about 10 s
median and 22 s p90 at about 10 tok/s (`glm53_baseline_burst.txt`; corrected 2026-12-26: glm53 decodes at ~18 tok/s, so about 5.5 s median and 12 s p90, see `2026-12-26-glm53-decode-speed`), plus the thinking, which is also held back (glm53
averages about 943 thinking tokens per task in Phase 1, roughly 90 s).

**Why it matters:** perceived latency. On glm53 the user can look at nothing for over a minute and then get the whole
answer at once. The alternative loops (patch 50) stream at model speed, which is one more point for them in the
Phase 2 decision.

**Options (not built; your call, NEEDS-KING):**
(a) switch the default loop (Phase 2 decides);
(b) patch the gate to forward deltas live and send a "replace answer" event in the rare case it rewrites (UI work
in chat.js; needs a count of how often the gate rewrites, measurable from metrics);
(c) ~~forward only thinking deltas live~~: **tried and reverted**. The gate filters reasoning too: reasoning that claims
an unverified success ("All tests passed.") is suppressed, safe reasoning is kept (upstream tests
test_mixed_thinking_delta_cannot_publish_success_before_gate and test_corrected_answer_preserves_safe_reasoning failed
with it, 3 new failures). Forwarding reasoning live would show exactly the unverified claims the gate exists to
hide, so that's not an option.
(d) a content-free live progress signal while the gate holds the turn ("thinking… N tokens"), small server event plus
a UI label. It keeps the gate's guarantee and ends the dead silence.

Side effect fixed already: the stats popup's thinking time read 0.0 s for the same reason (see 2026-12-24-stats-popup).
