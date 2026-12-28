# Does a "look at your GUI" rule make GLM-5.3 check its apps visually? (A/B, 2026-12-27)

## Setup
- Dev Odysseus with the eval vLLM (GPU sandbox, frac 0.7), effort high, thin loop.
- Tasks: A2-calc-tk (Tk calculator) and A3-web-converter (HTML page), 3 runs each per arm (`run.sh`).
- control = as is. rule = the same plus one pinned instruction memory (text in `run.sh`): screenshot only the app
  window or the page, open it with ws_view_image, and fix what looks wrong. The memory was removed afterwards
  (`/api/memory` is empty).

## Result (`report.txt`, `runs.txt`, `view-image-calls.txt`)
| arm | pass | runs that looked (ws_view_image) | median-ish time |
|---|---|---|---|
| control | 5/6 | 4/6 | 441 s mean |
| rule | 3/6 | 3/6 (2 of them failed to open the image) | 1922 s mean (one 2.6 h runaway) |

## Why the rule arm looks worse (none of it is the rule's content)
1. **`/work/work` path bug in ws_view_image.** The model passes `/work/calc_window.png` and the dev's workspace
   tool turns it into `/work/work/calc_window.png`. That happened 3 times in the rule arm (A2 r3 twice, which tripped
   the loop breaker and failed the run; A3 r2 once). The fix is already staged in `files/ws_mcp.py` (`inside()`)
   and waits for `cc promote`. The dev still runs titan's old copy.
2. **A runaway reply** (A2 r2): one tool call streamed for 2.6 h. Fixed separately by titan patch 72, see
   `../2026-12-27-runaway-cap`.
3. **`ws_write_file` without `path`** twice (A3 r3). The error message is now clearer, see the same folder.
- Control already looked at its work in 4/6 runs here, against 1/8 for the Tk app on 12-26. Run-to-run variance
  is large at n = 3.

## Verdict
- No evidence that the rule helps, so it is **not** staged.
- The ws_view_image path fix matters more: today every absolute path fails. Re-run this A/B after the promote, once
  the fix is live, if it's still interesting.

## CORRECTION (2026-12-27, later)
"Looked" in this test only means the model **called** ws_view_image. It never saw the pixels:
- the thin loop passes tool results to the model as text only (`src/titan_harness/thin.py`: `{"role": "tool",
  "content": outcome["text"]}`), so the model got the line "Image /work/... (W x H px)" and no image;
- the eval server ran GLM text-only (no vision mode).
So this A/B says nothing about visual checking. Fix and redo: BACKLOG 1.12 / 2.20.
