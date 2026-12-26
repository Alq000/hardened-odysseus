# Answer quality vs reasoning effort on glm53 (answerfit, overnight queue 12-26)
40 plain chat questions (no tools; short / prose / list / steps), 1 answer each per arm, scored 0-10 by the LLM judge
(answerfit.py judge). Tables: report.md. Run folders: evals/runs/answerfit-20261226-{131936-max,134514-high,140521-adaptive}-glm53.

| effort | think tok | wall s | correct | complete | fit | len_fit |
|---|---|---|---|---|---|---|
| max (current) | 201 | 37.4 | 9.5 | 9.6 | 7.0 | 8.0 |
| high | 12 | 29.1 (-22%) | 9.5 | 9.6 | 6.6 | 7.6 |
| adaptive (patch 41) | 141 | 35.7 (-5%) | 9.4 | 9.8 | 7.1 | 8.0 |

Reading:
- high gives the same correctness and completeness at -22% time (short questions -33%), but its answers are 15%
  longer and fit slightly worse.
- adaptive is about equal to max on plain chat.
- n=40 with 1 repeat: differences of <=0.4 points are within noise.
Speed note: the times are from the eval's GPU setup (~10 tok/s); titan's real setup does ~18.6 tok/s, so absolute
times are lower there, and the relative differences are what counts.

## Why adaptive barely helped (adaptive_tiers.txt: the patch-41 classifier re-run offline on the same 40 prompts)
- tier none (13 q, thinking off): think 154 -> 17 tokens, wall 26.0 -> 19.1 s (-27%, same as high). Works.
- tier short (27 q, budget 512): max thinks only ~224 tokens here, so the 512 cap rarely bites -> 43.7 vs 42.9 s.
- tier full: 0 (no tool/research questions in this set).
- high (≈12 think tokens) scores the same correctness as max, so on everyday questions the thinking itself adds little.
Next: rerun adaptive with TITAN_THINK_BUDGET_SHORT=128 (env, no patch) on the 27 short questions after the chain.
