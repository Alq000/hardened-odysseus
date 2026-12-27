# Expert-offload variants on glm53 (sandbox server, serial, MAX_NUM_SEQS=1 like titan), 12-26 22:45 - 12-27 04:47

bench.py per variant: decode tok/s (median of 4 prompts, 512 tokens; "code" = the code prompt), TTFT on a 2.3K and
a 7K token prompt, and the cache canary (3 cached vs 3 cache-bypassed replays of a recorded agent request).

| variant | what | chat tok/s | code tok/s | TTFT 2.3K / 7K s |
|---|---|---|---|---|
| base / base2 / base3 / base4 | current profile, at 22:45 / 02:35 / 03:00 / 04:26 | 20.04 / 21.67 / 20.83 / 17.16 | 17.12 / 17.64 / 17.64 / 15.32 | ~7.1-7.9 / ~9.4-10.1 |
| frac0 | all expert misses computed on the CPU | 13.48 | 10.50 | 7.7 / 9.8 |
| frac15 | 15 % of misses to the GPU | 15.34 | 13.83 | 7.7 / 9.9 |
| (base) | 30 % (the build's default) | see base | | |
| frac50 / frac50b | 50 % | 22.72 / 20.52 | 19.46 / 17.12 | 7.8 / 9.9 |
| **frac70 / 70b / 70c** | **70 %** | **23.86 / 23.14 / 21.38** | **19.93 / 19.35 / 17.66** | 7.5-7.9 / 9.7-10.2 |
| frac100 | all misses to the GPU | 22.88 | 18.90 | 7.6 / 9.8 |
| pf2 / pf4 | expert prefetch 2 / 4 | 20.78 / 22.43 | 17.02 / 17.14 | 7.7 / 9.9 |
| frac50pf4 | 50 % + prefetch 4 | 22.06 | 17.40 | 7.6 / 9.8 |
| kvsmall2 | KV 1.25 GiB (88K ctx) + 1.7 GiB more expert cache | 22.34 | 17.30 | 7.2 / 9.4 |
| kvsmall-stock | KV 1.25 GiB (80K ctx), stock expert cache (control for MTP) | 18.14 | 15.88 | 7.7 / 9.9 |
| mtp1c / mtp1d | MTP 1 draft token (80K / 76K ctx, small KV) | 20.42 / 20.31 | 17.90 / 18.64 | 7.7 / 10.0 ; 4.5 / 9.9 |
| mtp2d | MTP 2 draft tokens (72K ctx, small KV) | 19.23 | 19.67 | 4.5 / 10.0 |
| ngram3b | n-gram drafting, 3 tokens | 11.50 | 14.02 | 7.9 / 8.2 |
| kdackptb | KDA prefill checkpoints (240K ctx) | 17.72 | 15.13 | **4.5 / 6.8** |

## Verdict
- **EXL3_HYBRID_GPU_FRAC=0.7: +14 % chat, +12 % code** (3 runs vs 4 baselines; Welch t = 2.3 both). Against the
  baseline closest in time, all 3 pairs win: chat +10 / +11 / +25 %, code +13 / +10 / +15 %. TTFT unchanged.
  Canary: no corruption pattern in any frac run. Quality check (quality.sh: 12 agent tasks x 2, high effort, serial, same server, canary every 5 tasks): success
  87.5 % vs 87.5 % (without the dev-env approval-bug failure 91.7 vs 91.7); one task flipped each way (T02 up,
  W01 down); all 8 canaries 3/3 + 3/3. Wall time per task +4.8 s, CI [-9, +24], driven by one B03 run that took
  11 tool rounds; the per-token speed is what the variant changes (quality-compare.md, quality-runs.txt).
- **Drift:** identical baselines fell from 21.7 to 17.2 over the night (all variants share it). Cause unknown (GPU0
  thermal slowdown is a candidate; desktop use another). That is why every claim above is paired/repeated.
- MTP: +12-24 % over its own small-KV control, but that control is ~10 % below the full-KV baseline, so MTP only
  breaks even with today's setup and costs 3/4 of the context (256K -> ~76K). Not worth it now.
- n-gram drafting: much slower (CPU-side proposer competes with the CPU expert pools). Drop.
- KDA prefill checkpoints: TTFT -40 % / -32 %; agent replay (48 later rounds) sum 192 s vs 237 s base3 (-19 %).
  Decode 17.7 ran in the slow part of the night (base4 17.2 right after) so likely drift, not a cost. Its outputs
  can't be checked by text diff (base vs base already differ in 11-12 of 12 at temperature 0 on this server): it
  needs its own eval-subset quality run before any recommendation. Next candidate.
- Canary note: frac50's first run had 0/3 + 0/3, i.e. even the cache-bypassed answers disagreed (empty text answers);
  the canary counted that as healthy. bench.py now saves the answers and reports such a case as inconclusive.
  frac50b: 3/3 + 3/3 (all update_document tool calls). Occasional single empty answers occur in base too.

## Problems on the way (GPU time lost)
- 4 variants failed at start (KV too small for their max context) and the script waited a 20-min timeout each
  (~80 min idle); then an MTP OOM crashed bench.py and stopped the script. Fixed: fail fast on engine init errors,
  bench failures skip to the next variant, max context taken from vLLM's own estimate, 10-min request cap.
- nvidia-smi dmon did not start in round 3 (devctl error "argv must be a list"), so no per-second GPU util there.

Files: summary.txt (all SUMMARY/replay lines), bench/*.json, variants.sh, bench.py, quality.sh, membw.txt.

## Staged for cc promote
files/glm53: `export EXL3_HYBRID_GPU_FRAC="${EXL3_HYBRID_GPU_FRAC:-0.7}"` before the env passthrough (diff kept locally: the glm53 launcher is not in the public repo); a value you set still wins. Tests: test_glm53_expert_miss_split_default_and_override (default and override reach the container env list) + all launcher tests: tests-launchers.txt (41 passed).
