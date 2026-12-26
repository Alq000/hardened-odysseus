# Does vLLM honour `thinking_token_budget`? (glm53; qwen4 pending)

**Why it matters:** patch 41 (adaptive thinking) uses only this request field, so the prompt stays the same and the
prefix cache is kept. It's useless if the server ignores the field.

**Test:** `evals/gpu/budget.py`. The same question is sent with no budget and with budgets 0, 128 and 512, at
temperature 0, straight to the eval proxy (glm53 server = the race's server, VLLM_SERVER_DEV_MODE=1, with `--reasoning-config` already set).

## glm53: honoured
- Easy question (`glm53.txt`, train times):
  - reasoning words: none 123, budget 0 → 14, budget 128 → 85, budget 512 → 119 (under the cap);
  - every answer is correct (181 min);
  - time 17.9 s → 10.9 s at budget 0.
- Hard question (`glm53-hard.txt`, integer solutions; answers checked by brute force, 12 solutions exist):

| budget | reasoning words | tokens | time | right | wrong |
|---|---|---|---|---|---|
| none | 1269 | 2733 | 151 s | 12 | 0 |
| 512 | 313 | 1584 | 85 s | 7 | 5 |
| 128 | 81 | 1165 | 62 s | 10 | 2 |
| 0 | 14 | 1076 | 59 s | (answer cut in log) | |

**Conclusion:** the lever works, but it costs real quality on hard reasoning. Adaptive thinking (2.5.1) must route
hard and research tasks to full thinking and cap only easy ones. The A/B on the eval set plus the answer-fit set
decides; it runs after the race.

## qwen4: honoured (same scripts, qwen4 with sleep mode on, otherwise like titan)
- Easy question (`qwen4.txt`): reasoning words none 35, budget 0 → 0, budget 128 → 35, budget 512 → 92. All answers correct.
- Hard question (`qwen4-hard.txt`; the log keeps only the end of each answer, so the "right" counts are lower bounds):
  - none: 597 words, 18.3 s, 12 right, 0 wrong;
  - 512: 269 words, 11.0 s, 0 wrong;
  - 128: 71 words, 8.1 s, 3 wrong;
  - 0: 0 words, 8.7 s, 1 wrong ((23,12) instead of (24,12)).
- qwen4 thinks far less than glm53 to begin with (597 vs 1269 words here, at about 8x the speed).
