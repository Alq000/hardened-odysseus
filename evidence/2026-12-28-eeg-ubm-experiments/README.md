# UBM fine-tuning: protocol check + 6 changes, then confirmation on all subjects (2026-12-28)

Protocol (unchanged from phase 1): train on session 1, test on session 2; left/right hand imagery + a "rest" (do
nothing) class trained from session-1 rest time; 2 s decision windows streamed every 0.125 s; press = command
confidence >= 0.8 held 0.25 s. "pressed" = fraction of test trials that produced the CORRECT press;
"FP/min" = false presses per minute of test-session rest time (pooled over subjects; rest minutes in brackets).

## 1. What the literature reports (EEG-FM-Compass evaluation, arXiv 2612.20103, Table II, balanced accuracy)
BNCI2014_001 as 4 classes (chance 25 %), 4 s windows, mean-of-all-tokens head (= our ubm_ft head):
within-subject few-shot (30 % calibration): UBM 50.9 %, "traditional ML" 60.6 %, Conformer 57.2 %;
cross-subject (leave-one-subject-out): UBM 52.9 %, CBraMod 53.0 %, traditional ML 38.2 %.
=> UBM trailing CSP-type methods within-subject is what the paper reports too, NOT a bug of this pipeline.
The paper flags possible pretraining overlap for BNCI2014_001/004 (dataset level).

## 2. The six changes on BNCI2014_001 subjects 1-3 (subjects1-3-all-variants.md)
| variant | mean acc | pressed | FP/min |
|---|---|---|---|
| CSP+LDA | 0.725 | 0.59 | 12.7 |
| ubm_ft as before (mean head, enc lr 1e-5) | 0.669 | 0.34 | 0.0 |
| per-channel token means -> linear | 0.727 | 0.78 | 3.8 |
| attention pooling | 0.678 | 0.39 | 0.0 |
| head warmup 5 ep + layer decay 0.75, enc lr 1e-5 / 3e-5 / 1e-4 | 0.639 / 0.657 / 0.694 | 0.30 / 0.34 / 0.41 | 0 |
| 4 s windows (acc only; trials are 4 s so "pressed" can't be measured) | 0.720 | - | - |
| Euclidean alignment per session (test session: its own rest only) | 0.748 | 0.44 | 8.9 |
| **cross-subject first (other 8 subjects), then target** | **0.831** | **0.83** | **1.3** |
| cross-subject + per-channel head | 0.817 | 0.84 | 8.9 |
| per-channel head + alignment | 0.819 | 0.79 | 24.1 |
Kept: cross-subject first (plain head). Rest time on these subjects is short (0.79 min): FP/min is coarse.

## 3. Confirmation on all 9 subjects
BNCI2014_001: CSP 0.709 / 0.52 / 12.3 ; ubm_ft 0.672 / 0.39 / 3.4 ; ubm cross-subject 0.856 / 0.81 / 0.8
  per subject (xsubj - CSP): +0.06 +0.21 +0.06 +0.31 +0.33 +0.12 +0.26 -0.01 0.00 -> 7 wins, 1 tie, 1 loss
BNCI2014_004 (3 channels): CSP 0.722 / 0.23 / 3.9 ; ubm_ft 0.818 / 0.53 / 8.4 ; ubm cross-subject 0.829 / 0.53 / 10.6
  xsubj - CSP: all 9 positive (+0.01 to +0.29). 77 rest minutes: UBM's higher false-press rate at threshold 0.8 is
  real here -> its threshold/hold must be tuned (on training data) before use as a controller.
Baselines for BNCI2014_001 subjects 4-9 come from results/phase1.jsonl (same protocol, fp32/tf32 ubm_ft).

## Speed work (same runs)
- precision on BNCI2014_001 S1: fp32 0.5903 (fit 25.3 s), 2nd fp32 0.5903 (23.3 s), tf32 0.5903 (19.1 s),
  bf16 0.5833 (15.7 s). bf16 changed 1/144 trials while fp32 repeated exactly -> rule says no bf16; tf32 used.
- sliding-window test passes batched into one call (256/batch); 3 processes per GPU.
  time per finished run: GPU0 21.7 s -> 10.3 s, GPU1 12.1 s -> 8.1 s.

## Not done / caveats
- Pretraining overlap possible (see 1). Cross-subject uses the other subjects' sessions 1+2 (never the target's).
- 3-subject screen = small; only the winner was confirmed on all subjects. PhysioNet not run with cross-subject yet.
