# Memory management for agentic inference of hybrid MoE models on one consumer machine: three candidate gaps

Draft for discussion with a UROP supervisor, 2026-12-26.
Revision 2 (same day): after reading the sources in full. **The full read changed the picture.** FreeToken already
covers most of the original Gap 1, so Gap 1 is narrowed to a small increment. Gap 2 (using the tool-call idle
time) is now the main proposal. Claims marked † are still from abstracts or summaries only; the table at the end
gives the status per source.

## Setting
A single workstation:
- 2× RTX 3090 (2× 24 GB), 188 GB DRAM, 32-core EPYC.
- It serves a hybrid MoE model, GLM-5.3-Flash: linear-attention/recurrent layers plus attention layers. The weights
  are 117 GB (3.05 bpw EXL3), so most expert weights live in host RAM and are read over PCIe or computed on the CPU.
- One user drives it through an agent: the model calls tools (web search, browser, file and code tools), waits for
  the results, and continues.

Measured on this machine (vLLM, prefix caching on, max-num-seqs 1):
- **Prefix-cache reuse stops at the shared system+tools prefix.** Within one agent turn, every model call hits only
  the first 8,704 tokens; the rest is recomputed. The cause: the hybrid model's recurrent state is checkpointed only
  at block boundaries of earlier prompts, so the growing conversation can't be resumed.
- **Cost:** each call after a tool result recomputes 1.7–2.5K+ tokens at ~300–400 tok/s, which means ~8.5 s before
  the first token, every round.
- **Budget:** the KV cache is a fixed 3.3 GB (256K context). The profile serves one request at a time.

Three resources compete for the same small GPU memory:
1. resident expert weights (decode speed),
2. KV pages (context length, prefix reuse),
3. recurrent-state checkpoints (prefix reuse on hybrid models; reportedly comparable in size to the KV of the same
   context†).

The agent workload adds structure that today's serving systems don't use: long idle gaps during tool execution,
predictable continuation (the next prompt is the previous prompt + tool result), and phases with different needs
(planning vs mechanical tool steps).

## Gap 1: One memory budget across expert cache, KV pages and recurrent-state checkpoints
**Problem.** Given a fixed GPU budget B, choose at run time how many bytes go to (a) the resident expert cache,
(b) KV pages and (c) recurrent-state checkpoints. The goal is to minimise per-turn latency (TTFT + decode time) for
one agent session on a hybrid MoE model with CPU-offloaded experts.

**What exists (read in full unless marked †).**
- **FreeToken (closest; arXiv 2608.16157).**
  - Consumer GPUs (8 GB laptop up to RTX 3090/4090/5090 and RTX PRO 6000), hybrid recurrent MoE models (gated
    DeltaNet, e.g. Qwen3.6-35B-A3B), agentic workloads (OpenCode, Claude Code, OpenClaw).
  - A shared LRU expert cache. A bandwidth-derived split of misses between PCIe fills and CPU execution
    (q⋆ ≈ m·B_P/B_H).
  - Recurrent-state checkpoints at special-token boundaries. A GPU budget split between KV pages and expert slots
    that can be resized at run time.
  - **But** the checkpoint cache is recycled with LRU "independently of the KV pool", and idle time between agent
    turns is not analysed.
- WiSP (arXiv 2606.21868): expert scratch vs KV in one budget on an RTX 3090.
  - MV-WSA allocates by latency gain per byte and resizes only at drained barriers; in the live runs it acted once.
  - Recurrent state: "the CPU-offload path is unsupported for Jamba's recurrent state". Prefix caching is
    deliberately avoided in the evaluation. Tool-call idle gaps are not modelled.
  - Finding relevant to Gap 2: speculative expert prefetch *lowers* single-stream decode throughput by 38–60 %
    ("The binding constraint is PCIe bandwidth, not prediction quality").
- VAMP† and Infmem† (VMM page remapping between pools). Rimuru†.
- KV vs state checkpoints, no experts:
  - HiState (2610.41508): single H100, Qwen3.5-9B, GPU/CPU/SSD tiers, coding-agent traces. Up to 5.73× p99 TTFT
    vs vLLM-Marconi. A 32K context with checkpoints every 1,024 tokens needs ~1.6 GB of FP32 state vs 1.1 GB of
    BF16 KV. **No MoE or experts at all.** It mentions waits for tool results, but only as a reuse pattern.
  - DASC (2608.30386): compressed state checkpoints, 1.32–2.22× compression, −16 to −42 % mean TTFT, 8 Hopper
    GPUs. No experts, no agent workloads.
  - "Run Exact, Rest Compressed"†, PrefixChain†, HYPIC†.
  - vLLM's `--enable-mamba-shared-prefix-checkpoint`.
  - vLLM PR #66881 `--mamba-frontier-checkpoint` (open, stale): checkpoints the state at each turn's exact end. The
    author's GLM-5.3-Flash results: hit rate 40 → 89 %, TTFT p90 17.9 → 2.0 s at 48 sessions on 2× B200.
    Checkpoint memory cost is not quantified, and expert offload is not considered.
