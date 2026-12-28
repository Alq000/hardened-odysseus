#!/bin/sh
# qwen4 speed matrix: layouts x MTP, ctx 2K/15K/40K, 3 reps each (qwen4_speed.py). Resumable: finished variants are
# listed in runs/speed/qwen4-matrix.done. Each variant = a fresh server start.
cd /work/evals; O=runs/speed; mkdir -p $O; DONE=$O/qwen4-matrix.done; touch $DONE
# exactly titan's QWEN4_MTP=1: 3 draft tokens AND the launcher's KV cache cap of 1.4 GB
MTP='--speculative-config {"method":"mtp","num_speculative_tokens":3} --kv-cache-memory-bytes 1400000000'
KV='--kv-cache-memory-bytes 1400000000'   # same KV budget for every variant (auto-fit gave plain tp2 only 36K ctx)
MTPBIG='--speculative-config {"method":"mtp","num_speculative_tokens":3} --gpu-memory-utilization 0.92'
start() {  # name, env...
  printf '%s\n' 'pkill -f "harness/[p]roxy.py 8000"; pkill -f "[v]llm serve"; for i in $(seq 60); do pgrep -f "[v]llm serve|VLLM::" >/dev/null || break; sleep 2; done; pkill -9 -f "VLLM::|[v]llm serve"; sleep 5' > /work/.gpu-home/sp-stop.sh
  devctl gpu-exec sh /work/.gpu-home/sp-stop.sh >/dev/null 2>&1
  n=$1; shift
  devctl gpu-bg "sp-$n" env "$@" sh /work/evals/servers/qwen4.sh >/dev/null
  devctl gpu-bg proxy sh /work/evals/servers/proxy.sh >/dev/null
  for i in $(seq 450); do curl -sf -m3 http://gpu:8000/v1/models >/dev/null 2>&1 && return 0
    grep -q "Engine core initialization failed\|Traceback" /work/gpu-logs/sp-$n.log 2>/dev/null && return 1; sleep 2; done; return 1
}
run() {  # name, env...
  n=$1; grep -qx "$n" $DONE && return
  if start "$@"; then nice python3 -u speed/qwen4_speed.py "$n" $O/qwen4-matrix.jsonl && echo "$n" >> $DONE
  else echo "$n FAILED TO START (see /work/gpu-logs/sp-$n.log)"; echo "$n" >> $DONE; fi
}
run tp2-auto  QWEN4_PLAIN=1                  # titan default (auto KV): records which ctx fit
run tp2       "QWEN4_EXTRA=$KV"
run tp2-mtp   "QWEN4_EXTRA=$MTP"
run pp2       "QWEN4_PAR=--pipeline-parallel-size 2" "QWEN4_EXTRA=$KV"
run pp2-mtp   "QWEN4_PAR=--pipeline-parallel-size 2" "QWEN4_EXTRA=$MTP"
run tp2-ll    NCCL_PROTO=LL "QWEN4_EXTRA=$KV"
run tp2-ll-mtp NCCL_PROTO=LL "QWEN4_EXTRA=$MTP"
run tp2-ipc   VLLM_ALLREDUCE_USE_FLASHINFER_PCIE_IPC=1 "QWEN4_EXTRA=$KV"
run tp2-ipc-mtp VLLM_ALLREDUCE_USE_FLASHINFER_PCIE_IPC=1 "QWEN4_EXTRA=$MTP"
run tp2-mtp-bigkv "QWEN4_EXTRA=$MTPBIG"     # only meaningful if tp2-mtp cannot hold 40K
# MTP OOMed on the first request with the 1.4 GB KV setting (512 MiB spec-decode logits workspace, ~600 MiB free):
MTPS16='--speculative-config {"method":"mtp","num_speculative_tokens":3} --kv-cache-memory-bytes 1400000000 --max-num-seqs 16'
MTPKV1='--speculative-config {"method":"mtp","num_speculative_tokens":3} --kv-cache-memory-bytes 1000000000'
run tp2-mtp-s16 "QWEN4_EXTRA=$MTPS16"
run tp2-mtp-kv1 "QWEN4_EXTRA=$MTPKV1"
echo "matrix done"
