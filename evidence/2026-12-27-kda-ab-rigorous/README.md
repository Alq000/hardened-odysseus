# KDA prefill checkpoints: rigorous A/B, and a fix for the long-prompt slowdown

## Question
GLM-5.3-Flash (hybrid KDA + attention) with vLLM prefix caching in "align" mode. Earlier runs suggested KDA
prefill checkpoints (`KDA_CKPT=1`) speed up agent steps but slow down long prompts. Two questions: is this real
(or GPU temperature), and why would checkpoints make long prompts slower?

## What each number means
- **TTFT** = time from sending a `/v1/chat/completions` request (unique `cache_salt`, so nothing is cached,
  `max_tokens` 1, streaming) until the first token arrives. Median of 3 requests per size.
- **tok/s** = prompt tokens / TTFT. This is *uncached prefill throughput including the fixed per-request cost*,
  not the agent-level number used in older reports.
- **°C** = hottest GPU during the request, from nvidia-smi logged every ~3.4 s.
- All arms: same server (`glm53-cc.sh`), EXL3 hybrid GPU fraction 0.7, `MAX_MODEL_LEN` 245760, `MAX_NUM_SEQS` 1,
  `max_num_batched_tokens` 8192. Server restarted between arms.

Arms, run in this order: F1, K1, F2, K2 (round 1), C1, F3, C2 (round 2).
- **F** = no KDA checkpoints. **K** = checkpoints, vLLM scheduler unchanged (`KDA_CKPT=1`).
- **C** = checkpoints + the scheduler fix below (`KDA_CKPT=2`).

## Why checkpoints slowed long prompts down (cause found)
In align mode every prefill step costs ~3.7 s fixed, mostly from streaming the offloaded experts, whatever the step
length. So the number of steps decides TTFT. In `Scheduler._mamba_block_aligned_split`, with internal checkpoints
on, vLLM stops aligning *middle* chunks to the 2176-token block. A chunk then ends mid-block at 8192 tokens, and the
next chunk has to stop at the next block boundary after only 512 tokens. Steps alternate 8192 / 512, which needs
more steps than aligned 6528-token chunks:

| prompt tokens | steps F | steps K (old) | steps C (fixed) |
|---|---|---|---|
| 1026 | 1 | 1 | 1 |
| 2349 | 2 | 1 | 1 |
| 6969 | 2 | 1 | 1 |
| 13897 | 3 | 3 | 2 |
| 27761 | 5 | 7 | 4 |
| 55478 | 10 | 13 | 9 |

Fix (one line, `scheduler-fix.diff`): keep middle chunks aligned even with checkpoints; only the last chunk is
unaligned, and the checkpoint is used for that one. `make_overlay.py` builds it as a module overlay
(sha-checked against the image's scheduler.py).

## Results: TTFT in seconds (median of 3), cool sweep

| ~tokens | F1 | F2 | F3 | K1 | K2 | **C1** | **C2** |
|---|---|---|---|---|---|---|---|
| 1K | 3.48 | 3.77 | 3.72 | 3.74 | 3.74 | 3.74 | 3.86 |
| 2.3K | 7.06 | 7.54 | 7.54 | 4.38 | 4.39 | **4.38** | **4.51** |
| 7K | 9.38 | 9.83 | 9.78 | 6.72 | 6.73 | **6.72** | **6.90** |
| 14K | 15.78 | 16.45 | 16.38 | 16.51 | 16.56 | **13.44** | **13.87** |
| 28K | 28.52 | 29.65 | 29.57 | 35.95 | 35.94 | **26.80** | **27.61** |
| 55K | 57.08 | 59.20 | 58.98 | 67.92 | 68.00 | **56.30** | **58.15** |

How to read the spread: F repeats differ by up to ~2 s at 55K (57.1–59.2), C repeats by ~1.9 s (56.3–58.2).
- **2.3K–14K:** C is 2.4–3.1 s faster than every F run. That is well outside the noise, and these are the
  sizes of typical agent steps.
- **28K:** C 26.8–27.6 vs F 28.5–29.7, about 1–2 s faster. Small but consistent.
- **55K:** C 56.3–58.2 vs F 57.1–59.2. **Not significant**: the ranges overlap. Expected gain was 1 step (~3.7 s);
  measured ~1 s.
- **Versus old checkpoints (K):** C is never slower, and 10–12 s faster at 55K. The slowdown is gone.
- 1K: all equal (one step).

Linear fits: F ≈ 3.0–3.3 s + tokens/1005–1039 tok/s; K ≈ 0.8 s + tokens/825; C ≈ 1.1 s + tokens/993–1024.

## GPU temperature
Round 1 included a 10-minute heat phase of back-to-back ~56K prefills (78–82 °C, thermal-slowdown flag active in
22–32 % of samples, SM ~1850 MHz).
- F: −6 tok/s per °C (corr −0.37, n=37). Over the 4 °C range seen, that is ~2–3 %.
- K: no clear effect.
- Hot vs cool sweep at 55K: F1 57.1 → 58.5 s.

Temperature has a real but small effect (a few percent). It does not explain the 800 vs 970 tok/s difference.
That difference came from the old metric, which divided by the whole TTFT of agent calls including fixed costs.

## Correctness
- **Prompt logprobs** (`/v1/completions`, `prompt_logprobs`, the same 2.1K/7.1K/16.8K-token texts, uncached):
  - every F/K/C pair differs by mean |Δ| 0.097–0.129;
  - the same-setting repeats (F1-F2, F1-F3, F2-F3, C1-C2) differ by the same amount (0.096–0.125);
  - top-1 agreement is 98.7–98.9 % for all pairs;
  - so the checkpoints and the fix cause no measurable change beyond run-to-run noise.
- **Needle retrieval:** 2 facts × 3 depths × 2 lengths (~24K and ~94K tokens), `reasoning_effort` low,
  `max_tokens` 4000. C1, F3 and C2 each scored 12/12. (The round-1 needle test was broken, because GLM ignores
  `enable_thinking=False`; it was replaced by this one.)

## Not tested / caveats
- One machine, one session. Each size is a median of 3; arms were interleaved (F, K, F, K, C, F, C), not randomized.
- Not yet measured in full agent runs.
- Raising `max_num_batched_tokens` to 16K could save ~4 steps on 55K prompts. Untested (GPU memory risk).

## Files
- `report.md`: the full generated report (all tables, heat phase, logprob pairs).
- `measure.py`, `analyze.py`, `run.sh` (round 1), `run2.sh` (round 2).
- `make_overlay.py`: builds the kda/gdn_attn/scheduler overlay.
- `scheduler-fix.diff`.
- `data/`: raw per-arm JSON and the server flags each arm loaded.