- Expert offload, no checkpoint interaction:
  - vLLM PR #37190 (GPU expert cache, tested on a hybrid model; does not discuss prefix caching).
  - MoE-CORE (2610.01950): Ascend NPU, DeepSeek-V4-Flash and GLM-5.2. States: "MoE-CORE does not jointly optimize
    expert-weight offloading and KV-cache management". It is motivated by agent workloads but evaluated on
    GSM8K/HumanEval/LongBench.
- Evidence that the conflict is real, on a hybrid model: SGLang's Paged Experts (lmsys.org, 2026-12-02), on
  Qwen3-Next-80B-A3B with 16 GB: "with the prefix cache on, K drops from 99 to 85". Their recipes therefore disable
  the prefix cache. No joint budget; "SGLang picks K from what is left once the KV cache you asked for is
  allocated".

**Why it is only partly open (revised).** FreeToken already does expert/KV resizing plus hybrid checkpoints on
consumer GPUs for agent workloads. What remains: the **checkpoint pool as a third, jointly budgeted pool** (FreeToken
recycles it independently; Paged Experts simply turns the prefix cache off). That is an increment on FreeToken, not
a new direction. The interactions are still real:
- a checkpoint saves *prefill* recompute (TTFT);
- an expert slot saves *decode* PCIe traffic on every token;
- KV bounds context and reuse.
The best split depends on the phase (prefill vs decode), the expected continuation length and the routing
locality. That is exactly what changes during an agent turn.

**Hypothesis H1.** On one agent session, a controller that moves bytes between expert cache and checkpoints by
phase beats the best fixed split by ≥ 1.2× in end-to-end turn time. Concretely: hold a frontier checkpoint during
tool gaps and before each prefill; hand the bytes back to experts during long decodes.

**Method.**
- Build on vLLM's hybrid allocator, PR #66881 (frontier checkpoints) and PR #37190 / WiSP (expert cache).
- Cost model: prefill-recompute time saved per checkpoint byte vs decode time saved per expert byte. Both are
  measurable on the box: prefill ~300–400 tok/s, decode ~18.6 tok/s; routing traces come from the proxy logs.
- Baselines: best fixed split (grid search), WiSP-style expert/KV only, frontier checkpoints with a fixed expert
  cache.

## Gap 2: Agent-turn-aware scheduling of the idle gap during tool execution
**Problem.** While a tool runs (seconds to minutes), the GPU is idle and the next prompt is almost fully known: the
previous prompt + the model's tool call + the tool result. Use that gap to
(a) keep or restore the session's checkpoint and KV,
(b) pre-fill the known part (warm-up request), and
(c) reorganise memory, e.g. prefetch the experts needed for the next prefill,
so the next call starts immediately.

**What exists.**
- Retaining or prefetching KV across tool calls: Continuum† (TTL for KV of paused agent requests) and ToolKV
  (2612.27994, read in full). ToolKV forecasts tool return times; it keeps, offloads or prefetches KV ("Bulk
  prefetch uses the remaining wait to hide transfers") and is 34–48 % faster than Continuum. Server hardware (H200,
  Qwen3-32B, dense). **No MoE experts, no recurrent state, no co-located models.**
- FreeToken and HiState both use agent traces, but neither schedules work into the tool-execution gap.
- PR #66881 is motivated by sessions that "wait on tool calls" and lose their context to eviction, but it only
  changes what is cached, not what happens during the gap.

**Why it looks open (confirmed by the full read).** Nothing found combines gap-time work with expert offload and
recurrent state on one consumer box, where the gap is also the only time to move tens of GB between RAM and VRAM without hurting decode. On this
machine the payoff is large and measurable: ~8.5 s TTFT per round, and agent tasks take ~5–15 rounds.

Note from WiSP: speculative expert prefetch *during decode* hurts, because PCIe is already saturated. The gap is
different: during a tool call PCIe and the GPU are idle, so prefetch costs nothing there. This sharpens H2.

