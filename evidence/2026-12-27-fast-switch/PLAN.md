# Plan (from the user, 12-27)

Goal: make switching between glm53 and qwen4 as fast as possible. Preprocess whatever can be preprocessed. Unused
weights stay in RAM only as evictable page cache, never locked, so a game can take only the RAM it needs, and later
loads stay as fast as possible. Leave room to add the image and video models later (lower priority for RAM).

1. Profile the startup first: per-phase split for glm53 and qwen4 in seconds, and how each was measured:
   - process start, imports, worker spawn, the link between the two GPUs;
   - reading weights;
   - processing weights (EXL3 convert/repack, CPU expert pools);
   - pinning;
   - upload to the GPUs;
   - engine init and warmup.
2. Preprocessed weight cache:
   - do every conversion once and save it as a cache file, keyed by model, settings and code version, so a stale
     cache is never used;
   - each start loads the cache instead of redoing the work;
   - verify the output equals a normal load (logprobs, short eval subset).
3. Pinning (~23 s today), each change measured on its own:
   - 2 MB huge pages;
   - pinning on several threads;
   - overlapping pinning with the rest of the load;
   - registering the cache file's page-cache pages with CUDA directly (no copy), if this build allows it.
4. Upload to the GPUs in big batches, both cards at once.
5. Fixed costs:
   - trim imports and startup;
   - a persistent compile/kernel cache;
   - a fixed memory layout, to skip profiling;
   - fewer CUDA graphs, only if generation speed doesn't drop;
   - a pre-started standby process per model: measure only (time saved, VRAM/RAM cost); not the default without asking.
6. qwen4: vLLM sleep level 1 only while there is plenty of free RAM. The switcher fully stops qwen4 before RAM gets
   tight; pick the threshold and report it.
7. Rules:
   - sandbox server only; titan launcher/profile/image changes go through cc promote (NEEDS-KING, with numbers);
   - restarts also kill leftover VLLM:: workers;
   - every variant: cold- and warm-cache time to ready (median of at least 3 starts), decode tok/s, time to first
     token, VRAM/RAM before and after; show the spread and say when a difference is within noise;
   - also test a partly evicted cache (e.g. 50% dropped).
8. Evidence here, with a before/after table.
