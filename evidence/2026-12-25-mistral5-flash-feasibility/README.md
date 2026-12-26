# Mistral 5 Flash (NemoChonk-Flash-422B-A24B-Preview) on titan: feasibility (research only, no weights downloaded)

**Verdict:**
- **Now: NO-GO as a glm53 replacement.**
- **With 512 GB RAM (8 × 64 GB, all 8 channels): GO for a measured trial.**
- **With 256 GB (8 × 32 GB, all 8 channels): a conditional trial** (2-bit, llama.cpp). The speed estimates depend on filling all 8 channels; titan has 3 today.

The only engine that runs it on 3090s today is llama.cpp, a new tool for this setup. On the current RAM, only a
~2-bit quant fits, and that throws away the model's trained 4-bit format.

## Sources
- Official model card, `params.json` and licence (here, fetched from Hugging Face), and the official vLLM fork's README:
  the model card on Hugging Face, `params.json`, `LICENSE.md`, `vllm-fork-README.md`.
- Sizes from the Hugging Face file listings of ggml-org/… and antirez/… GGUF repos.
- Search results (news and quant repos) for the rest. The architecture numbers in `memory_maths.txt` are computed from the official `params.json`.

## The model
| | Mistral 5 Flash Preview | glm53 today (GLM-5.3-Flash, EXL3 3.05 bpw) |
|---|---|---|
| params total / active | 422.1 B / 24.1 B | 320 B / 18 B |
| layers | 92: 40 GDP linear-attention + 12 sparse-MQA attention + 36 MoE (+4) | 45 |
| experts | 512 routed (10 active) + 1 shared; latent MoE (1536 → 7168) | 288 routed (8 active) + 1 shared |
| trained number format | routed experts trained **with MXFP4 fake-quant** (`experts_fake_quant: mxfp4`), so MXFP4 is its native format | BF16 |
| context | 1M | 256K served |
| KV cache | **7.5 KB/token** (only 12 attention layers, 1 KV head, fp8): 256K = 1.9 GiB, 1M = 7.5 GiB; GDP state 25 MiB/seq | |
| reasoning effort | low / high / max (default high) | |
| extras | vision input, 3-token MTP speculative head | |
| status | **Preview** (released 2026-12-17) | |

Quality (Artificial Analysis, from the model card): Intelligence Index 40.4 vs 31.3 for **GLM-5.3, the 744B model**.
Our GLM-5.3-Flash is the smaller sibling, so the gap to what we run is probably larger. Coding Agent Index 43.1 vs 40.1 (GLM-5.3, OpenCode).
These are vendor-reported numbers, at full precision, at max effort.

