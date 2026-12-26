#!/bin/bash
# Harness race (Phase 2): one full eval run per agent backend on the current model, interrupt-safe.
#   bash /work/evals/race.sh MODEL REPEATS BACKEND...      e.g.  bash race.sh glm53 2 odysseus thin openai_agents pydantic_ai
# Each arm: set Odysseus's setting titan_agent_backend (patch 50), check it took, then run the eval through
# resumable.sh (rerunning this command continues where it stopped). Arm "v3" = Odysseus's own loop with the eval
# endpoint's tool-schema mode set to compact (its "clean v3" runtime; harness/toolmode.py), reset afterwards. At the end: report.py race mode (every arm vs the first,
# paired 95% CIs) -> runs/race-<first>-<n>arms.md.
set -euo pipefail
cd /work/evals
model=$1 reps=$2; shift 2
ODY=http://dev:7101
for be in "$@"; do
  name="race-$model-$be"
  setb=$be; [ "$be" = v3 ] && setb=odysseus
  curl -sf -X POST "$ODY/api/auth/settings" -H 'Content-Type: application/json' -d "{\"titan_agent_backend\": \"$setb\"}" >/dev/null
  got=$(curl -sf "$ODY/api/auth/settings" | python3 -c "import json,sys; print(json.load(sys.stdin).get('titan_agent_backend'))")
  [ "$got" = "$setb" ] || { echo "backend setting did not take ($got != $setb): is patch 50 live?"; exit 1; }
  if [ "$be" = v3 ]; then python3 harness/toolmode.py compact; else python3 harness/toolmode.py default; fi
  echo "== arm $be ($(date +%T))"
  bash resumable.sh "$name" --model "$model" --label "race-$be" --repeats "$reps" --canary-every 5
done
python3 harness/toolmode.py default
curl -sf -X POST "$ODY/api/auth/settings" -H 'Content-Type: application/json' -d '{"titan_agent_backend": "odysseus"}' >/dev/null
runs=(); for be in "$@"; do runs+=("runs/$(cat "runs/resumable-race-$model-$be.run")"); done
echo "race done; paired report vs the first arm:"
python3 harness/report.py "${runs[@]}"
