# Fast model switching: results so far (glm53, sandbox GPU workbench)

Setup for every number below: glm53 exactly as titan starts it, plus frac 0.7 + KDA_CKPT=2 (the config heading for
promote). One start = stop everything (including leftover VLLM:: workers), start, wait for /v1/models (`resid2/start1.sh`).
"cached" = share of glm53's 125 GB of model files in the page cache just before the start (mincore, `fcache.py`).

## 1. Where glm53's start time goes (unprofiled start T0, files 44 % cached, ready in 172 s)
| phase | seconds | source |
|---|---|---|
| process start, API-server imports, config | ~28 | launch -> "non-default args" -> "Initializing a V1 LLM engine" |
| spawn 2 GPU workers, CUDA init, NCCL link | ~17 | -> "world_size=2 rank=1" / pynccl |
| build model, incl. pinned host allocation (51 GB per worker) | 8 (25 when RAM was full) | -> "Total CPU offloaded" |
| **weights: read + split per GPU + copy** | **106** | "Loading weights took" |
| post-processing | 3 | -> "Model loading took" |
| engine init (profile, KV cache, CPU pools, graphs) | 14 | "init engine ... took" |

Inside the 106 s (0.2 s stack sampler in every process, profiled start):
- ~78 s: `exl3.py _narrow_tp` (`tensor.narrow(...).contiguous()`), splitting each expert tensor for the two GPUs from the
  memory-mapped checkpoint;
- ~17 s: copy into the destination buffers;
- ~23 s (model build): pinned allocation.

Reading all 123 GB of files from the page cache takes 9 s (13.5 GB/s, `cat`), so reading is a small part.

## 2. Options that did NOT help (single starts, files ~45 % cached)
| variant | weights | ready |
|---|---|---|
| default | 106 s | 172 s |
| vLLM multithreaded loader, 16 threads | 221 s / 422 s (the two workers) | did not get ready in 4 min |
| `--safetensors-load-strategy eager` | 200 s | 269 s |

## 3. RAM: why "warm" restarts are only ~45 % warm
- glm53 keeps 51 GB of expert weights per worker in pinned host memory (102 GB), plus ~14 GB other.
- With 188 GB of RAM, that leaves ~50–55 GB for page cache, so most of its own files get evicted while it runs.
- Zero-copy idea: pin the page-cache pages of a cache file with `cudaHostRegister`, so the weights sit in RAM once.
  **This build refuses: error 801 (not supported)** for read-only, mapped, shared and private file mappings
  (`hostreg.py`).

## 4. Preprocessed per-worker weight cache (`servers/hook/wcache.py`): IN PROGRESS, NOT CORRECT YET
- Writes each worker's final tensor storages after a normal load (54.5 GiB per worker, 2,055 storages). The key
  covers model files, settings, vLLM version and the source of the EXL3 code and overlaid modules.
- **Cache hit: ready in 118–120 s vs 166–172 s.** Weights take ~48 s, at 1.1 GiB/s per worker from disk (the cache
  files were not in page cache).
- Bugs found and fixed:
  - the embedding table moves to host memory during a normal load, and the cache left it on the GPU (+0.6 GiB, then
    OOM on the first request). Fixed: run the model's own end-of-load steps with no weights, and refuse the cache if
    GPU memory differs from the normal load. The guard was tested: it refused and fell back to a normal load.
- **Fixed: outputs differed** (first version of the cache).
  - The first version's prompt logprobs differed consistently: mean |Δ| 0.41–0.62, against 0.08–0.12 between two
    normal loads or two cache loads; top-1 agreement 94.9 % vs 98.7–99.0 %.
  - Cause, found with checksums of every storage after the full load, normal vs cache: the expert pinning buffers
    (`_exl3_pin_*`) are non-persistent buffers. They are not in `state_dict()`, so the cache never saved them, and the
    dynamic LRU expert cache was filled from wrong data.
  - Fix: the cache also walks `named_buffers()` / `named_parameters()` (key version v4).
  - After the fix, normal load vs cache load: logprob mean |Δ| 0.105 / 0.107 / 0.098 at 98.77 % top-1 agreement,
    the same as two normal loads (0.085 / 0.110 / 0.099), i.e. **within noise**. Post-load storage checksums: 0
    differences apart from scratch buffers. Checksum verify of the filled storages: 0 differ. Decode 25.5–26.6 tok/s,
    TTFT 10.02 s (same as a normal load).
