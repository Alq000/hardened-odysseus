# glm53 prefix-cache corruption: hunt + mitigation (2026-12-24, in progress)

Symptom (seen twice in the dev eval): requests that reuse the prompt cache return empty or wrong output (immediate
stop, thinking until max_tokens, the wrong tool), while the same request with a random `cache_salt` (cache bypassed)
is right. Only a server restart helped so far. Same image and serving profile as titan's real glm53.

## 1. Proxy-log forensics (`forensics.py` -> `proxy_timeline_glm53_run.txt`, every request the server saw via the eval proxy)
- Episode 1: first bad answer at **02:32:14** (R12.r2; R11.r2 at 02:31 was fine), ~1.6 h / ~1320 requests after start.
- Episode 2: first bad answer between **05:20 and 05:40** (H04.r2 empty answer, X04.r2 thinking-only), ~35-55 min /
  ~350-530 requests after a restart at 04:45.
- In the 30 minutes before each onset there was **no** request that did not come from the eval: no UI chat, no
  untagged/background request, no overlapping request, no aborted request, no HTTP error. Both onsets happened in
  plain one-at-a-time eval traffic. The user's clicking around does not line up with either.
- Side finding: after each run ended, Odysseus's background memory extraction sent "Conversation: ..." requests every
  30 s, each abandoned by Odysseus after 30 s while glm53 kept computing it (`client-gone`, overlapping). Not the trigger
  (both started after the corruption), but wasted GPU time -> BACKLOG 4.2.
- Long prompts (B03, up to 37K tokens) ran 70 and 30 minutes before the onsets, not right before.

## 2. Reproduction (`repro.py`, `restart.sh`, `serve_arm.sh`)
Replays the run's own 380 logged requests at full speed (max_tokens 256) with a cache check every 5 minutes (1 cached
vs 1 bypassed probe; on a mismatch confirmed with 3+3); on a confirmed corruption it also tries
`POST /reset_prefix_cache` and checks again. Arms restart the server fresh with profile overrides.
- **Arm A (eval config + dev mode): REPRODUCED in 34.4 min / 101 requests** (`armA_checks.jsonl`). Checks at 5, 11,
  17 min healthy; at 23.6 min cached 2/3 (first wobble); at 34.4 min cached 0/3 ("It looks like your message came
  through empty", "Hi! I'm ready to help...") vs bypassed 3/3 br_open. So it does not need long decodes,
  concurrency, aborts or foreign requests: plain sequential replay of the eval's own requests at max_tokens 256.
- The reset right after it **was refused by vLLM but still answered HTTP 200**: server log "Failed to reset prefix
  cache because some blocks (12) are not freed yet" (a replay request was still running;
  `armA_server_reset_lines.txt`). Then still corrupted (0/3).
- **Reset while idle fixes it**: corrupted 0/3 -> `POST /reset_prefix_cache` ("Successfully reset prefix cache")
  -> 3/3 (`armA_idle_reset_check.txt`). So the bad data is in cached blocks, not in persistent buffers/weights.
- Consequences: the gate now resets only when no chat request runs and verifies, up to 3 tries before sleep/wake
  (new test `test_reset_refused_with_200_is_retried_before_sleep`, 31 gate tests pass:
  `tests_llm_gate_reset_retry.txt`); repro.py waits for its load to finish before the reset.
- **Arm B (`VLLM_EXTRA_ARGS=--mamba-cache-mode=all`**, recurrent state cached at every block boundary instead of the
  align copy path): **also corrupted, after 30.1 min / 92 requests** (`armB_checks.jsonl`); idle reset -> HEALTHY 3/3.
  So 'all' vs 'align' is not it.
