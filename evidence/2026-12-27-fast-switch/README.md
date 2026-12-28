# glm53 start time: preprocessed weight cache (sandbox GPU workbench, 2026-12-27)

What "ready" means: from starting the server process until /v1/models answers, measured with the same
settings as titan's glm53 profile (frac 0.7, KDA_CKPT=2). 3 starts per cell, interleaved (every cell once, then
again). Values are medians, with min-max in brackets.

| variant | file cache state | ready s | weights phase s | decode tok/s | TTFT 7K s |
|---|---|---|---|---|---|
| N = normal load (today) | cold | 156.6 (156.6-156.7) | 90.6 | 26.0 (25.4-26.6) | 10.05 |
| N | warm (files in page cache) | 161.6 (159.6-161.7) | 88.9 | 25.2 (24.5-26.0) | 10.20 |
| C1 = preprocessed cache, 1 reader | cold | 117.5 (117.5-117.5) | 51.5 | 25.8 (24.1-26.5) | 10.12 |
| C1 | warm | 119.5 (118.6-121.6) | 49.9 | 25.5 (24.1-26.4) | 10.19 |
| C8 = preprocessed cache, 8 readers | cold | **96.5** (96.5-96.5) | 31.8 | 26.2 (25.5-26.7) | 9.96 |
| C8 | warm | 98.5 (98.5-99.5) | 29.1 | 25.1 (24.3-25.4) | 10.25 |
| C8 | half the cache files evicted | 99.5 (98.5-100.5) | 30.6 | 25.2 (24.8-26.7) | 10.21 |

## What it shows
- **The cache with 8 readers is 60 s faster than today: 96.5-99.5 s vs 156.6-161.6 s (-38 %).** The repeats barely
  differ (spread 0-2 s), so this is far outside noise.
- **Speed after start is unchanged.** Decode 25-26 tok/s and TTFT ~10.0-10.25 s in every cell. The differences
  between cells are within the spread of repeats: **not significant**.
- **Outputs are the same:** logprobs normal vs cache load equal the noise between two normal loads (0.105/0.107/0.098
  vs 0.085/0.110/0.099 mean |Δ|), and 0 storages differ (RESULTS-SO-FAR.md).
- **Page cache hardly matters with the cache** (cold 96.5, warm 98.5, half evicted 99.5): reading the 57 GiB per
  worker with 8 readers is not the bottleneck any more. For today's normal load, "warm" is even ~5 s slower than cold
  (159.6-161.7 vs 156.6-156.7, consistent in all repeats). Likely cause: allocating ~102 GB of pinned memory first has
  to evict the page cache that is holding the files. Not proven.
- **Where the remaining ~97 s go (C8):** weights 30 s, engine init ~12.6 s. The rest (~55 s) is process start and
  imports (~28 s in the profile), worker spawn + CUDA + NCCL (~17 s) and model build incl. the pinned allocation.
  That is the next target (plan step 5, fixed costs).
- RAM: after start 135-136 GB used, ~56-57 GB available, same in all cells (the cache doesn't add resident memory
  after loading). The cache needs 2 × 57 GiB of disk (/models-cc/wcache).

## Not done yet
- qwen4: profile and cache (needs the qwen4 image).
- Steps 3c (pin after the fill), 4 (both cards at once) and 5 (fixed costs).
- Promote to titan: the cache hook lives in the eval server's sitecustomize; titan's glm53 launcher (local-only)
  would need it. NEEDS-KING with these numbers.
