#!/bin/bash
# Run cache-hunt arms one after another, interrupt-safe: an arm with out/ARM/summary.json is skipped; an arm with
# state.json but no summary is resumed (repro.py continues) without restarting the server.
#   bash cachebug/arms.sh "NAME HOURS KEY=VAL ..." "NAME HOURS KEY=VAL ..." ...
set -uo pipefail
cd /work/evals
for spec in "$@"; do
  read -r name hours overrides <<<"$spec"
  out=cachebug/out/$name
  if [ -f "$out/summary.json" ]; then echo "== $name done already: $(python3 -c "import json;print(json.load(open('$out/summary.json'))['verdict'])")"; continue; fi
  if [ ! -f "$out/state.json" ]; then
    echo "== $name: restart with VLLM_SERVER_DEV_MODE=1 $overrides ($(date +%T))"
    # shellcheck disable=SC2086
    bash cachebug/restart.sh "glm53-$name" VLLM_SERVER_DEV_MODE=1 $overrides || { echo "$name: server did not start"; mkdir -p "$out"; echo "{\"arm\":\"$name\",\"verdict\":\"server did not start\"}" > "$out/summary.json"; continue; }
  fi
  curl -s -X POST -d "{\"tag\":\"cachebug/$name\"}" http://gpu:8000/__eval/tag >/dev/null
  python3 -u cachebug/repro.py "$name" --hours "$hours" --max-tokens 256 --check-min 5 --note "$overrides" 2>&1 | tee -a "cachebug/$name.log"
done
