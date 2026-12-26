# Where the ~8.5 s wait before each agent round comes from (offline analysis of the eval proxy logs, no GPU)

## Data
Proxy logs of the GLM-5.3 eval runs: confirm-thin (thin loop) and effort-high/adaptive (Odysseus loop).
- 1,132 agent calls with time to first byte (ttfb) and vLLM's prefix-cache counters.
- 566 consecutive call pairs within a turn.

## Finding 1: in the thin loop the cache does grow; 80 % of what is recomputed is block-granularity waste
- Thin loop, 219 pairs:
  - messages are append-only (3 of 219 pairs changed an earlier message);
  - hits always land on the previous prompt's last 2,176-token block boundary;
  - recomputed per round: median **2,092 tokens**, of which **~1,670 are the previous prompt's tail** past that
    boundary and only ~396 are new (the model's output plus the tool result).
- Odysseus loop: it rewrites an earlier message in 38 % (effort-high) and 66 % (effort-adaptive) of rounds. That
  is the "hits stuck at 8,704" seen before.
- Why 2,176: the hybrid model's recurrent (KDA) state must fit one attention page, so vLLM sets block size =
  state size in attention tokens (vllm/platforms/interface.py:870-935, log "Setting attention block size to 2176
  tokens"). The state is hard-coded float32 (mamba_utils.py:137), so there is no flag to shrink it.

## Finding 2: a prefill costs a fixed ~4 s per step, and `align` mode splits a prefill at every block boundary
- Thin loop, 219 consecutive pairs (`analysis.txt`, `evals/prefill/blocksplit_analysis.py`), by number of prefill
  steps:
  - 1 step: median **4.45 s** (n=119)
  - 2 steps: **8.38 s** (n=88)
  - 3 steps: 9.51 s (n=12)
- The jump sits exactly at the block size: recompute < 2.2K → ~4.5 s; just above → ~8.4 s.
- Fit: ttfb ≈ 3.1 s per step + 0.57 ms per token (median abs residual 0.41 s). A first quick fit on a looser set of
  326 calls gave 3.65 s per step + 0.41 ms per token.
- Mechanism (vllm/v1/core/sched/scheduler.py:385-430, `_mamba_block_aligned_split`): in `align` mode, a prefill
  chunk must end at each block boundary so the recurrent state can be cached there.
  - Each extra step repeats the fixed cost, which is mostly re-streaming the cold experts over PCIe (prefill
    copies every cold expert of a chunk to the GPU; glm53 docs/performance.md).
- The split is skipped when the model supports internal prefill checkpoints
  (`mamba_has_prefill_checkpoint_blocks`, scheduler.py:328-337). Kimi-K3's KDA has them only with the flashkda
  kernel (kimi_k3 kda.py:599), which needs SM 9.x/10.x/12.x (kda.py:176-191). Not available on the RTX 3090
  (SM86), and GLM's KDA (glm5next kda.py) doesn't implement them.
- **Predicted gain without block splits** (the cached state is identical, so the output is unchanged):
  - 46 % of thin rounds need 2+ steps (~8.4 s). They would take one step (~4.5 s), about **−4 s each**.
  - Average over all rounds: **−1.8 s per round, −29 % of total TTFT** (strict 219-pair set). An earlier quick
    fit on a looser set said −40 % / −3.8 s; the strict number is the one to quote.
  - The Odysseus-loop fits are unreliable (negative per-token terms from collinearity) and are not quoted. Its
    step medians show the same pattern: 1 step ~3.8–4.1 s, 2 steps ~8.1–8.5 s.

## Finding 3: MTP and the cache
- vLLM counts `mtp` as Eagle (speculative.py:1803). With Eagle it backs off one block on prefix hits
  (scheduler.py:413-414) and disables internal checkpoints (scheduler.py:331).
- So for agents, MTP adds about one extra prefill step (+3.65 s) per round. It pays off only when a round
  generates enough tokens for faster decode to win that back. The MTP variants must be judged on agent-round time,
  not decode tok/s alone.

## Plan (sandbox server only; reaches titan only through a promoted overlay)
Port internal prefill checkpoints to GLM's Triton KDA path:
1. Set `num_prefill_checkpoint_blocks=1` in GLM's KDA cache spec. The cache manager already reserves the slot
   (kv_cache_interface.py:886, single_type_kv_cache_manager.py:1611).
2. In the GDN metadata, compute the checkpoint offset (the last block boundary inside the step) and its slot
   (block c/B − 1). This mirrors kimi_k3 kda_metadata.py:582-630.
3. In GLM's KDA prefill, run the Triton chunk kernel twice, [0, c) and [c, end): store the first call's final
   recurrent state plus the conv history at c into the checkpoint slot, and continue from it.
   - The MoE layers still run once per step, so the expert streaming is paid once.
- Tests: the cache canary (cached vs bypassed must agree), token-identical outputs at temperature 0 vs `align`
  without checkpoints, then replay of the logged conversations (evals/prefill/replay.py) for TTFT per round.

## Files
`analysis.txt`: the commands and output above.

## Built (2026-12-26): the port, GPU test queued
- `make_overlay.py` (evals/servers/kda_ckpt/) generates overlay copies of the image's glm5next `kda.py` and
  `gdn_attn.py`. It checks each original's SHA-256 and uses anchored edits. Diffs: `kda.overlay.diff` (+83 lines),
  `gdn_attn.overlay.diff`.
  1. `Glm5NextLinearAttention.get_kv_cache_spec` sets `num_prefill_checkpoint_blocks=1`, only with
     TITAN_KDA_PREFILL_CKPT=1, `align` mode, and no speculative decoding.
  2. The GDN metadata builder computes, per request, the last block boundary inside the step and its slot
     (block ⌊seq_len/B⌋ − 1). The conditions mirror the cache manager's `_needs_internal_checkpoint`.
  3. In KDA prefill, the chunk kernel runs on [start, boundary) and [boundary, end). The first pass's final state
     and the 3 conv inputs before the boundary are written to the checkpoint slot. MoE layers run once per step.
- My sandbox server: `KDA_CKPT=1` in servers/glm53-cc.sh loads the overlay through the eval import hook
  (`TITAN_EXTRA_MODULES`; unset = unchanged). Hook test: unset → original module, set → overlay.
- Offline test of the metadata (`test_meta.txt`): 5 cases pass (a step crossing a boundary; a step ending exactly
  on one; a decode row mixed with a prefill row; a step not starting on a boundary; a tiny tail).
- GPU test (queued in evals/offload/variants.sh as `kdackpt`, plus replay on base and base2):
  - the cache canary;
  - greedy outputs on 12 logged later-round agent requests vs the baseline, with base vs base2 as the noise floor;
  - round-by-round replay of 4 multi-round thin conversations (TTFT, cache hits).
- **Not verified yet:** everything on the GPU. The conv-state orientation is chosen from the shape at runtime;
  the output comparison and the canary will show whether it's right.
