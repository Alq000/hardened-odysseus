# Local video generation / character replacement: what is the best auditable stack? (survey 2026-12-28)

Sources: arXiv papers + official repos (links at the end). "Fits" = runs on 2x RTX 3090 (24 GB each).
Claims are the authors' own unless marked "third-party".

## In-place character replacement (keeps the original video, swaps one person)
| model | weights / license | fits | evidence | verdict |
|---|---|---|---|---|
| **SCAIL-2** (Wan 2.1 14B, in use) | yes, MIT weights | yes (int8) | own paper beats Wan-Animate + MoCha; third-party ReXMo table: SCAIL-2 > Wan-Animate on PSNR/SSIM/pose (19.89 vs 18.85 dB); third-party PAI-Actor LLM-judge: Wan-Animate > SCAIL-2 on 2 of 3 replacement scores | keep; A/B against Wan-Animate on our clips |
| **Wan2.2-Animate-14B, replace mode** | yes, Apache-2.0, relight LoRA | yes (int8) | PAI-Actor's test favours it; others say SCAIL-2 is more stable at low res and for non-humans/multi-person | **the one real challenger -> A/B** |
| Wan-Animate-2 (Aug 2026) | yes, Apache-2.0 | yes (int8 16.7 GB) | animation only: no masks, does not keep the source background | not usable for replacement |
| PAI-Actor (Sep 2026, Wan2.2-5B) | yes, licence not stated | **no**: 98-136 GB VRAM at 1080p (paper) | best LLM-judge scores in its own paper | parked (memory, licence) |
| ReXMo, MoCha, Vorch-IR | **no weights** | - | ReXMo vs SCAIL-2: +0.02 dB PSNR (noise) | not available |

## Clean plate (remove the original person, incl. shadow / reflection / things they moved)
| model | weights / license | notes |
|---|---|---|
| **H3Remover** (in use, MiniMax H3 LoRA) | yes | its paper leads vs ProPainter/DiffuEraser/MiniMax-Remover/ROSE/EffectErase; does **not** compare with VOID |
| **VOID** (Netflix, CogVideoX-Fun 5B) | yes, Apache-2.0, safetensors | "quadmask": removes the object AND its interaction effects (shadows, reflections, displaced objects) - **A/B candidate** |
| EffectErase (CVPR 2026, Wan2.1-Fun 1.3B LoRA) | yes, but `.ckpt` (pickle -> would need offline conversion like MatAnyone's) | shadows/reflections; smaller |

## Matting (soft edges of the new character)
- **MatAnyone 2** (in use, CVPR 2026) - still the best open video matting model; trained on humans.
- MatAnyone-E (Oct 2026): same quality (MAD within 0.04), 13x less memory at 4K - only matters for >1080p.
- VideoMaMa / VideoMaMa++ (CVPR 2026, Adobe/KAIST, SVD-based): mask -> matte for ANY object class (trained via SA-V) -
  candidate for non-human characters (cats, robots) where a human-trained matter can fail. Non-commercial licences.

## Segmentation / tracking
- **SAM 3.1** (in use, Mar 2026) is still Meta's newest; nothing newer found.

## Text/image-to-video (for completeness)
- MiniMax H3 (in use) tops the benchmarks; LTX-2.5 (22B, audio + 4K, free under $10M revenue), Wan 2.2,
  HunyuanVideo 1.5 are the other open leaders. Wan 2.5+/3.0 have no open weights.

## Frameworks and MCP servers
- ComfyUI itself is fine when run as h3img does (no network, pinned + sha256-verified weights, only reviewed nodes).
  Its plugin ecosystem is not: 2026 saw malicious custom nodes (infostealers), a ComfyUI-Manager remote-install CVE
  used by a 1000-host botnet, and CVEs triggered by crafted workflow files.
- Third-party ComfyUI MCP servers (artokun/comfyui-mcp 38-178 tools via `npx ...@latest`, halbert04, opendaemon,
  localgen-mcp, joenorton, Comfy-Org comfy-mcp): they add model download / node install / arbitrary-workflow powers
  and unpinned updates. **Recommendation: don't adopt.** titan's own path (ws_mcp tool -> h3img job JSON ->
  ComfyUI in a sandbox, fixed graphs in h3vid.py) is smaller and already auditable.

## Conclusion
The models h3img uses are at (or within noise of) the best open, fitting choices. The halos are not a model
problem: they come from the compositing step (see evidence/2026-12-28-video-halo-fix). Worth A/B-testing on real
clips with the GPUs: (1) SCAIL-2 vs Wan-Animate replace, (2) H3Remover vs VOID clean plates,
(3) MatAnyone 2 vs VideoMaMa for a non-human character.

## Sources
- SCAIL-2 https://arxiv.org/abs/2606.10804 - Wan-Animate https://arxiv.org/abs/2509.14055
- Wan-Animate-2 https://arxiv.org/abs/2608.06009 , https://huggingface.co/Wan-AI/Wan2.2-Animate-2-14B
- ReXMo https://arxiv.org/abs/2611.04633 - MoCha https://arxiv.org/abs/2601.08587 - Vorch-IR https://arxiv.org/abs/2608.05648
- PAI-Actor https://arxiv.org/abs/2609.05918 , https://github.com/showlab/PAI-Actor
- H3Remover https://arxiv.org/abs/2611.24633 - VOID https://arxiv.org/abs/2604.02296 , https://huggingface.co/netflix/void-model
- EffectErase https://arxiv.org/abs/2603.19224 , https://github.com/FudanCVL/EffectErase
- MatAnyone 2 https://arxiv.org/abs/2512.11782 - MatAnyone-E https://arxiv.org/abs/2610.35724 - VideoMaMa https://arxiv.org/abs/2601.14255
- SAM 3.1 https://github.com/facebookresearch/sam3
- ComfyUI security: https://labs.cloudsecurityalliance.org/research/csa-research-note-ai-workload-exposure-cryptomining-20260408/
- comparisons: https://www.floyo.ai/blog/wan-animate-vs-wan2-1-scail-2-vs-minimax-h3-motion-transfer ,
  https://docs.dreamerland.ai/video/wan2.2-video/character-animation/wan-animate-vs-scail2
- Blur-Fusion foreground estimation: Forte & Pitie, "Approximate Fast Foreground Colour Estimation", ICIP 2021
