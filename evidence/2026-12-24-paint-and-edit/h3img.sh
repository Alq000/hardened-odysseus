#!/bin/sh
# ComfyUI in the GPU workbench like titan's `h3img serve` start_server() (same flags, nodes whitelist, models
# read-only); TCP 127.0.0.1:8188 inside the workbench instead of titan's socket bridge.
set -eu
C=/work/.gpu-home/comfy
export HOME=$C/home XDG_CACHE_HOME=$C/home TRITON_CACHE_DIR=$C/triton HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 DO_NOT_TRACK=1
export CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=0,1
cd /opt/ComfyUI
exec python main.py --listen 127.0.0.1 --port 8188 --offline --disable-auto-launch --disable-assets \
  --disable-all-custom-nodes --whitelist-custom-nodes ComfyUI-MiniMaxH3-Context-Loop \
  ComfyUI-Fantastic-MiniMaxH3-PromptBuilder ComfyUI-VideoHelperSuite comfyui-h3-oneclick-swap titan_growmask \
  --models-directory /models/h3img --output-directory $C/out --input-directory $C/in \
  --temp-directory $C/temp --previews-directory $C/previews --user-directory $C/state/user \
  --database-url sqlite:///$C/state/user/comfyui.db
