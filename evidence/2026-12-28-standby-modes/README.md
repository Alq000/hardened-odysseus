# qwen4 standby modes: measured (your plan of 12-27, PLAN.md)

Where: the GPU workbench (your qwen4 image, vLLM 0.1.dev26393+gf247de72b, both 3090s, TP2, FP8 KV, same flags as
`qwen4 serve`). Sleep endpoints need VLLM_SERVER_DEV_MODE=1; that is used **only here in the sandbox**.
Each mode: 3 repetitions, median with min-max. "Logprobs" = per-token logprob difference to the baseline over the
same 9524 tokens (2 fixed texts, ~3K + ~9K tokens); the noise floor is baseline 1 vs baseline 2 of the same server
without any standby in between (0.00124 in run 1, 0.00131 in run 2: mean |Δ|).

## Results

| mode | to standby | VRAM asleep (card 0 / 1) | host RAM while asleep | wake -> answering | logprobs after wake | decode after |
|---|---|---|---|---|---|---|
| running (reference) | - | 22.3 / 22.9 GB | ~41 GiB held by the server (see below) | - | noise 0.00124 / 0.00131 | 111-117 tok/s |
| **L1, vLLM default** (pinned backup) | 1.18 s (1.17-5.86; first one slow) | 0.9 / 1.5 GB | **+38 GiB pinned, and it stays pinned after waking** (MemAvailable 128.8 -> 90.3 GiB, still 90.2 after wake) | **1.06 s** (1.05-1.07) | 0.00101-0.00112: same as noise | unchanged |
| **L2** (drop weights, reload) | 1.3 s | 0.9 / 1.5 GB | +0 | **fails** (CUDA out of memory in the reload, see "L2") | - | - |
| **L1 + file backup** (new, `titan_sleep_file.py`) | 0.34 s (0.34-0.35); the very first sleep 13.2 s (writes the 38 GiB once) | 0.87 / 1.4 GB | **+0 locked**: the 38 GiB backup is ordinary page cache (MemAvailable 128.7 -> 128.7) | from RAM: **3.42 s** (3.13-3.56, n=8); after the kernel took the RAM: **16.7 s** (see "pressure") | 0.00084-0.00142: same as noise | unchanged |
| **stop** (kill, start again) | 3.1 s | 0.0 / 0.6 GB (card 1: not vLLM) | **-41 GiB** (all of it freed: MemAvailable 128.5 -> 169.4) | **74.3 s** (74.32-74.36) | 0.00112-0.00118: same as noise | unchanged |

Decode speed: 111-117 tok/s in every row, in both runs. The 117 -> 111 drop inside run 1 also shows in run 2's
*baseline* (before any standby), so it is the cards' state that evening, not a standby effect: **not significant**.

## What qwen4 holds in host RAM while its process exists (awake or asleep)
~41 GiB, not reclaimable: **32 GiB are qwen4's own PLE n-gram embedding tables, which vLLM keeps in host RAM and
pins** (`weight_device=cpu, pinned=True`, 16 GiB per GPU worker; `qwen4-host-pinned-ple.txt`), plus ~9 GiB of normal
process memory. No sleep level frees that; only stop does. So for qwen4, "asleep" always costs ~41 GiB of RAM.

## L2: why it fails (12-24 and again now) - not the wake order
Reproduced twice (once in the run, once by hand with the log kept: `l2-failure-traceback.txt`). Waking the weights
first and the KV cache last (the order I suspected) does not help. The in-place reload re-creates one tensor of
**9.54 GiB per GPU** (the PLE `ngram_embedding` layer, rebuilt from "meta" during the layerwise reload) while the
woken weights already take 19.9 of the card's 23.6 GiB. vLLM's own room check before a reload is skipped once the KV
cache is released, so it does not warn. A newer vLLM would need a reload that doesn't rebuild that table; I didn't
find one in this build. Instead:

