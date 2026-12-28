#!/bin/sh
# runs in the GPU workbench: llm_gate (level 1, auto-sleep after 20 s) in front of the running qwen4 vLLM (:8001)
cd /work/.gpu-home/gate && rm -f pub.sock ctl.sock state.json
LLM_GATE_IDLE_MIN=0.34 LLM_GATE_LEVEL=1 LLM_GATE_STATE=/work/.gpu-home/gate/state.json \
  exec python3 -I /work/titan-browser/files/llm_gate.py /work/.gpu-home/gate/pub.sock /work/.gpu-home/gate/ctl.sock 127.0.0.1:8001
