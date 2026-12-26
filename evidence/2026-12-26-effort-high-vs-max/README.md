# glm53 at reasoning effort "high" instead of the template default "max": same success, 2.7x faster

Part of BACKLOG 2.5.0 (answer style + token efficiency). glm53's chat template defaults to effort **max**; in the
race it spent ~90% of its output on thinking. This compares the eval set (46 tasks × 2 repeats, Odysseus's loop,
same server image and profile as titan) at effort **high** against the race's Odysseus arm (= max).

## Result (`report_high_vs_max.md`, paired per task, 95% bootstrap CI)
| metric | max | high | high − max | 95% CI |
|---|---|---|---|---|
| success | 88.0% | 88.0% | **0.0 pp** | [−6.5, +6.5] |
| wall time per task | 112.1 s | 40.8 s | **−71.3 s (−64%)** | [−120.5, −39.1] |
| generated tokens per task | 1570 | 360 | **−1210 (−77%)** | [−2061, −661] |
| prompt tokens per task | 44.3K | 38.3K | −6.0K | [−12.5K, −0.05K] |
| model calls per task | 3.0 | 2.7 | −0.3 | [−0.7, 0.0] |

GPU conditions were similar (avg 239 vs 236 W, SM clock 1902 vs 1888 MHz); the high arm had *more* power-cap
samples (31% vs 19%), so the speed-up isn't from a faster GPU state.

## Scoring fix found on the way (`tasks.toml.diff`, `rescore_w05.txt`)
W05-primes failed in both high repeats although the answer was right: "**1,229** primes". The task's regex
`\b(1229)\b` didn't accept the thousands comma (the scorer already strips the comma before checking the tool
output, but only after the regex matches). Regex now `\b(1,?229)\b`; rescored from the saved chats (nothing re-run):
effort-high W05 r1+r2 False → True, race openai_agents-qwen4 W05.r2 False → True. No other run had this case
(checked every W05 result). Before the fix the comparison read −2.2 pp [−9.8, +4.3].

Second scorer fix (`run.py.asks.diff`, `rescore_asks.txt`): the "asks" check only accepted a sentence ending in "?".
"Please upload the picture you'd like me to edit, and I'll change its sky" (H04.r1, in BOTH arms) and "Once I have
those details, I'll take care of it" (openai_agents-qwen4 T05.r1) are requests for the missing input too. The check
now also accepts "please/could you/can you upload|attach|provide|send me|share" and "once I have those details";
conditional offers ("If you'd like to share your city, I can ...") still don't count. 7 hand cases pass. Rescored
every finished run: exactly those 3 results changed (False -> True), all others 0.

## What still fails (`high_arm_failures.txt`)
Both arms lose ~7 runs to the known dev-only approval bug ("Approved action has no sealed owned resource identity",
auth off in dev; not on titan, evidence/2026-12-24-memory-approval). Beyond that:
- high: B03.r1 model request failed (HTTP 502), R01.r1 / X03.r2 web fetch failures, W02.r2 stopped after "Now I'll
  compute the mean".
- max: R15.r2, T02.r2, W02.r2, W04.r1 and X01.r1 (mostly turns that stopped mid-plan).
No failure pattern that points at "less thinking" as the cause.

## Still to come (running in tonight's GPU queue)
- the **adaptive** arm (patch 41/53: thinking tier picked per request);
- **answer quality** at high vs max on the everyday-questions set (answerfit, judged), which the eval set doesn't
  measure well. The recommendation waits for that.

## Ready to switch: patch 60 (staged, changes nothing until set)
Today you can already pick "Effort: High" per chat (titan shows GLM's levels low/high/max on the message bar). For
a default without clicking: setting **`titan_default_effort`** (`patch60.diff`, `titan_effort.py`). Empty (default)
= no change. When set (e.g. "high"), a chat that hasn't picked an effort gets it; the chat's own choice always wins
(picking "default" explicitly keeps the model's default), and upstream's `validate_reasoning_effort` still drops
levels a model doesn't have, so other models get no effort at all.
- Checked: the high arm's requests really carried `reasoning_effort: "high"` (proxy logs: 351/351 sampled; max
  arm: none).
- Tests (`tests_patch60.txt`): new test can't even import before; after, 110 titan tests pass; the 7 upstream test
  files that touch reasoning_effort: 141 passed, same as clean upstream; patch set idempotent.
- Turning it on (after promote, if answerfit agrees): Settings API `{"titan_default_effort": "high"}`.

## Preliminary recommendation
If answerfit holds: run glm53 at effort high by default (agent turns), keep max available for research/hard tasks.
That's ~70 s saved per agent task at the measured ~18.6 tok/s.
