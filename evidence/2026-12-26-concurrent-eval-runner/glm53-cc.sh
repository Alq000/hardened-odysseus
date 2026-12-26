#!/bin/sh
# My eval server for the concurrency work: exactly servers/glm53.sh, plus two changes on MY sandbox server only:
#   MAX_NUM_SEQS (default 3; the image profile has 1 = one request at a time) and vLLM --enable-prompt-tokens-details
#   (each response reports usage.prompt_tokens_details.cached_tokens; it changes nothing that is computed).
# The image's own serve script is copied with that one flag added and put first on PATH.
set -eu
export MAX_NUM_SEQS="${MAX_NUM_SEQS:-3}"
d=/work/.gpu-home/serve-cc; mkdir -p "$d"
sed 's|^  --enable-auto-tool-choice \\$|  --enable-auto-tool-choice --enable-prompt-tokens-details \\|' \
  /usr/local/bin/glm53-serve > "$d/glm53-serve"
grep -q -- '--enable-prompt-tokens-details' "$d/glm53-serve" || { echo "serve script moved: flag not added"; exit 1; }
chmod 755 "$d/glm53-serve"
export PATH="$d:$PATH"
echo "[glm53-cc] MAX_NUM_SEQS=$MAX_NUM_SEQS, --enable-prompt-tokens-details"
exec sh /work/evals/servers/glm53.sh
