# GPU-to-GPU P2P without NVLink: research + titan's current state (2026-12-28)

## What it is
Patched NVIDIA *open* kernel modules that turn on PCIe BAR1 peer-to-peer on GeForce cards, so one GPU writes straight
into the other's VRAM (DMA over PCIe) instead of bouncing through host RAM. Original: tinygrad/open-gpu-kernel-modules
(2024, 4090). Maintained fork with 30/40/50-series support: aikitoria/open-gpu-kernel-modules (branches per driver
version, newest 620.85.02; also 595.71.05-p2p, 610.57.04-p2p-v3). Small patch (kernel module only; userspace stays NVIDIA's).

## titan right now (measured from the GPU workbench, titan-gpu-state.txt)
| check | titan | needed |
|---|---|---|
| kernel module | NVIDIA **Open** 620.73.04 | open modules (OK) |
| PCIe | Gen4 x16 on both cards | fine |
| topology | NODE (different host bridges, same NUMA node) | works; ACS must not force a detour |
| **BAR1 size** | **256 MiB on both** | **32 GB on both (Resizable BAR)** |
| P2P status | GNS (GPU not supported) | OK |
| vBIOS | 94.02.59.00.D6 | must support ReBAR |

**Blocker: Resizable BAR is off (or the vBIOS lacks it).** A report from a 4x3090 owner (tsukasagenesis/rtx3090-p2p-vllm)
shows exactly this state is dangerous: with a 256 MB BAR1 the patched driver fell back to an unsupported path, the GPU
DMA'd into host RAM, kernel list corruption, host reset. So: no patched driver until BAR1 = 32 GB on both cards.

## Expected gain (others' numbers, not measured here)
- 4x3090, vLLM TP4 + MTP: 148 -> 185 tok/s single stream (+25 %); NCCL all-reduce in CUDA graph 20 -> 12 us.
- 2x3090 Qwen3.5-35B-A3B (smcleod.net write-up): +10-30 % throughput.
- For titan, our own qwen4 matrix (pending) measures how much of decode time is all-reduce today, which bounds the gain.

## Costs / risks
- Kernel driver change on titan: a PKGBUILD built from the fork, matching the userspace version exactly; rebuild on
  every nvidia/kernel update. Known: suspend/resume may break; host crash if BAR1 is small (guard script needed).
- Security: P2P lets GPUs DMA into each other; with iommu=pt the IOMMU no longer isolates GPU DMA from host memory
  (needed for speed). Trusted-code-only box, but it is a real loosening.
