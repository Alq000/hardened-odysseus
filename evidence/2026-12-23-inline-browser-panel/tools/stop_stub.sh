#!/bin/sh
# stop stub_model.py inside the workbench (no ps/pkill -f there; devctl can't pass dash options)
for d in /proc/[0-9]*; do grep -q stub_model.py "$d/cmdline" 2>/dev/null && kill "${d#/proc/}" && echo "killed ${d#/proc/}"; done; true
