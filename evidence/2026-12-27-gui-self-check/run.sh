#!/bin/bash
# GUI self-check rule: A2 (Tk calculator) + A3 (web page) x 3, high effort, serial. control vs the rule as a pinned
# dev instruction (stand-in for the ws_mcp.py NOTE line, which is not live in dev). Resumable (markers, appbuild --resume).
set -euo pipefail
cd /work/evals; G=runs/guirule; mkdir -p $G
RULE="Programs with a window or a web page: once they work, look at them before you say it's done. Take a screenshot of just the app (Tk: in the same xvfb-run, after root.update(), PIL.ImageGrab.grab(bbox=(x, y, x+w, y+h)) from root.winfo_rootx(), winfo_rooty(), winfo_width(), winfo_height(); a web page: a headless-browser screenshot), open it with ws_view_image, and fix anything that looks wrong."
arm() {  # name
  local name=$1
  [ -f $G/$name.done ] && return 0
  local prev; prev=$(ls -td runs/appbuild/*-gui-$name 2>/dev/null | head -1 || true)
  if [ -n "$prev" ]; then python3 -u appbuild/appbuild.py run --label "gui-$name" --effort high --only A2-calc-tk,A3-web-converter --repeats 3 --resume "$(basename "$prev")"
  else python3 -u appbuild/appbuild.py run --label "gui-$name" --effort high --only A2-calc-tk,A3-web-converter --repeats 3; fi
  ls -td runs/appbuild/*-gui-$name | head -1 | xargs basename > $G/$name.run; touch $G/$name.done
}
mem() {  # add|del
  python3 - "$1" "$RULE" <<'PY'
import sys; sys.path.insert(0, "harness"); import run as H
act, text = sys.argv[1], sys.argv[2]; hdr = {"x-odysseus-instructions": "1"}
items = (H.request(H.ODY, "GET", "/api/memory", headers=hdr)[1] or {}).get("memory", [])
for m in items:
    if m.get("text") == text: H.request(H.ODY, "DELETE", f"/api/memory/{m['id']}", headers=hdr)
if act == "add":
    H.request(H.ODY, "POST", "/api/memory/add", js={"text": text, "category": "instruction"}, headers=hdr)
    items = (H.request(H.ODY, "GET", "/api/memory", headers=hdr)[1] or {}).get("memory", [])
    mid = [m["id"] for m in items if m.get("text") == text][0]
    H.request(H.ODY, "POST", f"/api/memory/{mid}/pin", form={"pinned": "true"}, headers=hdr)
print(act, "->", [(m["id"], m.get("pinned")) for m in (H.request(H.ODY, "GET", "/api/memory", headers=hdr)[1] or {}).get("memory", [])])
PY
}
mem del
arm control
trap 'mem del' EXIT
mem add
arm rule
mem del
python3 appbuild/appbuild.py report runs/appbuild/$(cat $G/control.run) runs/appbuild/$(cat $G/rule.run)
