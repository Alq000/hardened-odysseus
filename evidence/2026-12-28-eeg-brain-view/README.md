# EEG 3D brain view - first version (2026-12-28)

Standalone page (/work/eeg/web/brain.html) + exporter (/work/eeg/brain/export_activity.py). Everything local:
three.js r188 vendored from its GitHub tag (MIT, sha256 in web/vendor/SOURCE.txt), no CDN.

## What it shows
- Rotating 3D cortex, colour = activity per source vertex; drag to orbit, Rotate toggles spin.
- Views: **Raw power** (log10 band power, inferno map) and **Change from rest** (dB vs a rest baseline, blue-white-red).
- Band picker (theta 4-8, alpha 8-13, beta 13-30; any list via --bands).
- Timeline with event markers; red ticks + a banner for frames flagged as **muscle** (blink / jaw clench) so they are
  not read as brain activity.
- REPLAY / LIVE badge always visible; synthetic data is labelled DEMO.

## Status
- demo-power-t15.png / demo-change-t15.png: the page running on SYNTHETIC data with a PLACEHOLDER ellipsoid head
  (the real head model download is pending). These only prove the page works; they are not brain data.
- Real recording: OpenNeuro ds005540 (EmoEEG-MC, CC0) sub-10 run-01, fear video trial "fear5" at 1040.1 s
  (trial identity inferred from the dataset's published per-subject order; the trigger channel is noisy).
  Sensor-level check of that trial (video 45-130 s vs 5-38 s before, dB): theta frontal -4.3 / occipital -3.2,
  alpha frontal -2.5 / occipital -1.6, beta ~0. ONE person, ONE trial: no claim about fear in general.
- Waiting for: MNE fsaverage (files.osf.io) for the source model -> then the real fear render replaces the demo.
