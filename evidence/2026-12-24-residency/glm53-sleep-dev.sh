#!/bin/sh
# glm53 exactly like servers/glm53.sh, plus vLLM's dev endpoints (/sleep, /wake_up, /collective_rpc) for the
# residency measurements. Only inside the GPU workbench (no network; only this sandbox reaches it).
# RESIDENCY: the image's glm53-serve has no --enable-sleep-mode (sleep then answers 200 and frees nothing), so a copy
# with that one flag added comes first on PATH (/work/.gpu-home/sleepbin/glm53-serve).
export VLLM_SERVER_DEV_MODE=1
export PATH=/work/.gpu-home/sleepbin:$PATH
exec sh /work/evals/servers/glm53.sh
