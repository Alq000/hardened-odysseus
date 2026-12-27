#!/bin/bash
# Short eval subset (the concurrency-validation subset, serial, high effort, 2 repeats) on the standard eval server:
# current profile vs EXL3_HYBRID_GPU_FRAC=0.7. Resumable (markers in runs/offload/quality/).
set -euo pipefail
cd /work/evals; Q=runs/offload/quality; mkdir -p $Q
SUB=R02,R07,R10,B01,B03,W01,W03,W05,T02,T04,X03,X04
peek() { printf '%s\n' "$1" > /work/.gpu-home/oq-cmd.sh; devctl gpu-exec sh /work/.gpu-home/oq-cmd.sh; }
stop_server() { peek 'pkill -f "harness/[p]roxy.py 8000"; pkill -f "[v]llm serve"; for i in $(seq 60); do pgrep -f "[v]llm serve" >/dev/null || break; sleep 2; done; sleep 5' || true; }
start() {  # env assignments...
  stop_server
  devctl gpu-bg glm53 env VLLM_SERVER_DEV_MODE=1 "$@" sh /work/evals/servers/glm53.sh
  devctl gpu-bg proxy sh /work/evals/servers/proxy.sh
  local i=0; until curl -sf -m5 http://gpu:8000/v1/models >/dev/null 2>&1; do i=$((i+1))
    if [ $i -gt 240 ] || grep -q "Engine core initialization failed" /work/gpu-logs/glm53.log 2>/dev/null; then echo "server did not start"; exit 1; fi
    sleep 5; done
}
arm() {  # name, env assignments...
  local name=$1; shift
  [ -f $Q/$name.done ] && return 0
  echo "== $name: $* ($(date))"; start "$@"
  local prev; prev=$(ls -td runs/*-oq-$name-glm53 2>/dev/null | head -1 || true)
  if [ -n "$prev" ]; then python3 -u harness/run.py --model glm53 --canary-every 5 --resume "$(basename "$prev")"
  else python3 -u harness/run.py --model glm53 --canary-every 5 --only $SUB --repeats 2 --effort high --label "oq-$name"; fi
  ls -td runs/*-oq-$name-glm53 | head -1 | xargs basename > $Q/$name.run; touch $Q/$name.done
}
arm base
arm frac70 EXL3_HYBRID_GPU_FRAC=0.7
start   # back to the standard eval server
python3 harness/report.py runs/$(cat $Q/base.run) runs/$(cat $Q/frac70.run) 2>&1 | tail -20
