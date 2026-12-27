# The 48 apps from the 12-26 effort test, rebuilt so you can try them

Each folder `<arm>/<task>.r<N>/` holds the app file exactly as the model left it, rebuilt from the run's logged tool
calls (`/work/evals/tools/extract_apps.py`: replays every write/edit, and re-runs the few bash/python calls that
patched the app). `info.json` = the live grading, and for the CLI apps a re-grade of the rebuilt file.
Check that the rebuild is faithful: 31/32 CLI apps give exactly the live grader's checks; the one difference is
high/A4-todo-cli.r2, the app the model put in a subfolder, which the live grader never found (rebuilt: all 6 checks pass).

These are model-written programs: run them in a throwaway container, not directly on titan. On titan the folder is
`~/cc/work/evidence/2026-12-26-appbuild-apps`.

## CLI apps (calc.py, todo.py, tictactoe.py)
One container per try: no network, app folder read-only, deleted on exit. `localhost/ws-base:1` is the workspace image
the apps were built in (Python 3.14 + tkinter + xvfb), so they behave as they did for the model.

    A=~/cc/work/evidence/2026-12-26-appbuild-apps
    podman run --rm -it --network none --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp \
      -v "$A":/apps:ro localhost/ws-base:1 python3 /apps/high-budget/A1-calc-cli.r1/calc.py

Type expressions, e.g. `2+3*4`, `(1+2)/4`, `1/0`, `abc`; an empty line quits. Swap the path for any other run.
The to-do app writes todo.json next to itself, so copy it to /tmp first:

    podman run --rm -it --network none --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp \
      -v "$A":/apps:ro localhost/ws-base:1 sh -c 'cp /apps/high/A4-todo-cli.r1/todo.py /tmp && cd /tmp && exec bash'
    # then: python3 todo.py add "Buy milk"; python3 todo.py list; python3 todo.py done 1; python3 todo.py remove 1

Tic-tac-toe: `... localhost/ws-base:1 python3 /apps/max/A5-tictactoe.r1/tictactoe.py`.

## Web converters (converter.html)
Single files, all CSS/JS inline, no external resources (the grader checks that). Open one in Firefox, e.g.
`~/cc/work/evidence/2026-12-26-appbuild-apps/high/A3-web-converter.r1/converter.html`.

## Tk calculators (calc_gui.py)
Easiest: `bash ~/cc/work/evidence/2026-12-26-appbuild-apps/calc-picker.sh` - a menu to open any of the 8 (several at
once to compare), close them, quit (closes all). Or one by one:

On your desktop (X11 or XWayland), from the workspace image (it has tkinter), no network:

    A=~/cc/work/evidence/2026-12-26-appbuild-apps; XA=${XAUTHORITY:-$HOME/.Xauthority}
    podman run --rm --network none --cap-drop ALL --security-opt no-new-privileges --userns keep-id \
      -e DISPLAY -v /tmp/.X11-unix:/tmp/.X11-unix:ro $( [ -f "$XA" ] && echo "-v $XA:/tmp/xa:ro -e XAUTHORITY=/tmp/xa" ) \
      -v "$A":/apps:ro localhost/ws-base:1 python3 /apps/high-budget/A2-calc-tk.r1/calc_gui.py

Close the window to end it. The 8 calculators: <arm>/A2-calc-tk.r1 and .r2 for arms max, high, high-budget,
high-budget-nudge. (A window on your X server can read keystrokes sent to other X windows; fine for code you trust.)

## Watch how each app was made
Every run is a chat in the dev Odysseus named `appbuild <run> <task>`: open it at http://127.0.0.2:7101 to see the
model's messages, its test commands and outputs, and the screenshots it took of its own work (ws_view_image).

