# EEG brain panel: rebuilt to the spec plus refinements (2026-12-28)

## Round 3: BrainViz look (after the user sent the BrainViz reference figure). CURRENT
Shots 1-6 below are the previous (streak) version and are kept for comparison. The current look:
| file | shows |
|---|---|
| 9-bands-grid.png | Theta / Alpha / Beta / Gamma, top view: same layout as the reference figure |
| 10-all-fair.png | "All": each spot in its strongest band's colour (here beta + gamma at the right temple, during a blink exclusion) |

What changed:
- Activity is now a dense volumetric cloud of fine curly fibres: 20k anchors x 3 fibres = 60k fibres x 6 segments, ONE
  instanced draw. Each fibre's shape is a random walk generated in the vertex shader from its own fixed seed, drifting
  inward so the cloud stays inside the brain. Quiet regions are empty. As power rises more fibres appear (in a fixed
  noise order, so nothing flickers) and they lengthen. Additive pile-up plus a slight white mix makes hot cores white.
- One colour per spot: single-band buttons show that band only. "All" shows each spot's strongest band (before, every
  particle had a fixed band, which gave four-colour confetti everywhere). Threshold in "All" = t^(1/2): the max of 4
  bands clears t far more often than one band does (with t it flooded the whole brain, with t^(1/4) it was too sparse).
- Colours as in BrainViz: theta cyan, alpha lavender, beta pink, gamma salmon. Neutral dark-grey background, soft
  low-contrast grey shell, top view (front of the head at the top). Default threshold 0.5.
- Per-frame JS work: 1.3 ms (interpolation per anchor, 2 floats per fibre uploaded). The shader cost on a real iGPU is
  unmeasured here (no GPU browser in the sandbox: SwiftShader on CPU renders at ~1 fps). Check with `?fps=1`.
- Caveat: the strong beta/gamma at the temples in this recording is very likely muscle (temporalis/jaw EMG), not
  brain. Blink and jaw-clench windows are detected and excluded, but steady muscle tone isn't.
- Source: BrainViz docs (bands are split per sensor, colour-coded, placed spatially by sensor; intensity and
  threshold controls; top/side views) plus the reference figure. The gitbook docs page itself is blocked by the proxy.


Open it: start the service, then go to http://127.0.0.1:8766/panel/ (add `?fps=1` for an fps readout, `?still` to stop
auto-rotate, `?transparent=1` to put it over a dark page).

    cd /work/eeg && .venv/bin/python -I service/brainfeed.py \
      --replay /models-cc/eeg/ds005540/sub-10/eeg/sub-10_task-emotion_run-01_eeg.edf --start 1000

Data: OpenNeuro ds005540, subject 10, emotion task (CC0), 64 channels at 600 Hz, replayed in real time from 1000 s in.

## Screenshots (headless Chromium, 1400x900)
| file | shows |
|---|---|
| 1-raw.png | first render. Problems: the hindbrain was 4 separate ellipsoids with visible seams, electrode balls too big, badge spacing |
| 2-raw-fixed.png | after the fixes: hindbrain is one smooth surface, smaller dots. A dark speckled fringe remained around the outline |
| 3-raw-a/b.png | fringe fixed, wider normalisation: streaks over the whole cortex, coloured by band |
| 4-alpha-only.png | Alpha band only (faint: alpha is low across most of the scalp at that moment) |
| 5-change-from-rest.png | change from a 10 s baseline: blue = drop, red = rise |
| 6-muscle-excluded.png | blink detected: "Muscle artefact (blink) · window excluded" shows and the streaks dim to 35% |

Every shot shows: an amber REPLAY · recorded badge with the file name; "contact: unknown (a recording has no impedance
data)" in dashed italic; grey electrode dots (never green when contact is unknown); "No detector loaded"; the line
saying the values are interpolated from scalp sensors.

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed this round
- Hindbrain: now ONE surface, a smooth union of the cerebellum, vermis and brainstem shapes (7,150 vertices). Before
  it was 4 overlapping ellipsoids whose seams showed through the translucent shell.
- Mesh: lh 25,001 + rh 25,001 + hindbrain 7,150 = 57,152 vertices (the spec asks for 40-60k). AO is baked into the
  vertex colours.
- Streak shader fix: invisible streaks wrote alpha = 1, which on the transparent canvas made black specks around the
  brain. The output alpha is now the streak's intensity.
- Electrode dots: radius halved.
- Raw-mode normalisation: per band, running 10th-95th percentile (was 5th-98th, which let one loud channel flatten
  everything else). Default threshold lowered from 0.3 to 0.2.
- `?fps=1` readout (fps + JS update ms) so the 60 fps target can be checked on a real GPU.

Files: eeg/panel/build_assets.py (hindbrain), eeg/web/panel/{panel.js, panel.css, index.html},
eeg/web/panel/assets/* (rebuilt).

## Tests (tests.txt)
- tests/test_brainfeed.py: 4/4 pass (no flags on quiet signal, blink, jaw, flat-channel contact, alpha argmax at O1).
- WebSocket with a foreign Origin: 403. Path traversal: 404. Listens on 127.0.0.1:8766 only.
- Frames carry band powers and flags only, never raw samples (checked earlier; the code path is unchanged).

## Performance: partly verified
- JS cost of the per-frame update (20k streaks: IDW + gradient, written in place into one BufferGeometry):
  **0.72-0.98 ms per frame**, out of the 16.7 ms a 60 fps frame allows (perf.txt and the readout in the shots).
- Rendering here ran at 6-7 fps, but this sandbox has no GPU: Chromium falls back to SwiftShader (CPU-emulated) on a
  box at load 22. **60 fps on an integrated GPU is NOT verified.** Open `?fps=1` on a real machine to check.

## Not verified
- Pop-out in Firefox: Firefox isn't in the sandbox (the pop-out uses a plain `window.open` popup).
- How it looks on a real GPU with MSAA. Lines are 1 px wide in WebGL on every platform, which is what the spec wants
  ("hard thin line segments").
