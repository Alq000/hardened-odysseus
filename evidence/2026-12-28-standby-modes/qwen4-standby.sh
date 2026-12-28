#!/bin/sh
# qwen4 for the standby measurements: titan's flags (servers/qwen4.sh) + dev endpoints (sleep/wake/collective_rpc,
# sandbox only) + vLLM sleep mode (titan's launcher doesn't have it yet).
export VLLM_SERVER_DEV_MODE=1 QWEN4_EXTRA=--enable-sleep-mode
exec sh /work/evals/servers/qwen4.sh
