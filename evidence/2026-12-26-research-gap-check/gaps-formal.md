# Memory management for agentic inference of hybrid MoE models on one consumer machine: three candidate gaps

Draft for discussion with a UROP supervisor, 2026-12-26.
Verification status per source is in the table at the end. Claims marked † come from abstracts or search
summaries only. Their full text could not be read from the sandbox because arxiv.org and lmsys.org are outside its
network allow list.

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

**What exists.**
- Expert cache vs KV:
  - WiSP: a single shared VRAM budget, tested on an RTX 3090. The shipped v1 has a static split; the online resizing
    controller is described in the paper only, 1.07–1.19× over the best fixed split. No recurrent state.
  - VAMP† and Infmem† (VMM page remapping between pools). Rimuru†.
- KV vs state checkpoints, no experts:
  - HiState† (tiered), DASC† and "Run Exact, Rest Compressed"† (compressed states), PrefixChain†, HYPIC†.
  - vLLM's `--enable-mamba-shared-prefix-checkpoint`.
  - vLLM PR #66881 `--mamba-frontier-checkpoint` (open, stale): checkpoints the state at each turn's exact end. The
    author's GLM-5.3-Flash results: hit rate 40 → 89 %, TTFT p90 17.9 → 2.0 s at 48 sessions on 2× B200.
    Checkpoint memory cost is not quantified, and expert offload is not considered.
- Expert offload, no checkpoint interaction: vLLM PR #37190 (GPU expert cache, tested on a hybrid model; does not
  discuss prefix caching), MoE-CORE† (joint expert/KV listed as future work†), FreeToken†.
- Evidence that the conflict is real: SGLang's Paged Experts post† reports resident experts falling from 99 to 85
  when the prefix cache is on.

**Why it looks open.** No system found decides all three pools together. The interactions are the point:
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
- Retaining or prefetching KV across tool calls: Continuum† (TTL for KV of paused agent requests) and ToolKV†
  (prefetch while the tool runs, KV only, server GPUs†).
- PR #66881 is motivated by sessions that "wait on tool calls" and lose their context to eviction, but it only
  changes what is cached, not what happens during the gap.

**Why it looks open.** Nothing found combines gap-time work with expert offload and recurrent state on one consumer
box, where the gap is also the only time to move tens of GB between RAM and VRAM without hurting decode. On this
machine the payoff is large and measurable: ~8.5 s TTFT per round, and agent tasks take ~5–15 rounds.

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
1. Is Gap 1 a research contribution (cost model + controller + evaluation), or "WiSP + PR #66881 glued together"?
   What would make it publishable rather than an engineering note?
2. Single-user, single-box serving is a niche next to datacentre batching. Does local agentic inference make it
   interesting enough, or should the evaluation also include small-batch multi-session?
3. Scope for a UROP: Gap 2 alone (clear hypothesis, fast to measure) may be the right size. Gap 1 could be the
   follow-up.

## Source verification status
| Source | Read in full? | Used for |
|---|---|---|
| vLLM PR #66881 (frontier checkpoints) | yes (GitHub) | Gap 1/2: what exists, numbers, no expert interaction |
| WiSP repo (nokia-applied-research/WiSP) | yes (GitHub README) | Gap 1: static split shipped, controller paper-only, no recurrent state |
| vLLM PR #37190 (expert CPU offload + GPU cache) | yes (GitHub) | Gap 1: expert offload without checkpoint interaction |
| WiSP paper, HiState, MoE-CORE, FreeToken, DASC, ToolKV, Continuum, VAMP, Infmem, Rimuru, PrefixChain, HYPIC (arxiv) | no: arxiv.org outside the allow list | † claims |
| SGLang Paged Experts post (lmsys.org) | no: outside the allow list | † 99 → 85 experts |
| vLLM sleep-mode blog | earlier session, summary | Gap 3 |
To finish the check: allow arxiv.org and www.lmsys.org (`cc allow arxiv.org`, `cc allow www.lmsys.org`), then read
the † sources in full, especially for "not considered" claims (absence is easy to miss in a summary).
