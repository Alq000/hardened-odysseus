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
- Arm A (eval config + dev mode for the reset test): RUNNING.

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

## 4. Cost of turning prefix caching off (estimate from the logs; to be measured)
- Cache-miss requests: median 13.7K prompt tokens, ~20.6 s to first token (~620 tok/s prefill).
- Cache-hit requests: median 3.95K new tokens, ~8.7 s to first token.
- So caching off adds roughly 12 s per model call (more for long browsing prompts: a 35K prompt is ~55 s),
  about +30 s per eval task (2.6 calls) on ~100 s: roughly +30% wall time.

## 5. The background bursts: skill extraction with a 30 s timeout (fixed by patch 51, staged)
- Source: `services/memory/skill_extractor.py` asks the model to extract a skill after agent chats, with `timeout=30`.
  glm53 thinks at ~10 tok/s, so every job ran 30 s and was abandoned (`client-gone` in the proxy log), one job after
  another (the 03:41-03:49 and 05:49-05:53 bursts). On titan the same happens after agent chats.
- Patch 51: for local endpoints low reasoning effort, no retries, TITAN_SKILL_EXTRACT_TIMEOUT s (default 180);
  hosted endpoints unchanged. Test: `tests_patch51_skill_extract.txt` (2 passed). Not the corruption trigger.