## The fix: L1 with the backup in a file (`titan_sleep_file.py`, 120 lines)
vLLM's sleep asks `CuMemAllocator._create_cpu_backup(nbytes)` for the backup buffer - a documented hook for exactly
this. The module (loaded with vLLM's own `--worker-extension-cls` option) returns a MAP_SHARED slice of one file per
GPU worker on disk instead of pinned anonymous memory. Effects, measured:
- the backup is page cache: counted as available, and the kernel can take it when something else needs RAM;
- written once: later sleeps skip the copy (0.34 s instead of 1.2 s) - only valid because served weights never
  change in place (switchable: TITAN_SLEEP_WRITE_ONCE=0);
- wake from page cache 3.4 s instead of 1.06 s (pageable instead of pinned copies) - still 20x faster than a start.
- disk: 38 GiB (one file per GPU, deleted at start and exit).

### Pressure test: does the kernel really give that RAM away? (pressure.py)
Inside the workbench's memory cgroup (170 GiB limit; the backup pages are charged to it) I allocated and touched
anonymous memory until the backup was gone from RAM (checked with mincore every 4 GiB; safety stop at
MemAvailable < 15 GiB - never reached):
- run 1: 78 GiB allocated -> **backup in RAM 37.96 -> 0.0 GiB** (cgroup mapped file pages 71.2 -> 32.7 = only the
  pinned PLE tables left); freed; wake **16.7 s**; logprobs 0.00107 (noise 0.00131); decode 111.6 tok/s.
- runs 2-3: the same 78 GiB did not reach the cgroup limit any more (run 1 had already pushed the other cache out),
  so nothing was evicted - they are wake-from-RAM samples (3.13 s, 3.13 s), not eviction samples. My mistake in the
  test; fixed by allocating until the backup is actually gone (runs 4-5).
- runs 4-5 (allocate until the backup is gone, safety floor MemAvailable 15 GiB): both stopped at the floor after
  113 GiB, with the backup at **7.9 / 7.83 of 37.96 GiB still in RAM (~30 GiB evicted)**; wake **18.0 s / 18.97 s**;
  logprobs 0.00122 / 0.00097 mean |delta| (noise 0.00124/0.00131 = same output); decode 111.5 tok/s (unchanged).
- so: wake after eviction 16.7-19.0 s (n=3, mean 17.9 s). Run 1 evicted everything yet woke fastest - with n=3 the
  difference between full and ~80% eviction is not measurable; the disk read dominates either way.

An earlier attempt to evict with POSIX_FADV_DONTNEED ("l1e" rows in the run-2 file) did NOT evict anything
(pages mapped by a process can't be dropped that way): those rows are wake-from-RAM samples too.

## Recommendation (thresholds from these numbers) - needs your OK, see NEEDS-KING
- **qwen4 idle: L1 + file backup** (wake 3.4 s, or ~17 s if a game took the RAM; nothing pinned beyond the 41 GiB
  the model holds anyway). Only when MemAvailable after sleeping stays >= 24 GiB; otherwise stop.
- **Demote to stop when MemAvailable < 16 GiB while asleep**: by then the kernel has already taken the 38 GiB
  backup (it goes first, it's cache), so the only thing left to free is the 41 GiB - a stop frees it; the next start
  is 74 s.
- **glm53: stop only.** Retested 2026-12-28: the glm53 build (ExLlamaV3 vLLM fork) with plain `--enable-sleep-mode`
  does not even load - CUDA out of memory at layer ~16 on both GPUs during weight loading
  (`glm53-sleep-mode-oom.txt`); the file-backup extension can't work there either (its allocator lacks the hooks).
  Earlier numbers: (its sleep frees nothing; its ~116 GiB live in host RAM anyway; start ~97 s with the weight
  cache, 157 s without - fast-switch matrix).
- Security (unchanged): VLLM_SERVER_DEV_MODE only behind llm_gate (dev endpoints blocked for Odysseus, the agent and
  cc-llm; only the launcher's control socket can sleep/wake) - the qwen4 launcher change for this is the next step;
  nothing on titan changes before your promote.
- **Gate test done (qwen4 in the workbench, `gate-test-qwen4.txt`):** with llm_gate in front, 8/8 dev-endpoint
  requests on the public socket got 403 (`/sleep`, `/wake_up`, `/is_sleeping`, `/collective_rpc`,
  `/reset_prefix_cache`, `/start_profile`, `/../../sleep`, `/%73leep`) and vLLM stayed awake; the gate's own
  auto-sleep fired after 22 s idle (test timer); a chat request woke it in 3.36 s (3.35-3.37, n=3) with a correct
  answer, the next request took 0.14 s.

## Files
- `run1-pinned-l1-l2-stop.jsonl` - run 1 (vLLM default L1, L2, stop), every snapshot (VRAM, RSS, meminfo)
- `run2-file-backup.jsonl` - run 2 (L1 with file backup, "l1e", pressure runs)
- `measure_standby.py`, `titan_sleep_file.py`, `pressure.py`, `pressure_run.py`, `qwen4-standby*.sh` - the code
- `l2-failure-traceback.txt`, `qwen4-host-pinned-ple.txt`, `glm53-sleep-mode-oom.txt` - log excerpts
- `gate-test-qwen4.txt`, `gate_test.py`, `gate_test.sh` - the security/auto-sleep test
