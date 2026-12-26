# GLM-5.3-Flash expert offload: what the glm53 build does (step 1, code reading, no GPU load)

Sources: copied read-only from the running GPU workbench (image localhost/glm53-flash:597920a) to
/work/.gpu-home/glm53src/:
- `glm53-serve`: /usr/local/bin/glm53-serve
- profile: /opt/glm53/configs/2x3090-256k-agent.env
- `glm53_host.py`: /opt/glm53/runtime/glm53_host.py
- `exl3.py`: vllm/model_executor/layers/quantization/exl3.py, 5,756 lines
- `glm5next_model.py`: vllm/models/glm5next/nvidia/model.py
- the capacity plan and hot-expert rankings JSON.

Runtime numbers are from the running server's log (/work/gpu-logs/glm53.log) and nvidia-smi.

## Model
- 45 layers. Layers 0–2 are dense; 3–44 are 42 MoE layers.
- 288 routed experts per layer, 8 per token, plus 1 shared expert.
- Per token: 42 × 8 = 336 routed-expert activations.
- TP=2: each GPU holds its half of every expert, 4.53 MiB per expert per GPU (log: 493.69 MiB / 109 slots).
- **No MTP layer in this checkpoint** (index: 0 tensors for layer 45 / mtp). Speculative decoding with MTP is not
  possible with this download.

## Where the experts are
- **Per GPU, in VRAM: ~13.0 GiB of routed experts**
  - 2,945 expert slots out of 42 × 288 = 12,096, i.e. 24 %.
  - The budget is 13,958,643,712 B per device (plan `devices.0.budget_bytes`).
  - Per-layer capacity is non-uniform, from the plan (`lru-plan-2x3090-13312m-k3.json`): layer 3 has 109,
    layers 18–30 about 50–60. Min 16, max 288. TP rank 1 reuses device 0's plan (`ownership: global`,
    exl3.py:755-757).
  - Of each layer's capacity, **20 % is pinned** (EXL3_PINNED_FRAC=0.2, profile:24; exl3.py:3700-3728): 589
    experts per GPU, chosen by the image's hot-expert ranking (`hot-expert-rankings.json`). Pinned experts have
    no host copy.
  - The other 80 % (2,356 slots per GPU) is a **dynamic LRU**.
- **Per GPU, in host RAM: 50.9 GiB** (log: `uva.py:117 Total CPU offloaded parameters: 50.9`), about 102 GiB for
  both GPUs.
  - Every non-pinned expert has an exact-size pinned host copy, read by the GPU over UVA (profile:15-17,25,
    `CPU_OFFLOAD_GB=64`, `--offload-backend uva --cpu-offload-params experts`).
  - 11,507 host rows per GPU (log, summed over layers).
- **VRAM in use: 23.3 / 24.0 GiB** (GPU0 / GPU1) of 24.6. About 1 GiB free per GPU.
  - Model + experts: 16.3 GiB per GPU (log, "Model loading took").
  - KV cache: 3.1 GiB, fixed (KV_CACHE_MEMORY_BYTES, 264,160 tokens).
  - The rest: CUDA graphs, workspaces, Mamba state.

## Do experts move at runtime? Yes: per-layer LRU, during decode only
- `maybe_init_exl3_dynamic_lru_cache` (exl3.py:3730+): a fixed-address VRAM cache backed by all local experts in
  UVA RAM.
- It updates only on forwards of ≤ 1 token (EXL3_DYNAMIC_LRU_MAX_TOKENS=1, profile:20; log
  `update_tokens<=1`), i.e. decode. Prefill doesn't churn the cache.
- Policy: plain LRU (`policy: "lru"`), no protected segment (EXL3_LRU_SLRU_PROTECTED_PCT=0), age clock in
  `_update_exl3_lru_map_kernel` (exl3.py:4214-4231).
- Hit counters exist (`cache.counters`); they are logged only with EXL3_LRU_LOG_EVERY>0 (exl3.py:4371-4395;
  profile:34 has 0). **No hit rate is visible in the current setup.**

## Which experts run on the CPU (decode)
`_apply_exl3_hybrid_decode` (exl3.py:4234-4352), with EXL3_HYBRID_CPU=1 and EXL3_HYBRID_LAYERS=42
(profile:39-44), for forwards of ≤ 4 tokens (EXL3_HYBRID_MAX_TOKENS, exl3.py:4398):
- **Hits** (in VRAM): computed on the GPU.
- **Misses, 30 %** (EXL3_HYBRID_GPU_FRAC=0.3): admitted to the LRU, copied over PCIe now, computed on the GPU.
  The copy overlaps the GEMV (EXL3_HYBRID_OVERLAP_GATHER=1).
