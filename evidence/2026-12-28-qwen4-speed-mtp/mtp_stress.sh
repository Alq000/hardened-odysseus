#!/bin/sh
# 3 cold starts x {titan QWEN4_MTP=1 (1.4 GB KV), 1.0 GB KV}, a 17-request burst each. Log: speed/mtp_stress.out
cd /work/evals
eval "$(sed -n '/^start() {/,/^}/p' speed/matrix_qwen4.sh)"
S='--speculative-config {"method":"mtp","num_speculative_tokens":3}'
for rep in 1 2 3; do
  for kv in 1400000000 1000000000; do
    n="st-kv$kv-r$rep"
    if start "$n" "QWEN4_EXTRA=$S --kv-cache-memory-bytes $kv"; then
      nice python3 -u speed/mtp_stress.py; rc=$?
      oom=$(grep -c "OutOfMemoryError" /work/gpu-logs/sp-$n.log)
      echo "RESULT kv=$kv rep=$rep burst_rc=$rc oom_lines=$oom"
    else echo "RESULT kv=$kv rep=$rep FAILED_TO_START"; fi
  done
done
devctl gpu-exec sh /work/.gpu-home/sp-stop.sh >/dev/null 2>&1; echo "stress done"
