#!/bin/sh
# qwen4 in the GPU workbench, same vLLM flags as titan's `qwen4 serve` (defaults: vision on, MTP off, 16 seqs).
# QWEN4_PAR overrides the parallel layout (default "--tensor-parallel-size 2"; e.g. "--pipeline-parallel-size 2").
# vLLM listens on 127.0.0.1:8001; the eval proxy (harness/proxy.py) listens on :8000 in front of it.
export VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export HOME=/work/.gpu-home; mkdir -p "$HOME"
exec vllm serve /models/Qwen4-35B-A3B-FP8 --served-model-name qwen4-35b-a3b --host 127.0.0.1 --port 8001 \
  --trust-remote-code ${QWEN4_PAR:---tensor-parallel-size 2} --max-num-seqs "${QWEN4_MAX_SEQS:-16}" \
  --kv-cache-dtype fp8 --enable-prefix-caching --disable-flashinfer-autotune \
  --enable-auto-tool-choice --tool-call-parser qwen4 --reasoning-parser qwen4 \
  --max-model-len "${MAX_MODEL_LEN:-auto}" ${QWEN4_EXTRA:-}
