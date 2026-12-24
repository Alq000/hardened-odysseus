#!/bin/sh
# glm53 for one cache-hunt arm: KEY=VALUE overrides (profile vars) then the normal eval server script.
# usage (in the GPU workbench): sh serve_arm.sh [KEY=VALUE ...]
for kv in "$@"; do export "$kv"; echo "[serve_arm] $kv"; done
exec sh /work/evals/servers/glm53.sh
