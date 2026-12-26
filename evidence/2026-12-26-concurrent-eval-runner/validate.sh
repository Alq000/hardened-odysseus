#!/bin/bash
# Run AFTER the overnight queue and postqueue have finished (not part of either). Resumable per arm.
set -euo pipefail
cd /work/evals
SUB=R02,R07,R10,B01,B03,W01,W03,W05,T02,T04,X03,X04
mkdir -p runs/concurrency
if [ ! -f runs/concurrency/proxy.restarted ]; then
  # restart the eval proxy (mine, in the GPU workbench) with the slot-aware version, before BOTH arms
  devctl gpu-exec pkill -f "harness/[p]roxy.py 8000" || true; sleep 2
  devctl gpu-bg proxy sh /work/evals/servers/proxy.sh
  until curl -sf -m5 http://gpu:8000/v1/models >/dev/null; do sleep 3; done
  curl -sf -XPOST http://gpu:8000/__eval/tag -H 'content-type: application/json' -d '{"tag":"x/_idle","slot":0}' >/dev/null
  touch runs/concurrency/proxy.restarted
fi
arm() { # name, then the command; resumes an arm whose run folder exists
  local name=$1; shift
  [ -f "runs/concurrency/$name.done" ] && return 0
  local t0; t0=$(date +%s)
  local prev; prev=$(ls -td runs/*-cval-$name-glm53 2>/dev/null | head -1 || true)
  if [ -n "$prev" ]; then echo "resuming $prev (elapsed below then covers only this part)"; "$@" --resume "$(basename "$prev")" | tee -a "runs/concurrency/$name.log"
  else "$@" --only $SUB --repeats 2 --effort high --label "cval-$name" | tee -a "runs/concurrency/$name.log"; fi
  ls -td runs/*-cval-$name-glm53 | head -1 | xargs basename > "runs/concurrency/$name.run"
  echo "elapsed $(( $(date +%s) - t0 )) s" >> "runs/concurrency/$name.elapsed"; touch "runs/concurrency/$name.done"
}
arm serial python3 -u harness/run.py --model glm53 --canary-every 5
arm conc2  python3 -u harness/prun.py --model glm53 --concurrency 2 --canary-every 5
python3 concurrency/validate.py "runs/$(cat runs/concurrency/serial.run)" "runs/$(cat runs/concurrency/conc2.run)" \
  | tee runs/concurrency/validation.txt
cat runs/concurrency/*.elapsed