- Both arms replay the same requests in the same order and broke in the same window (A: healthy at #77, bad by
  #101; B: healthy at #66, bad by #92) -> probably a specific request, not time. That window holds the longest
  prompts of the replay (#81 34K chars, #85 44K chars of messages + ~10K tokens of tool schemas).
  `find_trigger.py`: idle reset, then the requests one by one with a cache check after each.
- **Result: no corruption through #60-#101 when the cache is checked after every request**
  (`trigger1_check_after_every_request.txt`, all 42 checks br_open). So no single request breaks it. What the frequent
  check changes: the canary's cached blocks are used every ~20 s and never become eviction candidates; in arms A/B
  15-25 requests ran between checks. New hypothesis: blocks that are **evicted and reused** leave a stale entry, so
  a later hit on the evicted prefix reads someone else's data. Test: checks only every 10 requests.
- **Result: still no corruption, #0-#150 strictly sequential with a check every 10 requests**
  (`trigger3_sequential_check_every_10.txt`, 15/15 healthy), although arms A/B broke by #92-#101. So it is neither
  a request nor plain eviction. What A/B had and the sequential runs don't: **overlap** - repro.py's checks ran while
  its replay client kept sending, so the server often had one request running and one waiting (max_num_seqs=1).
  Test: replay with 2 concurrent clients (always one waiting), checks every 5 min.
- **Result: no corruption in 78 min / 244 requests with 2 concurrent clients** (`armB2conc_checks.jsonl`, 12/12).
- Tally: every run that corrupted **started on a freshly started server** (eval episode 1 after ~1.6 h, episode 2
  ~45 min after a restart, arm A 34 min, arm B 30 min). Every run after an idle `reset_prefix_cache` on the same server
  stayed clean (sequential 42 req, sequential 151 req, concurrent 244 req, ~3 h together). At the earlier rate that
  would be ~2% likely by chance. Test: arm A2 = exact repeat of arm A on a fresh server (running).
- Note: arm A also got a reset right after startup (empty cache) and still corrupted, so the reset doesn't protect
  by itself; what protected was having been corrupted (and reset) once -> looks like a one-time event per server life
  that spoils whatever is cached at that moment. Not a late kernel compile: all lazy JIT compiles (kpool/indexer cache
  kernels, sampler) happen in the first ~6 min in both arms. Other cache in play: the sparse-attention indexer cache
  (block size 64, "committed marker" kernel) next to the 2176-token attention/state blocks.
- **Arm A2 (exact repeat of A on a fresh server): CORRUPTED after 29.9 min / 93 requests** (`armA2_checks.jsonl`;
  healthy at #66), idle reset -> HEALTHY. Fresh-server runs: 5/5 corrupted; A, B, A2 all between #66 and #101.
- Next: fresh server, sequential replay with A2's check points, then a check after every request from #65
  (`find_trigger.py 0 130 --no-reset --check-at 14,28,46 --dense-from 65`).
- **Result: corrupted right after request #71** (healthy after #66-#70; `trigger4_fresh_server_sequential.txt`) - strictly
  sequential, no concurrency, no aborts. It stays corrupted (two more 3+3 checks: cached 0/3 and 1/3, bypassed 3/3;
  `trigger4_still_corrupted.txt`). Full server log + all 112 proxy records of this run kept locally
  (`/work/evals/cachebug/out/trigger4_capture/`, not exported: raw prompts).
- **Shortened: a fresh server with only #60-#71 stays healthy** (`short1_fresh_only_60_71.txt`). So the first 60 requests
  are part of the trigger (cache/pool history), not request #71 alone.
- Desk check (vLLM issues on github.com): closest known bugs are same-step prefix hits on short-conv state
  (vllm#70043, fixed on main by #70473; needs 2+ requests in one step - here max_num_seqs=1, so not this) and stale
  ReplaySSM trackers on recycled Mamba2/GDN pages (vllm#72842, open). This image's vLLM is `0.1.dev20073`, ~7000
  commits behind main, with a custom overlay; no exact match found.

## 6. Decision: stop the hunt here, make it heal itself (12-24 ~13:00)
What would come next is a block-level logging hook inside this custom vLLM build (which request writes into a block
while it is still registered as cached) - hours of work for what is mostly an upstream bug report. The mitigation is
built and its mechanism is verified 4 times on the real server (corrupted -> idle reset -> healthy: arms A, B, A2 and
by hand). So:
- **titan:** llm_gate.py cache watch (section 3): idle check every N minutes, verified idle reset (retried; vLLM answers
  200 even when it refuses), then sleep/wake, then a loud "restart the model" error instead of wrong answers.
  Needs the glm53 server's dev endpoints on (they are, for sleep/wake residency) - the gate keeps them launcher-only.
- **dev evals:** `run.py` canary now self-heals: on a mismatch it resets the cache while idle (3 tries), sets aside the
  tasks since the last healthy check in `_superseded/` and redoes them; stops only if the reset can't fix it.
  Stub test of all paths: `harness_selfheal_stub_test.txt`; diff `run.py.selfheal.diff`.
- **Found while wiring that: the built-in canary had never run.** run.py passed the proxy URL without `/v1`, the canary
  appended `/chat/completions` -> 404, swallowed as "could not run". Fixed, now a WARNING if it can't run; verified
  live against the real server (cached 3/3, bypassed 3/3).

## Summary of the hunt
| run | server | traffic | result |
|---|---|---|---|
| eval episode 1 / 2 | fresh | eval | corrupted after ~1.6 h / ~45 min |
| arm A | fresh | replay, checks every 5 min | corrupted at 34 min / 101 req |
| arm B (`--mamba-cache-mode=all`) | fresh | same | corrupted at 30 min / 92 req |
| trigger1 | after idle reset | #60-#101, check after each | clean (42 req) |
| trigger3 | after idle reset | #0-#150, check every 10 | clean (151 req) |
| B2conc | after idle reset | 2 concurrent clients | clean (78 min / 244 req) |
| arm A2 | fresh | as arm A | corrupted at 29.9 min / 93 req |
| trigger4 | fresh | #0-#130 sequential | corrupted at #71 |
| short1 | fresh | #60-#71 only | clean |
Every repair by an idle `reset_prefix_cache` worked (4/4). Not tested: expert LRU off, CUDA graphs off, V1 runner,
larger KV cache (stopped by the time box).
- Suspects that can't be switched off on 2x3090: CPU offload / hybrid CPU experts. The weights are 117 GB
  (`du -sh` of the exl3 3.05bpw folder) vs 48 GB VRAM, so the experts have to live in system RAM. Testable: the
  expert LRU (EXL3_DYNAMIC_LRU=0), CUDA graphs (CUDA_GRAPH_MODE=NONE), prefix caching off, larger KV cache.

## 2b. Structural lead: GLM-5.3-Flash is a hybrid model (recurrent-state layers + prefix cache)
- `config.json` (text_config): `layer_types` = mostly `linear_attention` (KDA, `linear_attn_config.kda_layers`)
  with `deepseek_sparse_attention` every 4th layer; 45 layers. Linear-attention layers carry a recurrent state, not
  a per-token KV cache.
- vLLM's log at startup: "Mamba cache mode is set to 'align' for Glm5NextForConditionalGeneration by default when
  prefix caching is enabled"; "Setting attention block size to 2176 tokens to ensure that attention page size is >=
  mamba page size". So a prefix-cache hit also restores a saved recurrent state from a 2176-token block boundary.
- The image runs vLLM's **V2 model runner** ("Using V2 Model Runner"), whose align mode uses new fused
  pre-copy/post-process kernels with persistent buffers (`v1/worker/mamba_utils.py`:
  `preprocess_mamba_align_fused_kernel`, `precopy_mamba_align_fused_kernel`). `speculative_config=None`.
- With a 3.3 GB KV budget (~12% used by one 13K-token prompt, so ~50 blocks) blocks are evicted and reused all
  the time, which exercises exactly this restore/copy path.
- Why this fits: wrong output only on cache hits; cache-bypassed requests (fresh state from token 0) are right.
- Extra arms (the shim `shim/vllm` appends `VLLM_EXTRA_ARGS`, since glm53-serve has no pass-through):
  `VLLM_EXTRA_ARGS=--mamba-cache-mode=all` and `VLLM_USE_V2_MODEL_RUNNER=0` (older V1 runner path), if they boot.

## 3. Mitigation for titan (staged, needs promote): cache watch in llm_gate.py
- Every LLM_GATE_CACHE_CHECK_MIN minutes, only after 60 s with no open request and only if there was a chat request
  since the last check, the gate replays the latest chat request's shared prefix (system prompt + tools + first user
  message; kept in memory only) as a 16-token temperature-0 probe, cached vs cache-bypassed. On a confirmed mismatch:
  `/reset_prefix_cache`, then sleep+wake (drops the KV cache), then - if still bad - chat requests get a 503 that says
  to restart the model, instead of silently wrong answers. `POST /cache-check` on the control socket runs one now.
- Tests: `test_llm_gate_cache.py` (6 new) + the existing 23 gate tests: `tests_llm_gate_cache_watch.txt` (29 passed).
  Diff: `llm_gate_cache_watch.diff`.
- Needs: llm_gate in front of glm53 on titan (the residency work) with VLLM_SERVER_DEV_MODE=1 (dev endpoints reachable
  only through the gate's control side - already the residency design).

- Probe comparison made coarse (12-24, after the hybrid-model finding): the first 6 words + tool names instead of
  16 tokens of exact text. A healthy cache hit on this model restores a saved recurrent state through other kernels,
  so it can drift a few tokens later; the corrupted cache was wrong from the first words ("I notice there's no
  question in your message" instead of calling br_open). New test
  `test_late_wobble_on_a_healthy_cache_is_not_corruption`: fails on the exact-text version (1 failed), passes now;
  all gate tests 30 passed (`tests_llm_gate_coarse_probe.txt`). Still to measure on the real server: how often
  healthy cached vs bypassed 16-token probes differ at all.

## 4. Cost of turning prefix caching off (estimate from the logs; to be measured)
- Cache-miss requests: median 13.7K prompt tokens, ~20.6 s to first token (~620 tok/s prefill).
- Cache-hit requests: median 3.95K new tokens, ~8.7 s to first token.
- So caching off adds roughly 12 s per model call (more for long browsing prompts: a 35K prompt is ~55 s),
  about +30 s per eval task (2.6 calls) on ~100 s: roughly +30% wall time.

## 5. The background bursts: skill extraction with a 30 s timeout (fixed by patch 51, staged)
- Source: `services/memory/skill_extractor.py` asks the model to extract a skill after agent chats, with `timeout=30`.
  glm53 thinks at ~18 tok/s (corrected 2026-12-26 from ~10; the conclusion is unchanged), so every job ran 30 s and was abandoned (`client-gone` in the proxy log), one job after
  another (the 03:41-03:49 and 05:49-05:53 bursts). On titan the same happens after agent chats.
- Patch 51: for local endpoints low reasoning effort, no retries, TITAN_SKILL_EXTRACT_TIMEOUT s (default 180);
  hosted endpoints unchanged. Test: `tests_patch51_skill_extract.txt` (2 passed). Not the corruption trigger.