## Engines on 2x RTX 3090 (Ampere, SM86)
| engine | status | fits titan? |
|---|---|---|
| Mistral's vLLM fork (recommended path) | **Hopper/Blackwell only**: MXFP4 experts on FlashInfer W4A8 (Blackwell) / Humming kernels (Hopper) | **no** |
| upstream vLLM | no NemoChonk model code found upstream | no |
| ExLlamaV3 | v1.7.5 (12-19) supports the architecture; community EXL3 quants 1.75–3.0 bpw (101–155 GiB). ExLlamaV3 runs on GPUs only: no CPU expert offload | **no** (48 GB VRAM). Your glm53 image does CPU offload through vLLM, but vLLM has no NemoChonk model code |
| llama.cpp (mainline) | supported since b13465 (PR #35028, 12-17); MTP (#35052), GDP recurrent rollback (#35206); Ampere + CPU MoE offload | **yes** (new tool; needs a reviewed build, e.g. in a container) |

## Memory maths
- Routed experts: 405.9 B of the 422.1 B (22.0 M each); everything else (trunk, shared, embeddings, vision) is 16.2 B.
- GPUs (2x24 GB): the trunk at 8 bits (~16 GB) + KV + MTP + some experts. The routed experts stay in system RAM.

| quant (GGUF) | file | in RAM after ~30 GB on the GPUs | **192 GB (now: 188 GiB visible)** | **256 GB** | **512 GB** |
|---|---|---|---|---|---|
| antirez Q8_0 trunk + IQ2_XXS/Q2_K experts | 143.6 GB | ~115 GB | fits, **glm53 can't stay loaded** (it uses 114 GB) | fits | fits, glm53 alongside |
| ggml-org Q2_K | 192.1 GB | ~162 GB | no (OS + Odysseus stack ~25 GB) | fits, nothing else | fits |
| ggml-org MXFP4 (native format) | 233.3 GB | ~203 GB | no | **tight**: ~230 of 256 GB with the stack, no second model, no page cache | **fits comfortably** |

## Expected speed vs glm53
These are estimates, not measured.
- **Decode is bound by reading the active experts from RAM:** 7.93 B active routed params per token = 4.21 GB at MXFP4, 2.28 GB at ~2.3 bpw.
  - The EPYC 7443 has 8 DDR4-3200 channels, but titan has **3 × 64 GB sticks, so only 3 channels are populated**:
    76.8 GB/s peak, about 50–60 GB/s in practice. (Corrected 2026-12-26: the first version assumed all 8 channels.)
  - **Today (3 channels):** ceiling ~18 tok/s at MXFP4 and ~34 at 2-bit; with per-layer GPU↔CPU hops, realistic is
    **~4–6 tok/s 2-bit** (MXFP4 doesn't fit in 192 GB anyway). Slower than glm53.
  - **After a RAM upgrade with all 8 channels filled** (e.g. 8 × 32 GB = 256 GB or 8 × 64 GB = 512 GB): 204.8 GB/s peak,
    about 110–140 GB/s in practice; ceiling ~30 tok/s MXFP4 and ~55 2-bit; realistic **~8–14 tok/s MXFP4,
    ~12–20 tok/s 2-bit**, more with the MTP head.
  - glm53 today: **~18.6 tok/s** on titan (the user's measurement; corrected 2026-12-26 from ~10), on the same 3 channels.
    It offloads 51 GB of experts to RAM, so it would speed up with 8 channels too.
  - **So Mistral's decode would be slower than today's glm53:** about 3–4× slower on the current RAM, and still
    somewhat slower or at best similar even after an 8-channel upgrade (which would also speed up glm53).
- **Prefill is the risk.**
  - With experts in RAM, llama.cpp streams them over PCIe for large batches: roughly ~500 tok/s per pass, much slower than GPU-resident prefill.
  - Our agent calls send 13–42 K prompt tokens, and glm53 reuses 70–80% from the prefix cache.
  - Whether llama.cpp's prompt-cache reuse works across the GDP (recurrent) layers decides it. PR #35206 adds recurrent rollback, but it's unverified.
  - Without reuse, each agent call recomputes 13–42 K tokens: **tasks would be 1.5–3x slower than glm53**. With working reuse, they'd be about the same.
- 1M context is cheap in memory (7.5 GiB KV). Prefill time, not memory, would limit long contexts.

## Licence
**Mistral 5 Ecosystem Open-Weight License** (modified MIT, `LICENSE.md`).
- Use, modify and redistribute are free.
- A separate commercial licence is needed only if you run "Model as a Service" for third parties, or if revenue is over US$1B per 12 months.
- Personal/home use on titan: fine. Keep the copyright notice with any copies.

## Recommendation
1. **Now (192 GB, vLLM stack): NO-GO.**
   - No engine in the current stack runs it on Ampere.
   - The native MXFP4 doesn't fit in RAM.
   - The 2-bit route needs llama.cpp (a new tool) and gives up the trained-in MXFP4 format on a preview model.
2. **Optional cheap trial now (needs your OK):**
   - A llama.cpp build in a container (reviewed, pinned).
   - The antirez 143.6 GB mixed-2-bit GGUF, pinned and sha256-checked, into /models-cc.
   - A 1-day time box: the eval set + answer-fit set vs glm53, checking prefix reuse first, since that decides speed.
   - Costs: 144 GB of download and the GPUs for a day.
   - Expect it to be clearly slower than glm53 on today's 3 memory channels (~4–6 vs ~18.6 tok/s), so this trial
     would only answer the quality question. (Added 2026-12-26 after the channel and speed corrections.)
3. **256 GB:** the same trial; MXFP4 is possible but leaves no room for anything else.
4. **512 GB (all 8 channels): GO for the real trial at MXFP4**, the closest to the reference quality, with glm53 kept loaded for A/B.
   It is worth it only if Mistral answers clearly better: its decode would still be at best similar to glm53's.
5. **Watch for:** the vLLM fork gaining Ampere kernels, or vLLM model code that the glm53-style vLLM + EXL3 build could use.
   That would put Mistral 5 Flash into the existing stack with CPU expert offload, at EXL3 ~3 bpw (155 GiB).

## Not verified
Everything here is reading and arithmetic. Nothing was downloaded or run. The speeds are estimates from bandwidth and
need a measurement. Third-party quant quality (2-bit) is unknown on our tasks.

## Links
- Model card / weights: https://huggingface.co/mistralai/NemoChonk-Flash-422B-A24B-Preview
- vLLM fork: https://github.com/mistral/Mistral5-NemoChonk-Preview
- GGUF: https://huggingface.co/ggml-org/NemoChonk-Flash-422B-A24B-Preview-GGUF , https://huggingface.co/antirez/mistral-5-flash-gguf
- llama.cpp support: https://github.com/ggml-org/llama.cpp/pull/35025 (and PRs #35028, #35052, #35206 as cited by search results)
- ExLlamaV3 releases: https://github.com/turboderp-org/exllamav3/releases ; EXL3 quant: https://huggingface.co/Mia-AiLab/NemoChonk-Flash-422B-A24B-Preview-EXL3-3.0bpw
- News: https://www.marktechpost.com/2026/12/18/mistral-5-flash-nano-open-weight-moe/
