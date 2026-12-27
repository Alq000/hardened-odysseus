#!/bin/bash
# Expert-offload variants on MY sandbox server, serial, resumable (markers in runs/offload/). Run after the chain.
# Each: restart glm53 (servers/glm53-cc.sh, MAX_NUM_SEQS=1 like titan) with env overrides -> bench.py + dmon.
set -euo pipefail
cd /work/evals; O=runs/offload; mkdir -p $O
P=/opt/glm53/configs/lru-plan-2x3090-13312m-k3.json
python3 offload/scale_plan.py /work/.gpu-home/glm53src/lru-plan-2x3090-13312m-k3.json /work/.gpu-home/plan-plus1700m.json $((1700*1024*1024)) > $O/plan-plus1700m.txt
peek() { printf '%s\n' "$1" > /work/.gpu-home/off-cmd.sh; devctl gpu-exec sh /work/.gpu-home/off-cmd.sh; }
stop_server() { peek 'pkill -f "harness/[p]roxy.py 8000"; pkill -f "nvidia-smi [d]mon"; pkill -f "[v]llm serve"; for i in $(seq 60); do pgrep -f "[v]llm serve" >/dev/null || break; sleep 2; done; sleep 5' || true; }
run() {  # name, env assignments...
  local name=$1; shift
  [ -f $O/$name.done ] && return 0
  echo "== $name: $* ($(date))"
  stop_server
  devctl gpu-bg "off-$name" env VLLM_SERVER_DEV_MODE=1 MAX_NUM_SEQS=1 "$@" sh /work/evals/servers/glm53-cc.sh
  devctl gpu-bg proxy sh /work/evals/servers/proxy.sh
  local i=0; until curl -sf -m5 http://gpu:8000/v1/models >/dev/null 2>&1; do i=$((i+1))
    if [ $i -gt 240 ] || grep -q "Engine core initialization failed" /work/gpu-logs/off-$name.log 2>/dev/null; then   # fail fast (12-27: 4 x 20 min lost)
      echo "$name did not start: $(grep -m1 -o 'ValueError: .\{0,160\}' /work/gpu-logs/off-$name.log)"; touch $O/$name.failed; return 0; fi
    sleep 5; done
  devctl gpu-bg "dmon-$name" nvidia-smi dmon -s ut -d 1
  python3 -u offload/bench.py "$name" $O | tee $O/$name.txt || { echo "$name bench failed: $(grep -m1 -o 'OutOfMemoryError: .\{0,120\}' /work/gpu-logs/off-$name.log)"; touch $O/$name.failed; return 0; }
  peek 'pkill -f "nvidia-smi [d]mon"' || true
  cp /work/gpu-logs/dmon-$name.log $O/ 2>/dev/null || true
  grep -h "EXL3 LRU counters" /work/gpu-logs/off-$name.log | tail -4 > $O/$name.lru.txt || true
  peek 'nvidia-smi --query-gpu=index,memory.used --format=csv,noheader' > $O/$name.vram.txt
  case " ${REPLAY_VARIANTS:-base kdackpt base2 kdackptb base3} " in *" $name "*) bash /work/evals/servers/kda_ckpt/gpu_test.sh "$name" $O | tee -a $O/$name.txt ;; esac
  touch $O/$name.done
}
if [ ! -f $O/membw.done ]; then stop_server; devctl gpu-exec python3 /work/evals/offload/membw.py 1 4 8 16 24 | tee $O/membw.txt; touch $O/membw.done; fi
run base                                                        # the profile as is (control)
run base-diag EXL3_LRU_LOG_EVERY=4200                           # same + LRU hit-rate log every ~100 tokens
run frac0 EXL3_HYBRID_GPU_FRAC=0.0
run frac15 EXL3_HYBRID_GPU_FRAC=0.15
run frac50 EXL3_HYBRID_GPU_FRAC=0.5
run pf2 EXL3_PREFETCH_K=2
run pf4 EXL3_PREFETCH_K=4
# 12-27 fix: KV budget 1.22 GiB fits 91,392 tokens -> 90,112 (88K); MTP's draft layer needs more KV -> max 224K context
run kvsmall2 MAX_MODEL_LEN=90112 KV_CACHE_MEMORY_BYTES=1336934400 EXL3_LRU_CAPACITY_PLAN=/work/.gpu-home/plan-plus1700m.json EXL3_LRU_LOG_EVERY=4200
# 12-27: mtp1b OOMed on GPU1 in prefill (draft layer has no VRAM left at 3 GiB KV). Give it the small KV (1.25 GiB,
# MTP KV/token ~8% larger -> 80K ctx) with the stock expert plan, so MTP gets the ~1.8 GiB the small KV frees.
MTP="GLM53_MODEL_OVERRIDE=/models-cc/glm53-mtp-view EXL3_MTP_TENSOR_BITS=/models-cc/glm53-mtp-view/mtp_tensor_bits.json MAX_MODEL_LEN=81920 KV_CACHE_MEMORY_BYTES=1336934400"
run kvsmall-stock MAX_MODEL_LEN=81920 KV_CACHE_MEMORY_BYTES=1336934400   # control for mtp1c/mtp2c (same KV + plan, no MTP)
run mtp1c $MTP SPEC_MTP=1 EXL3_DYNAMIC_LRU_MAX_TOKENS=2
run mtp2c $MTP SPEC_MTP=2 EXL3_DYNAMIC_LRU_MAX_TOKENS=3
run ngram3 SPEC_NGRAM=3 EXL3_DYNAMIC_LRU_MAX_TOKENS=4
run frac70 EXL3_HYBRID_GPU_FRAC=0.7                            # 12-27: frac trend 0->0.5 still rising
run frac100 EXL3_HYBRID_GPU_FRAC=1.0
run frac50pf4 EXL3_HYBRID_GPU_FRAC=0.5 EXL3_PREFETCH_K=4
run kdackpt KDA_CKPT=1                                          # internal KDA prefill checkpoints (no block-split prefill)
# 12-27 round 3: fixes from the logs' own "estimated maximum model length" + repeats (base 20.04 vs base2 21.67 = 8% drift)
run base3
run frac70b EXL3_HYBRID_GPU_FRAC=0.7
MTP="GLM53_MODEL_OVERRIDE=/models-cc/glm53-mtp-view EXL3_MTP_TENSOR_BITS=/models-cc/glm53-mtp-view/mtp_tensor_bits.json KV_CACHE_MEMORY_BYTES=1336934400"
run mtp1d $MTP MAX_MODEL_LEN=77824 SPEC_MTP=1 EXL3_DYNAMIC_LRU_MAX_TOKENS=2     # 1.22 GiB fits < 81920 with MTP
run mtp2d $MTP MAX_MODEL_LEN=73728 SPEC_MTP=2 EXL3_DYNAMIC_LRU_MAX_TOKENS=3
run ngram3b MAX_MODEL_LEN=229376 SPEC_NGRAM=3 EXL3_DYNAMIC_LRU_MAX_TOKENS=4      # 3.08 GiB fits ~239K with ngram
run kdackptb MAX_MODEL_LEN=245760 KDA_CKPT=1                                     # 3.08 GiB fits ~253K with ckpt
run frac50b EXL3_HYBRID_GPU_FRAC=0.5
run base4
run frac70c EXL3_HYBRID_GPU_FRAC=0.7
stop_server
devctl gpu-bg glm53 env VLLM_SERVER_DEV_MODE=1 sh /work/evals/servers/glm53.sh   # back to the standard eval server
devctl gpu-bg proxy sh /work/evals/servers/proxy.sh
for f in $O/*.txt; do grep -h "SUMMARY\|^replay" "$f" 2>/dev/null; done
python3 /work/evals/servers/kda_ckpt/compare_outputs.py --diff $O/base3.outputs.json $O/kdackptb.outputs.json || true
python3 /work/evals/servers/kda_ckpt/compare_outputs.py --diff $O/base.outputs.json $O/base2.outputs.json || true
