if ! step devchecks-odysseus; then python3 devchecks/thin_checks.py --backend odysseus; done_ devchecks-odysseus; fi
# 4. app-building set on the thin loop (6 tasks x 2), four arms; resumable per arm (appbuild.py --resume)
setting() {   # setting KEY JSON_VALUE EXPECTED_PY_REPR
  curl -sf -X POST "$ODY/api/auth/settings" -H 'Content-Type: application/json' -d "{\"$1\": $2}" >/dev/null
  got=$(curl -sf "$ODY/api/auth/settings" | python3 -c "import json,sys; print(json.load(sys.stdin).get('$1'))")
  [ "$got" = "$3" ] || { echo "setting $1 did not take ($got != $3)"; exit 1; }
}
loopkey=$(curl -sf "$ODY/api/auth/settings" | python3 -c "import json,sys; s=json.load(sys.stdin); print('titan_agent_loop' if 'titan_agent_loop' in s else 'titan_agent_backend')")
ab_arm() {    # ab_arm NAME EFFORT BUDGET NUDGE
  local name=$1 effort=$2 budget=$3 nudge=$4 f="runs/appbuild-$1.run" args=()
  step "appbuild-$name" && return 0
  setting "$loopkey" '"thin"' thin
  setting titan_round_thinking_budget "$budget" "$budget"
  setting titan_test_nudge "$nudge" "$( [ "$nudge" = true ] && echo True || echo False )"
  if [ "$effort" != default ]; then args+=(--effort "$effort"); fi
  if [ -s "$f" ]; then args+=(--resume "$(cat "$f")"); fi
  python3 -u appbuild/appbuild.py run --label "$name" "${args[@]}" | tee -a "runs/appbuild-$name.log" | \
    { while IFS= read -r line; do echo "$line"; case "$line" in "run "*) r=${line#run }; echo "${r%%:*}" > "$f";; esac; done; }
  setting titan_round_thinking_budget 0 0; setting titan_test_nudge false False
  done_ "appbuild-$name"
}
ab_arm max default 0 false
ab_arm high high 0 false
ab_arm high-budget high 256 false
ab_arm high-budget-nudge high 256 true
setting "$loopkey" '"odysseus"' odysseus
if ! step appbuild-report; then
  python3 appbuild/appbuild.py report $(for n in max high high-budget high-budget-nudge; do echo "runs/appbuild/$(cat runs/appbuild-$n.run)"; done)
  done_ appbuild-report
fi
echo "== postqueue finished ($(date '+%F %T'))"
