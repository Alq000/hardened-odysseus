# Research gap check (2026-12-26): memory management for hybrid MoE models on a single consumer box running agents

Method: 9 web searches plus one PR page read. These are search-result summaries and abstracts; I did not read the
papers in full. The field moves weekly (several hits are under a month old), so this is a first pass, not a
literature review.

## Already covered (no gap)
- **Hot-expert caching / expert offload:**
  - systems: Mixtral-Offloading, MoE-Infinity, PowerInfer, Diff-MoE, Mira, FineMoE, Ostinato (in llama.cpp),
    FreeToken, MoE-CORE, Ferry, CCAMoE, SGLang Paged Experts (Dec 2026);
  - engine options: llama.cpp `--moe-cache-mib` (merged Oct 2026), vLLM PR #37190 (expert GPU cache), an exllamav3
    fork with a GPU expert cache plus CPU offload.
- **Expert weights vs KV cache in one budget:** WiSP (Nokia, vLLM plug-in, online expert↔KV resizing, 1.07-1.19×
  over the best fixed split; benchmarked on an RTX 3090), VAMP (CUDA VMM page remapping in vLLM), Infmem, Rimuru.
- **Prefix caching for hybrid (recurrent + attention) models, including agent workloads:** HiState (tiered), PrefixChain,
  DASC and "Run Exact, Rest Compressed" (compressed states), HYPIC; vLLM `--enable-mamba-shared-prefix-checkpoint`;
  vLLM PR #66881 `--mamba-frontier-checkpoint` (open, unmerged). Its author's GLM-5.3-Flash numbers: p50 TTFT
  2.29 s → 0.25 s at 48 sessions.
- **Keeping or prefetching the cache across tool calls:** Continuum/CacheTTL, ToolKV (prefetch while the tool runs =
  my warm-up idea), ReCache.
- **Fast model switching:** vLLM sleep mode (wake 0.1-2.6 s), multi-model-vllm-server, PhOSv1 (cost of sleeping
  models), cross-model state handoff for hybrid models (2611.08133).

## Apparent gap (not confirmed)
1. **One memory budget across all three pools:** expert cache, attention KV, and recurrent-state checkpoints, for a
   hybrid MoE model with CPU expert offload.
   - WiSP/VAMP split experts vs KV but ignore recurrent-state checkpoints.
   - HiState/DASC/SGLang unified memory manage KV vs state checkpoints but ignore experts.
   - SGLang's Paged Experts shows the conflict exists: turning the prefix cache on drops resident experts 99 → 85
     on Qwen3-Next. It is an on/off switch, not an optimiser.
   - MoE-CORE lists joint expert/KV optimisation as future work.
   - A hybrid model's checkpoints are large (HiState: 1.6 GB of state vs 1.1 GB of KV for one 32K context), so all
     three pools are the same size class.
2. **Agent-turn-aware scheduling of those pools on one box:**
   - while a tool runs, the GPU is idle and memory can be reshuffled (restore the session's state and KV, prefetch
     the experts the next round will need);
   - between turns, decide which session's state to keep in VRAM, which in RAM, which to drop.
   - ToolKV does this for KV only and assumes server GPUs; nothing found combines it with expert offload on consumer
     hardware.
3. (Weaker) **Big planner + small executor on one box** (GLM plans, Qwen4 executes) with sleep/wake, a saved cache
   in RAM, and cross-model state handoff, measured on real agent tasks. The pieces exist separately; no measured
   end-to-end study found.

## How to confirm before investing time
- Read in full: HiState, WiSP, MoE-CORE, FreeToken, SGLang Paged Experts post, DASC, ToolKV, vLLM PR #66881.
  Check their related-work sections for a three-pool system.
- Search once more with their exact terms (e.g. "state checkpoint" + "expert residency").
- If still open: titan is a fitting testbed. It has GLM-5.3-Flash (hybrid MoE), CPU expert offload, 2×3090,
  192 GB DDR4, a real agent workload, and the eval harness for paired comparisons.

## Practical takeaways for titan now (regardless of the gap)
- The 8.5 s wait = no in-turn state reuse. `--mamba-frontier-checkpoint` targets exactly this, with GLM-5.3-Flash
  numbers. It is unmerged, though, and the titan GLM build is custom (ExLlamaV3): first check what the build
  supports (`--enable-mamba-shared-prefix-checkpoint`, align mode).
- WiSP (vLLM plug-in, tested on a 3090) and the exllamav3 expert-cache fork are candidates for the fast/long-context
  profile idea, to be measured, not adopted blindly.

## Sources
https://arxiv.org/html/2609.13537v1 (VAMP) · https://arxiv.org/abs/2606.21868 + https://github.com/nokia-applied-research/WiSP ·
https://arxiv.org/pdf/2612.32023 (Infmem) · https://arxiv.org/pdf/2610.40305 (Rimuru) · https://arxiv.org/pdf/2610.41508 (HiState) ·
https://arxiv.org/pdf/2608.30386 (DASC) · https://arxiv.org/pdf/2612.07603 · https://arxiv.org/pdf/2607.01299 (HYPIC) ·
https://arxiv.org/pdf/2611.40264 (PrefixChain) · https://github.com/vllm-project/vllm/pull/66881 · https://github.com/vllm-project/vllm/pull/37190 ·
https://www.lmsys.org/blog/2026-12-02-paged-experts · https://arxiv.org/pdf/2610.01950 (MoE-CORE) · https://arxiv.org/pdf/2608.16157 (FreeToken) ·
https://arxiv.org/html/2612.27994 (ToolKV) · https://arxiv.org/html/2511.02230v5 (Continuum) · https://arxiv.org/html/2608.19662 (ReCache) ·
https://vllm.ai/blog/2025-10-26-sleep-mode · https://arxiv.org/pdf/2610.39999 (PhOSv1) · https://arxiv.org/abs/2611.08133v1 ·
https://github.com/pstaniewska/exllamav3max/pull/4 · https://github.com/guoqingbao/xinfer/pull/502 · https://arxiv.org/html/2611.11533 (Ostinato)
