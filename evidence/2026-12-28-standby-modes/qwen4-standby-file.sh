#!/bin/sh
# qwen4 with sleep mode, dev endpoints (GPU sandbox only) and the weights' sleep backup in files (titan_sleep_file.py)
export VLLM_SERVER_DEV_MODE=1 TITAN_SLEEP_DIR=/models-cc/titan-sleep PYTHONPATH=/work/evals/standby
export QWEN4_EXTRA="--enable-sleep-mode --worker-extension-cls titan_sleep_file.TitanSleepFile"
exec sh /work/evals/servers/qwen4.sh
