# Model loading: approximate countdown (2026-12-28)

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
When a local model loads (switch in the chat bar, or a stopped model starting again when you type), the chat bar shows
**"GLM-5.3 loading · about 54s left"** with a thin progress bar, ticking every second.
- The estimate covers the **whole switch** (stopping the old model + starting the new one), so it runs down once
  instead of restarting at the handover.
- Estimate = median of this machine's last 5 real starts (and, new, the last stop times). Before there is any history:
  first estimates from our measurements (GLM-5.3 160 s, Qwen4 75 s, stop 15 s).
- When the estimate runs out: **"almost ready…"**; well past it (more than max(20 s, half the estimate)):
  **"0:44 · slower than usual"** (elapsed first, so a crowded bar never cuts the time) - never a frozen 0s.
- Crowded bar: the model name gets cut first, the time never does. Narrow screens show only the time (before, the
  whole status was hidden there). Hover: the total estimate.

Files: titan-browser/files/model_switch.py (switch_eta_s / switch_elapsed_s in /state, default estimates, stop
times remembered) and patch 74 in titan-browser/files/odysseus-patches.py (static/js/titanModelSwitch.js).
model_switch.py runs on titan only -> live after `cc promote`.

## Tests (all passed)
- test_model_switch.py + test_auto_idle.py: **20 passed** (tests.txt), incl. new test_countdown_estimates: first
  estimates without history (160/75), the 202 reply already carries the countdown, stop+start total (15+75 = 90)
  while stopping, measured times afterwards, stop time remembered, nothing left over when idle.
- Patch set applies to a clean tree; the generated titanModelSwitch.js is identical to the dev tree (clean-tree-apply.txt).
- Full titan-browser suite NOT rerun yet (a GPU speed benchmark was running; only the switcher tests were run).

## In the browser (dev Odysseus + the real switcher in simulated mode behind test-front-proxy.py)
Simulated GLM start 60 s + 2 s stop; Qwen4 45 s.
- 1-stopping(-bar).png: "GLM-5.3 switching · about 1:02 left" (whole switch)
- 2-loading(-bar).png: "about 54s left" at 10 s; 3-loading-later.png: "about 29s left" at 35 s; 4-ready.png
- Overrun (proxy reports the estimate x0.4 = 19 s for a 47 s start, TEST ONLY): text over time
  16s/12s/8s/4s left -> "almost ready…" (20-36 s) -> "39s · slower than usual" (40-44 s; first run wording, then reordered: "44s · slower than usual" in 6-longer-than-usual-bar.png) -> ready.
  5-almost-ready-bar.png, 6-longer-than-usual-bar.png.
Diffs: model_switch.diff, titanModelSwitch.js.diff.
