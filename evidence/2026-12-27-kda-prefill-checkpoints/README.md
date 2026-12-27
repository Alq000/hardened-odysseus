# KDA prefill checkpoints (KDA_CKPT=1) - quality + latency on the eval subset, 12-27

What it is (make_overlay.py docstring): in vLLM's `align` prefix-cache mode every prefill step must end at each
2,176-token block boundary so the KDA (linear attention) state can be cached there; each extra step re-streams the
cold experts (~4 s per step on titan). The overlay gives GLM's Triton KDA path *internal* prefill checkpoints (the
state at the boundary is written inside one step), which vLLM already supports for other models, so the split goes away.

Run: quality.sh round 2 - 12 agent tasks x 2, high effort, serial, both arms on the same sandbox server script
(glm53-cc.sh, MAX_NUM_SEQS=1, EXL3_HYBRID_GPU_FRAC=0.7, max context 240K), back to back, cache canary every 5 tasks.

| | 0.7 only | 0.7 + KDA checkpoints |
|---|---|---|
| success | 87.5 % | 87.5 % (95.5 vs 95.5 without dev-env failures) |
| cache canaries | 4/4 clean (3/3 + 3/3) | 4/4 clean |
| model calls | 88 | 85 |
| time to first token per call, median | 8.78 s | **5.57 s (-37 %)** |
| prefill speed on uncached prompt tokens, median | 442 tok/s | **713 tok/s (+61 %)** |
| decode tok/s per call, median | 19.1 | 20.2 |
| wall time per task | 35.6 s | 30.9 s (-4.6 s, 95 % CI [-10.5, +1.3]) |

Bench (evidence/2026-12-27-offload-variants): TTFT 2.3K/7K prompts 4.5/6.8 s vs ~7.6/9.8 s; agent replay of 48 later
rounds: 192 s vs 237 s.

Caveats: mean TTFT only -8 % (8.09 vs 8.75 s): the large-prompt tail gains less. One task flipped each way.
Not compatible with MTP/Eagle (vLLM disables internal checkpoints with speculative decoding) - irrelevant, MTP lost.

Deploying it on titan is bigger than an env var: the overlay replaces two vLLM modules (kda.py, gdn_attn.py; SHA-256
pinned, anchors fail loudly) in the glm53 image. Proposed: glm53 build applies make_overlay.py to the image's files at
build time (pinned hashes) and the serve path enables it with TITAN_KDA_PREFILL_CKPT=1 - see NEEDS-KING.