- **Misses, 70 %**: computed by the CPU pool of that GPU, straight from the host copy. They are not admitted to
  the LRU (EXL3_HYBRID_ADMIT_CPU=0; exl3.py:4333-4345).
  - Pools (`glm53_host.py`): one per GPU, 8 threads each on whole physical cores, spread over the L3 domains, SMT
    siblings left idle. On titan: GPU0 → cpus 0,1,6,7,12,13,18,19; GPU1 → 3,4,9,10,15,16,21,22; vLLM gets the
    rest (log `[glm53-host]`).
  - The planner was hand-tuned on a Threadripper PRO 5975WX (4 CCDs × 8 cores; glm53_host.py:15-17). titan's L3
    domains have 6 cores here, so each pool has 8 threads, not the 12 the code defaults to (exl3.py:4166).
- Prefill (> 4 tokens): cold experts are staged to the GPU over PCIe, 8 at a time (EXL3_PREFILL_DMA_STAGE_EXPERTS=8,
  profile:47-50; exl3.py:2081).

## Is anything predicting or prefetching the next layer's experts? Built in, but switched off
- "Pre-gating" (glm5next_model.py:279-297): for ≤ 4-token forwards, the next MoE layer's router is applied to the
  current layer's input, and its top-`pf_k` experts are requested for prefetch (`exl3_request_prefetch`,
  exl3.py:4091-4097).
- The copy runs on a side stream into the next layer's LRU (hybrid path exl3.py:4246-4271; plain LRU path
  exl3.py:4552-4600 with parity staging buffers, exl3.py:4062-4077).
- **Off:** `pf_k = min(EXL3_PREFETCH_K, slots // tokens)`, and the profile has EXL3_PREFETCH_K=0 (profile:35).
  The profile says its values were measured ("see benchmarks/ and docs/performance.md"), but those documents are
  not in the image. Why the author left it off is unknown.

## What this means for the ideas (ranking in step 3)
- The build already has a VRAM expert cache, pinned hot experts, CPU compute for cold experts, and a prefetcher.
  WiSP doesn't fit and is dropped: it covers unquantized fused-MoE on vLLM 0.11.2, and this build already goes
  beyond its v1 (pinning, hybrid CPU, prefetch).
- The exllamav3max fork's expert cache: this image's exllamav3 overlay already carries an expert cache with the
  same purpose. Only worth a look if step 2 shows the cache policy is the bottleneck.
