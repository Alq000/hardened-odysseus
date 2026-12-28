# Preparation (12-27, while the glm53 start-time matrix runs)

## Why level 2 failed on 12-24 (qwen4)
- 12-24's script woke everything with a plain `POST /wake_up` and then called `reload_weights`. vLLM refused:
  "Updating weights layer by layer needs about 28.61 GiB of free device memory, at least 9.54 GiB for the largest
  layer alone, but only 3.76 GiB is free beside the extensible KV cache. Pause generation with the cache c…"
  (`evidence/2026-12-24-residency/qwen4-run.log`).
- So the KV cache was already back in VRAM. vLLM's intended order is: `wake_up?tags=weights` → `reload_weights` →
  `wake_up?tags=kv_cache`. That's the first thing to test (`measure_standby.py` mode l2).
- Open question: 28.6 GiB "needed" and 9.5 GiB for the "largest layer" are odd for qwen4 (~17.5 GiB of weights
  per card). Read the message's source in the qwen4 image's vLLM. If the layer-by-layer reload can't fit on a 24 GB
  card even without the KV cache, the alternatives are a newer vLLM, a small fix, or our own drop + reload
  (loader / preprocessed cache).

## Security (plan item 5): what exists and what's missing
- `files/llm_gate.py` = an allowlist proxy between clients and vLLM. `tests/test_llm_gate.py::
  test_dev_and_unknown_endpoints_never_reach_vllm` proves /sleep, /wake_up, /is_sleeping, /collective_rpc,
  /reset_prefix_cache, /start_profile, /server_info and encoded/traversal variants never reach vLLM (403 or closed).
  Sleep/wake only go through its separate private control socket.
- **Gap 1:** llm_gate's level-2 wake uses the same broken order as 12-24 (`test_level2_wake_reloads_weights`
  expects `/wake_up` then `/collective_rpc`). If the tags order works, fix it there too.
- **Gap 2:** titan's launchers don't put llm_gate in front of the models yet. Today that's safe only because qwen4
  runs without VLLM_SERVER_DEV_MODE, so the dev endpoints don't exist. Turning on sleep (dev mode) on titan
  REQUIRES the gate in front of Odysseus, the agent and cc-llm first. Then add a test that each of those clients'
  configured URL points at the gate's public socket, not at vLLM directly.

## Kit
- `/work/evals/standby/measure_standby.py`: modes l1 / l2 (tags order) / stop, 3 reps each, resumable JSONL.
  Records standby time, VRAM, server RSS, MemAvailable, Unevictable/Mlocked (= locked RAM), wake/ready time, TTFT,
  decode tok/s and a logprob diff vs baseline (base1 vs base2 = noise floor).
- `/work/evals/standby/qwen4-standby.sh`: titan's qwen4 flags + dev mode + --enable-sleep-mode (sandbox only).
- Run: `devctl gpu-start qwen4`; `devctl gpu-bg qwen4 sh /work/evals/standby/qwen4-standby.sh`;
  `devctl gpu-bg proxy sh /work/evals/servers/proxy.sh`; then `python3 measure_standby.py qwen4 OUT.jsonl`
  (in the background).
