#!/bin/bash
# Concurrency validation, PREREG.md. Run AFTER the overnight queue and postqueue (not part of either).
# Resumable: every step leaves a marker in runs/concurrency/. Log: runs/concurrency/validate.log
set -euo pipefail
cd /work/evals
SUB=R02,R07,R10,B01,B03,W01,W03,W05,T02,T04,X03,X04
C=runs/concurrency; mkdir -p $C
peek() { printf '%s\n' "$1" > /work/.gpu-home/cval-cmd.sh; devctl gpu-exec sh /work/.gpu-home/cval-cmd.sh; }
wait_up() { local i=0; until curl -sf -m5 http://gpu:8000/v1/models >/dev/null 2>&1; do
  i=$((i+1)); [ $i -gt 240 ] && return 1; sleep 5; done; }
stop_server() {   # my own eval server + proxy in the GPU workbench
  peek 'pkill -f "harness/[p]roxy.py 8000"; pkill -f "[v]llm serve"; for i in $(seq 60); do pgrep -f "[v]llm serve" >/dev/null || break; sleep 2; done; sleep 5' || true
}
start() {   # $1 = server script, $2 = MAX_NUM_SEQS ("" = profile)
  if [ -n "$2" ]; then devctl gpu-bg glm53cc env VLLM_SERVER_DEV_MODE=1 MAX_NUM_SEQS="$2" sh "/work/evals/servers/$1"
  else devctl gpu-bg glm53 env VLLM_SERVER_DEV_MODE=1 sh "/work/evals/servers/$1"; fi
  devctl gpu-bg proxy sh /work/evals/servers/proxy.sh
  wait_up
}
# step 0a: server with MAX_NUM_SEQS 3 (fallback 2, else restore the profile server and stop)
if [ ! -f $C/server.seqs ]; then
  stop_server
  if start glm53-cc.sh 3; then echo 3 > $C/server.seqs
  else echo "MAX_NUM_SEQS=3 did not come up (log /work/gpu-logs/glm53cc.log)"; stop_server
       if start glm53-cc.sh 2; then echo 2 > $C/server.seqs
       else stop_server; start glm53.sh "" || true; echo "neither 3 nor 2 seqs start: stay serial" | tee $C/validation.txt; exit 0; fi
  fi
  curl -sf -XPOST http://gpu:8000/__eval/tag -H 'content-type: application/json' -d '{"tag":"cval/_idle","slot":0}' >/dev/null \
    || { echo "proxy is not slot-aware"; exit 1; }
fi
SEQS=$(cat $C/server.seqs)
# step 0b: throughput -> N (or stop)
if [ ! -f $C/N ]; then
  curl -sf -XPOST http://gpu:8000/__eval/tag -H 'content-type: application/json' -d '{"tag":"cval/_throughput"}' >/dev/null
  python3 -u concurrency/throughput.py | tee $C/throughput.jsonl
  python3 - "$SEQS" > $C/N <<'PY'
import json, sys
s = [json.loads(l[8:]) for l in open("runs/concurrency/throughput.jsonl") if l.startswith("SUMMARY ")][-1]
seqs = int(sys.argv[1])
print(0 if s["x2"] < 1.30 else (3 if seqs >= 3 and s["x3_over_2"] >= 1.15 else 2))
PY
  echo "throughput $(grep SUMMARY $C/throughput.jsonl) seqs $SEQS -> N=$(cat $C/N)"
fi
N=$(cat $C/N)
if [ "$N" = 0 ]; then echo "x2 < 1.30: concurrency not worth it, stay serial" | tee $C/validation.txt; exit 0; fi
arm() { # name, command...; resumes an arm whose run folder exists
  local name=$1; shift
  [ -f "$C/$name.done" ] && return 0
  local t0 prev; t0=$(date +%s)
  prev=$(ls -td runs/*-cval-$name-glm53 2>/dev/null | head -1 || true)
  if [ -n "$prev" ]; then echo "resuming $prev (elapsed then covers only this part)"; "$@" --resume "$(basename "$prev")"
  else "$@" --only $SUB --repeats 2 --effort high --label "cval-$name"; fi
  ls -td runs/*-cval-$name-glm53 | head -1 | xargs basename > "$C/$name.run"
  echo "$name elapsed $(( $(date +%s) - t0 )) s" >> "$C/elapsed.txt"; touch "$C/$name.done"
}
arm serial python3 -u harness/run.py --model glm53 --canary-every 5
arm conc python3 -u harness/prun.py --model glm53 --concurrency "$N" --canary-every 5
python3 concurrency/validate.py "runs/$(cat $C/serial.run)" "runs/$(cat $C/conc.run)" "$N" | tee $C/validation.txt
cat $C/elapsed.txt
