#!/bin/bash
# Round 2 (12-27 16:30): KDA_CKPT=2 = checkpoints + scheduler fix (middle chunks aligned), ABA vs plain; fixed needle test.
# KDA prefill checkpoint A/B, rigorous: ABAB order (F1 K1 F2 K2), same context length for both arms, frac 0.7 both,
# MAX_NUM_SEQS=1 like titan. Per arm: measure.py (cool sweep, 10 min heat, hot sweep, prompt logprobs, needles).
# Resumable: arm skipped when OUT/<arm>.done exists; measure.py resumes per phase.
set -euo pipefail
cd /work/evals; O=runs/kdaab; mkdir -p $O
peek() { printf '%s\n' "$1" > /work/.gpu-home/kab-cmd.sh; devctl gpu-exec sh /work/.gpu-home/kab-cmd.sh; }
stop_server() { peek 'pkill -f "harness/[p]roxy.py 8000"; pkill -f "[v]llm serve"; for i in $(seq 60); do pgrep -f "[v]llm serve" >/dev/null || break; sleep 2; done; sleep 5' || true; }
COMMON="EXL3_HYBRID_GPU_FRAC=0.7 MAX_MODEL_LEN=245760"
arm() {  # name, extra env...
  local name=$1; shift
  [ -f $O/$name.done ] && return 0
  echo "== $name: $COMMON $* ($(date -u))"
  stop_server
  date -u +%s > $O/$name.load_start
  devctl gpu-bg "kab-$name" env VLLM_SERVER_DEV_MODE=1 MAX_NUM_SEQS=1 $COMMON "$@" sh /work/evals/servers/glm53-cc.sh
  devctl gpu-bg proxy sh /work/evals/servers/proxy.sh
  local i=0; until curl -sf -m5 http://gpu:8000/v1/models >/dev/null 2>&1; do i=$((i+1))
    if [ $i -gt 360 ] || grep -q "Engine core initialization failed" /work/gpu-logs/kab-$name.log 2>/dev/null; then
      echo "$name did not start"; exit 1; fi
    sleep 5; done
  date -u +%s > $O/$name.ready
  grep -m3 -i "kda\|ckpt\|checkpoint" /work/gpu-logs/kab-$name.log > $O/$name.server-flags.txt || true
  PHASES="sweep-cool logprobs needle2" python3 -u kdaab/measure.py "$name" $O
  touch $O/$name.done
}
arm C1 KDA_CKPT=2
arm F3
arm C2 KDA_CKPT=2
stop_server
devctl gpu-bg glm53 env VLLM_SERVER_DEV_MODE=1 sh /work/evals/servers/glm53.sh   # back to the standard eval server
devctl gpu-bg proxy sh /work/evals/servers/proxy.sh
python3 kdaab/analyze.py $O | tee $O/report2.md
