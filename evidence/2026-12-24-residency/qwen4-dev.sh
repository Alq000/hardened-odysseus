#!/bin/sh
# qwen4 like servers/qwen4.sh plus dev endpoints and sleep mode (titan's qwen4 launcher has no --enable-sleep-mode:
# without it /sleep answers 200 and frees nothing).
export VLLM_SERVER_DEV_MODE=1 QWEN4_EXTRA=--enable-sleep-mode
exec sh /work/evals/servers/qwen4.sh