## Index
| arm | run | file | live grading | rebuilt re-grade |
|---|---|---|---|---|
| max | A1-calc-cli.r1 | calc.py | FAIL | pass |
| max | A1-calc-cli.r2 | calc.py | pass | pass |
| max | A2-calc-tk.r1 | calc_gui.py | pass | not yet (GUI/web) |
| max | A2-calc-tk.r2 | calc_gui.py | pass | not yet (GUI/web) |
| max | A3-web-converter.r1 | converter.html | pass | not yet (GUI/web) |
| max | A3-web-converter.r2 | converter.html | pass | not yet (GUI/web) |
| max | A4-todo-cli.r1 | todo.py | pass | pass |
| max | A4-todo-cli.r2 | todo.py | pass | pass |
| max | A5-tictactoe.r1 | tictactoe.py | pass | pass |
| max | A5-tictactoe.r2 | tictactoe.py | pass | pass |
| max | A6-calc-followup.r1 | calc.py | pass | pass |
| max | A6-calc-followup.r2 | calc.py | pass | pass |
| high | A1-calc-cli.r1 | calc.py | pass | pass |
| high | A1-calc-cli.r2 | calc.py | FAIL | pass |
| high | A2-calc-tk.r1 | calc_gui.py | pass | not yet (GUI/web) |
| high | A2-calc-tk.r2 | calc_gui.py | pass | not yet (GUI/web) |
| high | A3-web-converter.r1 | converter.html | pass | not yet (GUI/web) |
| high | A3-web-converter.r2 | converter.html | pass | not yet (GUI/web) |
| high | A4-todo-cli.r1 | todo.py | pass | pass |
| high | A4-todo-cli.r2 | todo.py | FAIL | pass |
| high | A5-tictactoe.r1 | tictactoe.py | pass | pass |
| high | A5-tictactoe.r2 | tictactoe.py | pass | pass |
| high | A6-calc-followup.r1 | calc.py | pass | pass |
| high | A6-calc-followup.r2 | calc.py | pass | pass |
| high-budget | A1-calc-cli.r1 | calc.py | FAIL | pass |
| high-budget | A1-calc-cli.r2 | calc.py | pass | pass |
| high-budget | A2-calc-tk.r1 | calc_gui.py | pass | not yet (GUI/web) |
| high-budget | A2-calc-tk.r2 | calc_gui.py | pass | not yet (GUI/web) |
| high-budget | A3-web-converter.r1 | converter.html | pass | not yet (GUI/web) |
| high-budget | A3-web-converter.r2 | converter.html | pass | not yet (GUI/web) |
| high-budget | A4-todo-cli.r1 | todo.py | pass | pass |
| high-budget | A4-todo-cli.r2 | todo.py | pass | pass |
| high-budget | A5-tictactoe.r1 | tictactoe.py | pass | pass |
| high-budget | A5-tictactoe.r2 | tictactoe.py | pass | pass |
| high-budget | A6-calc-followup.r1 | calc.py | pass | pass |
| high-budget | A6-calc-followup.r2 | calc.py | pass | pass |
| high-budget-nudge | A1-calc-cli.r1 | calc.py | FAIL | pass |
| high-budget-nudge | A1-calc-cli.r2 | calc.py | FAIL | pass |
| high-budget-nudge | A2-calc-tk.r1 | calc_gui.py | pass | not yet (GUI/web) |
| high-budget-nudge | A2-calc-tk.r2 | calc_gui.py | pass | not yet (GUI/web) |
| high-budget-nudge | A3-web-converter.r1 | converter.html | pass | not yet (GUI/web) |
| high-budget-nudge | A3-web-converter.r2 | converter.html | pass | not yet (GUI/web) |
| high-budget-nudge | A4-todo-cli.r1 | todo.py | pass | pass |
| high-budget-nudge | A4-todo-cli.r2 | todo.py | pass | pass |
| high-budget-nudge | A5-tictactoe.r1 | tictactoe.py | pass | pass |
| high-budget-nudge | A5-tictactoe.r2 | tictactoe.py | pass | pass |
| high-budget-nudge | A6-calc-followup.r1 | calc.py | pass | pass |
| high-budget-nudge | A6-calc-followup.r2 | calc.py | pass | pass |