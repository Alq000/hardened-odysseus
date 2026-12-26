#!/bin/sh
# Cache-hunt shim: glm53-serve has no pass-through for extra vLLM flags; this appends $VLLM_EXTRA_ARGS
# (word-split on purpose, e.g. "--mamba-cache-mode all") and runs the image's real vllm.
echo "[vllm-shim] extra args: ${VLLM_EXTRA_ARGS:-none}" >&2
# shellcheck disable=SC2086
exec /usr/local/bin/vllm "$@" ${VLLM_EXTRA_ARGS:-}
