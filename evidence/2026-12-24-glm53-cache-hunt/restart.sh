#!/bin/bash
# restart glm53 in the GPU workbench with overrides and wait until it serves: bash restart.sh NAME [KEY=VALUE ...]
set -euo pipefail
name=$1; shift
devctl gpu-exec sh /work/.gpu-home/stop_vllm.sh
devctl gpu-bg "$name" sh /work/evals/cachebug/serve_arm.sh "$@"
sleep 20
for i in $(seq 1 120); do
  curl -sf -m 5 http://gpu:8000/v1/models >/dev/null && { echo "up after $((20+i*5)) s"; exit 0; }
  sleep 5
done
echo "did not come up; tail of log:"; tail -20 "/work/gpu-logs/$name.log"; exit 1
