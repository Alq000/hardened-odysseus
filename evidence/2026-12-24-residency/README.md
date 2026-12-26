# Residency measurements: sleep/wake and start times for glm53 and qwen4 (GPU workbench, GPUs alone)

**Kit:** `measure.py` (cold start, warm start, sleep level 1 and 2 with wake, file re-reads after sleep, restart).
**Server scripts:** `glm53-dev.sh`, `qwen4-dev.sh`. Dev endpoints are on only inside the workbench (VLLM_SERVER_DEV_MODE=1).
Raw numbers: `results-*.jsonl`. Logs: `*-run*.log`.

## Summary

| | glm53 (as titan starts it) | qwen4 + `--enable-sleep-mode` |
|---|---|---|
| cold start (files not in page cache) | 172.7 s (weights 100 s) | 126.3 s (weights 65 s) |
| warm start (files cached) | 162.3 s (weights 93 s) | 70.2 s (weights 15.6 s) |
| VRAM awake (per card) | 21.1 / 21.5 GB | 21.7 / 21.9 GB |
| host RAM of the server | 114 GB (51 GB of experts offloaded to CPU) | 43 GB |
| **sleep level 1** | **does nothing**: answers 200 in 0.01 s, VRAM stays 21.1 / 21.5 GB | **works**: 6.4 s to sleep, VRAM → 0.9 / 1.1 GB, host RAM +38 GB (weights parked in RAM); wake 1.0 s, first answer 0.08 s after |
| sleep level 2 | wake + reload_weights fails ("EXL3 dynamic LRU already initialized"); the server is broken afterwards | sleep frees VRAM, but reload_weights fails ("needs 28.6 GiB free") → **don't use** |
| with `--enable-sleep-mode` | **the server doesn't start**: CUDA out of memory in the cumem allocator (`glm53-sleep-mode-oom.txt`) | starts normally (same VRAM as without) |

## What it means
1. **The image's glm53 startup script never turns vLLM's sleep mode on, and it can't be added without trouble.**
   `glm53-serve` has no way to pass extra options. A copy with `--enable-sleep-mode` added (`glm53-sleep-dev.sh`)
   runs out of GPU memory at startup: sleep mode needs vLLM's cumem allocator, and glm53's profile fills the cards.
   Making it fit would mean less KV cache (= less context).
   → **For glm53, freeing the GPUs = stop/start: about 162 s back with the files cached, about 173 s cold.**
2. **titan's qwen4 launcher also has no `--enable-sleep-mode`.** With it, level 1 is excellent: GPUs free in 6 s,
   back in about 1 s. It needs about 38 GB of free host RAM while asleep.
   → Recommendation: add `--enable-sleep-mode` to the qwen4 launcher and use gate level 1 (`LLM_GATE_LEVEL=1`, the
   default). Never use level 2 on either model. This changes titan's launcher, so it goes via `cc promote`.
   (Not measured here: whether sleep mode changes qwen4's speed. VRAM is the same.)
3. **The gate trusted a sleep that did nothing.** Fixed in `llm_gate.py` (`llm_gate-sleep-check.diff`):
   - it reads GPU memory before and after `/sleep` (nvidia-smi; `LLM_GATE_GPU_MEM_CMD`);
   - if less than 2 GiB is freed, it wakes the server again, reports `sleep_broken` in `/state` and the log, and
     turns auto-sleep off instead of pretending the GPUs are free;
   - if GPU memory can't be read, it logs "not verified" and behaves as before.
   - Tests: 37 gate tests pass (`gate_tests_after.txt`). The new test that uses glm53's measured numbers
     (`test_sleep_that_frees_nothing_is_not_trusted`) fails on the old gate (`gate_tests_before.txt`).

## Not done / caveats
- glm53 run 1's file re-read steps (evict0/20/50) are invalid, because the server was already broken by the
  level 2 test. The final restart step crashed with a KeyError for the same reason.
- The qwen4 numbers come from the workbench (vLLM's qwen4 image, the same flags as titan's `qwen4 serve` plus sleep mode).
  Titan's real numbers need a check after promote.
