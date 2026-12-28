# Video character replacement: halo fix in the compositing step (2026-12-28)

## Cause (found with a ground-truth bench, no guessing)
`h3vid_tool.py composite` blended the render over the clean plate as `out = gen*a + plate*(1-a)`. Two flaws:
1. **Double-mixed edges.** At a partial matte (hair, fur, motion blur), a rendered pixel already IS a mix:
   `gen = a*F + (1-a)*B_render`. Blending it with `a` again leaves `a(1-a)*(B_render - F)`: a fringe of the render's
   background around the character, worst exactly where MatAnyone 2 gives soft alpha. That is the halo.
2. **Background drift.** The render model redraws the whole background a few levels lighter or tinted. Wherever
   the blend keeps render pixels near the character, this shows as a lighter patch, and the drift alone exceeds the
   "changed" threshold (14), which widens that patch.

## Fix (h3vid_tool.py only, ~50 lines, numpy/cv2, no new dependencies or models)
- `unmix_foreground`: Blur-Fusion foreground colour estimation (Forte & Pitie, ICIP 2021); then
  `out = a*F + (1-a)*plate`.
- `colour_drift`: a smooth `plate - render` correction, measured only far from the person (robust: median, large
  differences left out). It is applied to the render's redrawn background, NOT to the character's own pixels
  (SCAIL-2's relight LoRA lights the character on purpose). A first version that also shifted the character was
  rejected: the character's own pixels moved by 4-13 levels; see bench-output.txt.
- Spec switches `match` and `unmix` (both default true). Both false = the old blend.

## Bench (`halo_bench.py`, CPU, deterministic)
A synthetic shot where the right answer is known: a fur-edged character with partial-alpha strands, rendered over
a redrawn background (drift 6 or 20 levels), with a perfect clean plate. Each case runs the real `cmd_composite`.
Metric: halo% = share of edge + ring pixels more than 8 levels off (visible). Seed 1 / 2 / 3:

| case | before | after |
|---|---|---|
| drift 6, perfect matte | 18.8 / 17.5 / 18.9 | **2.3 / 1.9 / 2.8** |
| drift 6, realistic matte (1 px wide, soft, strands faded) | 13.1 / 11.9 / 13.3 | **9.3 / 8.3 / 9.8** |
| drift 6, no matte (matting failed / off) | 0.44 / 0.48 / 0.56 | 0.42 / 0.49 / 0.55 (same) |
| drift 20, perfect matte | 30.9 / 24.7 / 28.9 | **2.8 / 2.4 / 3.4** |
| drift 20, realistic matte | 22.2 / 16.1 / 20.7 | **10.4 / 9.4 / 10.8** |
| drift 20, no matte | 24.9 / 20.4 / 22.8 | **3.5 / 3.2 / 3.4** |

The character's own pixels ("inner") stay within 0.02 levels of the render in every case. Ablations (seed 1):
- unmix alone fixes the edges but not the drift ring (drift 20: 14.7 %);
- match alone fixes the ring but not the edges (18.8 %).

So both parts are needed. Cost: +0.55 s per 1920x1080 frame on CPU (unmix 312 ms, drift 243 ms, n=5), about
+2 min for a 10 s clip.

Images:
- `halo-before-after-drift20.png`: zoomed crops: truth | before | error x8 | after | error x8, one row per
  matte case;
- `full-frame-before-after.png`: whole frame, before | after.

## Tests
- New `tests/test_composite_halo.py` (3 tests): passes on the new code. Against the old code it FAILS
  (halo 30.7 % > 5, ring 2.96 > 1), so it really catches the halo.
- Full titan-browser suite: 226 passed, 1 skipped (`tests.txt`).

## Not verified yet (needs the GPUs + the h3img workbench)
- A real SCAIL-2 replacement clip before/after. The bench models the two mechanisms above; it doesn't prove there
  is no third halo source in real renders (e.g. the clean plate leaving a ghost of the original person, or
  MatAnyone 2 on a non-human character). Planned: reblend (`h3img vrun reblend`, no re-render) of a real job
  with both switches off vs on.
- h3vid_tool.py runs on titan only: live after your review + `cc promote`.

## Files changed
- titan-browser/files/h3vid_tool.py (`h3vid_tool.diff`)
- titan-browser/tests/test_composite_halo.py, tests/halo_bench.py (new; copies here)
- evals/video/halo_bench.py (the bench)