**Hypothesis H2.**
- Gap-time pre-fill of the known continuation plus checkpoint retention cuts median TTFT after tool results from
  ~8.5 s to < 1.5 s on the box, with unchanged task success.
- Adding expert prefetch for the next prefill shortens prefill further.

**Method.**
- The agent harness signals "tool started / expected continuation" to the server.
- Pre-fill the continuation, either without the generation prompt or through a frontier-checkpoint-aware endpoint.
- Measure on recorded agent traces (the harness logs every call) and on live tasks.
- Ablations: retention only / pre-fill only / both / + expert prefetch.

## Gap 3 (weaker): Planner/executor model pairs sharing one box through sleep/wake and a RAM tier
**Problem.** A large model (planning, hard steps) and a small fast model (mechanical tool steps) on the same two
GPUs. Switching uses vLLM sleep/wake: weights offloaded to or restored from pinned RAM, plus a shared RAM tier for
KV/state. When is switching worth its cost, and how should the 188 GB RAM be split between both models' weights and
KV/state?

**What exists.** vLLM sleep mode (vLLM blog, Oct 2025): fast model switching, single model active. Router or
cascade work picks models per query, but generally assumes both models are resident on separate hardware.

**Why it may be open / why weaker.** Per-step routing inside one agent turn, with switch cost charged and a joint
RAM budget, was not found. But this is closer to engineering than to a research question, and it depends on Gaps
1–2 for the memory side.

**Hypothesis H3.** Routing mechanical steps (file listing, re-reads, simple edits) to the small model cuts turn
time by ≥ 30 % at equal success, if the switch takes < 2 s (to be measured on the box).

## Testbed and metrics (all three)
- **Machine:** the one described above.
- **Instrumentation already in place:**
  - an eval harness (46 agent tasks, graders, repeat runs, paired statistics);
  - a logging proxy recording every model call (prompt, tokens, TTFT, wall time, vLLM cache counters);
  - a replay tool for recorded conversations.
- **Metrics:** per-round TTFT; end-to-end turn time; decode tok/s; prefix-cache hit tokens; recomputed tokens per
  round; task success (must not drop); peak VRAM and RAM.
- **Correctness:** token-identical outputs at temperature 0 vs the unmodified server where the method claims
  exactness. A cache-canary check (cached vs cache-bypassed replay) is already in the harness.

## Questions for the supervisor
0. The full read moved the centre of gravity to Gap 2. Gap 1 now reads as "FreeToken + a jointly budgeted
   checkpoint pool". Does that framing seem right?
1. Is Gap 1 a research contribution (cost model + controller + evaluation), or "WiSP + PR #66881 glued together"?
   What would make it publishable rather than an engineering note?
2. Single-user, single-box serving is a niche next to datacentre batching. Does local agentic inference make it
   interesting enough, or should the evaluation also include small-batch multi-session?
3. Scope for a UROP: Gap 2 alone (clear hypothesis, fast to measure) may be the right size. Gap 1 could be the
   follow-up.

## Source verification status (revision 2)
| Source | Read in full? | Effect on the gaps |
|---|---|---|
| FreeToken (arXiv 2608.16157) | yes | **narrows Gap 1** (expert/KV resize + hybrid checkpoints + agent workloads on consumer GPUs; checkpoints independent of KV; no idle-gap use) |
| WiSP paper (2606.21868) + repo | yes | Gap 1: no recurrent state / prefix caching; Gap 2: decode-time prefetch hurts (PCIe-bound) |
| HiState (2610.41508) | yes | Gap 1/2: KV + checkpoint tiers, agent traces, no MoE |
| MoE-CORE (2610.01950) | yes | Gap 1: explicitly does not optimise experts + KV jointly |
| ToolKV (2612.27994) | yes | Gap 2: KV-only, server GPUs, no experts or recurrent state |
| DASC (2608.30386) | yes (first 100K chars; limitations appendix not reached) | Gap 1: state compression, no experts |
| SGLang Paged Experts (lmsys.org) | yes | Gap 1: 99 → 85 experts with the prefix cache on (hybrid Qwen3-Next) |
| vLLM PR #66881, PR #37190 | yes | Gap 1/2 as above |
| Continuum, VAMP, Infmem, Rimuru, PrefixChain, HYPIC, "Run Exact, Rest Compressed" | no (†) | secondary |
| vLLM sleep-mode blog | earlier, summary | Gap 3 |

Bottom line: **Gap 2 is the strongest and best-scoped candidate.** Gap 1 is an increment over FreeToken. Gap 3 is
engineering.
