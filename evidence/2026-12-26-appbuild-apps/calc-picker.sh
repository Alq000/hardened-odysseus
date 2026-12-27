#!/usr/bin/env bash
# Pick any of the 8 Tk calculators GLM built in the 12-26 effort test and open it in its own window.
# Several can be open at once, to compare them side by side. Each runs in a throwaway container from the workspace
# image it was built in (localhost/ws-base:1): no network, no capabilities, app folder read-only, only your display.
# Run on titan in your desktop session:  bash ~/cc/work/evidence/2026-12-26-appbuild-apps/calc-picker.sh
set -u
A=$(cd "$(dirname "$0")" && pwd)
XA=${XAUTHORITY:-$HOME/.Xauthority}
[ -n "${DISPLAY:-}" ] || { echo "DISPLAY is not set: run this in a terminal of your desktop session"; exit 1; }
podman image exists localhost/ws-base:1 || { echo "localhost/ws-base:1 not found on this machine"; exit 1; }
XARGS=(); [ -f "$XA" ] && XARGS=(-v "$XA:/tmp/xa:ro" -e XAUTHORITY=/tmp/xa)

RUNS=(max/A2-calc-tk.r1 max/A2-calc-tk.r2 high/A2-calc-tk.r1 high/A2-calc-tk.r2
      high-budget/A2-calc-tk.r1 high-budget/A2-calc-tk.r2 high-budget-nudge/A2-calc-tk.r1 high-budget-nudge/A2-calc-tk.r2)
NOTE=("max effort, run 1 - the only run that screenshotted and looked at its own window" "max effort, run 2"
      "high, run 1" "high, run 2" "high + thinking cap, run 1" "high + thinking cap, run 2"
      "high + cap + test nudge, run 1" "high + cap + test nudge, run 2")

open_calc() {   # open_calc INDEX
  local r=${RUNS[$1]} name="calcview-$(( $1 + 1 ))"
  if podman container exists "$name"; then echo "  #$(( $1 + 1 )) is already open"; return; fi
  podman run -d --rm --name "$name" --network none --cap-drop ALL --security-opt no-new-privileges --userns keep-id \
    -e DISPLAY -v /tmp/.X11-unix:/tmp/.X11-unix:ro "${XARGS[@]}" -v "$A":/apps:ro \
    localhost/ws-base:1 python3 "/apps/$r/calc_gui.py" >/dev/null \
    && echo "  opened #$(( $1 + 1 )): ${NOTE[$1]}" || echo "  #$(( $1 + 1 )) failed to start"
  sleep 1
  podman container exists "$name" || echo "  #$(( $1 + 1 )) exited at once - try: xhost +si:localuser:$USER"
}
close_all() { podman ps -q --filter name='^calcview-' | xargs -r podman stop -t 1 >/dev/null; echo "  closed all"; }
trap close_all EXIT

while :; do
  echo
  for i in "${!RUNS[@]}"; do
    s=" "; podman container exists "calcview-$(( i + 1 ))" && s="*"
    printf ' %s %d  %s\n' "$s" $(( i + 1 )) "${NOTE[$i]}"
  done
  echo "   (* = open)   number = open it,  c = close all,  q = quit (closes all)"
  read -rp "> " x || break
  case $x in
    [1-8]) open_calc $(( x - 1 )) ;;
    c) close_all ;;
    q) break ;;
    *) echo "  ?" ;;
  esac
done