- The capacity plan and pinned rankings come from the author's traces (`seed_counts:
  results/exl3-static-split-agent-hot80.json`, two route traces from 2026-09), not from our traffic.

## Step 3: ideas ranked by expected gain / effort (before measuring; step 2 may reorder them)
Inputs: the code above, plus the full read of MoE-CORE, FreeToken and WiSP (evidence/2026-12-26-research-gap-check).

| # | Idea | Effort | Expected gain | Why |
|---|---|---|---|---|
| 0 | **Measure** (step 2): LRU hit rate (EXL3_LRU_LOG_EVERY), PCIe rx (nvidia-smi dmon), CPU pool core busy % (/proc/stat), GPU util, decode tok/s and TTFT on fixed prompts | env + scripts | — | everything else depends on where the time goes |
| 1 | **Re-tune the miss split for titan**: EXL3_HYBRID_GPU_FRAC (0.3), pool threads | env sweep | small–medium | tuned on a Threadripper 5975WX; FreeToken derives the split from the PCIe/DRAM bandwidth ratio, and titan's EPYC differs (6-core L3 domains, 8 threads per pool) |
| 2 | **More VRAM for experts**: KV 3.1 → ~1.2 GiB (~100K context) frees ~1.9 GiB per GPU ≈ +420 expert slots (+14 %); scale the capacity plan JSON | env + JSON | small–medium | depends on the hit-rate curve. Trade-off: max context 256K → ~100K, fewer prefix-cache tokens, less room for concurrency (conflicts with the concurrency validation's 3 seqs) |
| 3 | **Placement from our own traffic**: pinned set + per-layer capacities from routing counts of our eval runs | needs a routing-count hook (sandbox overlay) | small–medium | the current rankings come from the author's 2026-09 traces; gain only if our routing differs |
| 4 | **Routing-history-aware replacement** instead of plain LRU (MoE-CORE RHAC: −23 % TPOT vs without, on GLM-5.2 / Ascend) | kernel change in the LRU update (sandbox overlay) | medium, uncertain | biggest published effect, but the largest change |
| 5 | **EXL3_PREFETCH_K** (built-in pre-gating prefetch) | env | low | WiSP: decode-time prefetch is −38 to −60 % when PCIe-bound; the author left it off; MoE-CORE: +3.4 pp hit rate at depth 1. One cheap sweep point (K=2,4) |
| — | WiSP | — | dropped | unquantized fused-MoE on vLLM 0.11.2; this build already goes further |
| — | exllamav3max expert cache | — | dropped unless step 2 shows the cache policy is the bottleneck | same mechanism as the overlay already in the image |
| — | MTP speculative decoding | — | dropped | the checkpoint has no MTP layer |

## Plan for the GPU part (after the chain: overnight → postqueue → concurrency validation)
- My sandbox server only; same prompts; serial.
- Bench: 3 fixed decode prompts × 512 generated tokens at temperature 0, plus 2 TTFT prompts (8K and 24K tokens).
  Per variant: decode tok/s, TTFT, VRAM (nvidia-smi), host RAM, hit rate.
- Every variant must pass the cache canary (cached vs bypassed).
- Then a short eval subset (the concurrency-validation subset, serial) for the winner vs the current setup.
- Changes that need titan's profile or image → NEEDS-KING with the numbers.

## Prepared (not run yet): evals/offload/
- `bench.py`: TTFT (8K and 24K uncached prompts), decode tok/s (3 fixed prompts × 512 forced tokens,
  temperature 0), CPU pool busy %, and the cache canary.
- `variants.sh` (resumable), on my sandbox server, serial, MAX_NUM_SEQS=1:
  - base, base-diag (LRU hit-rate log);
  - EXL3_HYBRID_GPU_FRAC 0 / 0.15 / 0.5;
  - EXL3_PREFETCH_K 2 / 4;
  - kvsmall-diag: KV 1.25 GiB, max context 96K, +1,700 MiB expert budget, plan scaled by `scale_plan.py`;
  - base2 as a drift check.

  Afterwards it restores the standard eval server.

## Findings 2026-12-26 (later): memory channels, MTP, upstream docs
- **titan's memory: 3 of 8 channels populated.** Kernel EDAC (mc0) lists dual-rank 32 GB ranks only on channels
  3, 4 and 5, i.e. 3 × 64 GB RDIMM. EPYC 7443 has 8 channels: ~77 GB/s theoretical with 3, ~205 GB/s with 8.
  - The user reports that the board disabled the DIMM in slot D, now removed.
  - The glm53 docs say decode speed is set by CPU memory bandwidth (cold experts are computed on the CPU). The
    author's validation machine (Threadripper PRO, 8-channel DDR4-3200, pools of 2 × 12 cores) decodes agent turns
    at **37.7 tok/s** (docs/agents.md), vs ~18.6 on titan (pools of 2 × 8 cores).
  - To be confirmed: `membw.py` (queued, runs with the server stopped).
- **MTP is possible.** `mtp.safetensors` (2.86 GB, layer 45, 3,508 tensors, 3/5-bit EXL3) is in the model folder.
  It isn't in the index by design (exl3.py:4789-4791).
  - The build supports native GLM-5.3 MTP: method `mtp` → `glm5_next_mtp` (speculative.py:980-984) and the
    sidecar ledger EXL3_MTP_TENSOR_BITS (exl3.py:4794-4810).
  - `make_mtp_view.py` builds /models-cc/glm53-mtp-view: symlinks to the read-only files, an index with the
    sidecar's tensors added, and a ledger built with the trellis-shape rule (checked against the main ledger:
    5-bit ↔ last dimension 80).
  - The upstream model card says "No speculative decoding" without a reason. Expectation: on a bandwidth-bound
    box, verifying 2 tokens reads more distinct experts per step, so the gain may be modest. Measured below.
  - The build also supports a DFlash2 drafter (exl3.py:4866-4877), but there are no drafter weights here.
- **Upstream docs found** in a local copy of the glm53 image's source repo: docs/performance.md, hardware.md, memory.md, agents.md.
  "Freed KV memory is not automatically given to the expert cache; a larger plan needs a new plan file". That is
  what scale_plan.py does.

## Queue additions (variants.sh)
membw (server stopped), mtp1 (+ a smaller-KV fallback if it doesn't fit), mtp2, ngram3 (prompt lookup, no
weights). The bench gains a code re-emit prompt (agent-like, where speculation helps most); prose and code are
reported separately.
