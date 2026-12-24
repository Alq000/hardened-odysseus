# Phase 1 report: DRAFT (glm53 numbers pending the repeat-2 rerun)

## Baselines (46 tasks x 2 repeats, effort Default, dev Odysseus, auth off)
| model | pass | rep1 | rep2 | wall s/task | calls/task | prompt tok/task | gen tok/task | cache hit |
|---|---|---|---|---|---|---|---|---|
| qwen4 (Qwen4-35B-A3B FP8) | 87/92 = 94.6% | 95.7% | 93.5% | 8.6 | 2.6 | 39.8K | 530 | 73.8% |
| glm53 (GLM-5.3-Flash exl3 3.05bpw) | PENDING | 38/46 = 82.6% | PENDING (first try invalid: prefix-cache corruption) | 102 (incl. bad runs) | 2.6 | 37.7K | 1325 | 72.6% |

### Adjusted for environment and harness artifacts
- **X07** (both models): auth-off dev has an empty owner, so `manage_memory` fails with "no sealed owned resource identity". This is a dev-only artifact; titan runs with AUTH on.
- **T04.r1** (glm53): the same owner artifact, through `search_chats` ("no sealed owned resource identity").
- **H02.r1, W06.r1, X06.r1** (glm53): after `ws_view_image`, Odysseus attached the image, and vLLM answered 400 "At most 0 image(s) may be provided" (glm53 runs without vision).
  - On titan, patch 17 strips pixels for the endpoints in TITAN_TEXT_ONLY_ENDPOINTS (launcher default 127.0.0.1:8091).
  - The dev eval endpoint 8092 is not on that list, so this is an eval-environment artifact.
  - It also shows patch 17 is endpoint-keyed, not capability-keyed. Fix idea (backlog 1.11): on that exact 400, retry the round once without image blocks and remember it per endpoint+model.
- glm53 repeat 1 classified (8 failures):
  - 5 environment: H02, W06, X06 = image 400; T04, X07 = owner;
  - 1 harness: W01 false "incomplete" notice (patch 37);
  - 2 real model: X02 answered a different sum than asked; X08 gave up after a web_fetch 403 instead of using br_open as the error said.
  - Adjusted rep1: 38/41 = 92.7%, or 39/41 with patch 37.
- False "task is incomplete" finalizer notices (qwen4 X01.r1; glm53 W/X to check): a harness/Odysseus loss, fixed by staged patch 37. Replay showed 7 → 1 of 12.
- **B03.r2** (qwen4): an empty forced-answer reply led to "Model request failed" (502). Fixed by staged patch 36.
- qwen4 adjusted: 87/92 raw; with X07 x2 removed from the denominator, 87/90 = 96.7%.

## Where time and tokens go (qwen4 profile, 155 agent calls)
1. **Tool schemas are 67% of every prompt**: 10.1K of 15.0K tokens per call, and all 37 tools are offered on every call.
   - Cost: prefill and KV memory on every uncached call.
   - Lever (Phase 2): per-turn tool subsetting / deferred schemas.
   - Measured (`toolusage.txt`, 167 task runs of both baselines): 16 of 37 tools were never called. They are 53% of the schema block (~5.6K tokens per call; `inspect_media` alone is 1.65K, `ws_video_edit` 0.9K). Tools used in at most 5 runs make up 86%.
   - Caveat: the eval set has few video/document tasks. So the lever is loading schemas on demand (a cheap "more tools" entry or category routing), not removing tools. The race measures the cost of the extra round when a hidden tool is needed.
2. **Within-task cache breaks**: 8 of 89 follow-up calls diverge early and recompute 88.6K tokens in total.
   - 6 breaks: the tool list order changed (web_search moved).
   - 2 breaks: a late harness system note was merged into the system prompt. Staged patch 42 fixes these (measured 16% → 86% cache on those calls).
3. **Across tasks**: the shared prefix is about 12.7K tokens. It breaks at the "User local time" line, which already sits in the latest user message (patch 6), so only the tail (~0.7K tokens) is lost. Not worth a patch.
4. **Thinking is glm53's time sink** (`thinkshare.txt`, proxy logs):
   - qwen4: 183 thinking vs 106 answer tokens per task (63%), 8.6 s per task.
   - glm53 repeat 1: **943 vs 102 (90%)**, 103 s per task. Trap tasks: 1,573 thinking tokens for 84 answer tokens; h3img: 3,610.
   - glm53 generates about 10 tok/s, so thinking tokens are wall time.
   - The baseline used effort "Default", which for GLM-5.3 is the template default **max**.
   - Cheapest lever: effort high/low per tier (answer-style steps 1–2), measured on the eval + answer-fit sets.
   - The glm53 server already supports a hard thinking cap: its image serves `--reasoning-config` with a graceful end string ("I have thought about this enough; I will now act on my best plan."), and the vLLM build accepts `thinking_token_budget` per request. So a per-tier cap needs no server change, only Odysseus sending the field.

## Failure labels (harness/classify.py, by signature)
- qwen4: 87/92 = 94.6% raw, 96.7% adjusted; env:owner 2, harness:empty 1, harness:finalizer 1, model 1 (B06.r2 skipped the browser).
- glm53 repeat 1: 38/46 = 82.6% raw, 92.7% adjusted; env:image-400 3, env:owner 2, harness:finalizer 1, model 2.
- glm53 repeat 2: PENDING the rerun.

## Ranked losses: PENDING the glm53 rep2 rerun + profile
