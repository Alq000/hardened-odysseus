#!/bin/bash
cd /work/evals
python3 -u resid2/matrix.py
devctl gpu-bg glm53 env VLLM_SERVER_DEV_MODE=1 TITAN_WCACHE_DIR=/models-cc/wcache EXL3_HYBRID_GPU_FRAC=0.7 MAX_MODEL_LEN=245760 KDA_CKPT=2 MAX_NUM_SEQS=1 sh /work/evals/servers/glm53-cc.sh
devctl gpu-bg proxy sh /work/evals/servers/proxy.sh
echo "matrix exit $(date -u)" >> runs/chain.log
