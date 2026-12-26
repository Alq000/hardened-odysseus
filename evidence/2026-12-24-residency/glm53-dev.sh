#!/bin/sh
# glm53 exactly like servers/glm53.sh, plus vLLM's dev endpoints (/sleep, /wake_up, /collective_rpc) for the
# residency measurements. Only inside the GPU workbench (no network; only this sandbox reaches it).
export VLLM_SERVER_DEV_MODE=1
exec sh /work/evals/servers/glm53.sh
