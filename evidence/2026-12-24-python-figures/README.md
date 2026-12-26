# Patch 33: all figures of a Python cell, open, numbered, downloadable - browser check

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
Upstream showed only the first image of a tool result, in a collapsed "Screenshot" box. With patch 33 a Python cell
(`ws_run_python`) shows every figure, open, numbered, each with a download link; other tools (browser screenshots)
keep the collapsed "Screenshot" box. Unsafe image sources are dropped. Files: `static/js/chatRenderer.js`
(`toolImagesHtml`), `static/js/chat.js`, server half in `src/agent_loop.py` (passes all images); patch 33 in
`titan-browser/files/odysseus-patches.py`. Diffs: `chatRenderer.diff`, `chat.diff`, `agent_loop.STAGED.diff`.

## Tested
- Helper tests (node, `t33.mjs`): `helper_tests.txt`; clean-tree apply: `patch_apply_clean_tree.txt`.
- **Browser (12-24, patches 1-51 live in dev):** the app's own `toolImagesHtml()` rendered a `ws_run_python` result
  with two PNG figures on the dev Odysseus page: 2 images, open, titled "Figure 1"/"Figure 2", download names
  `figure-1.png`/`figure-2.png` (`01-two-figures.png`).
- `render_checks.txt`: a browser tool (`br_screenshot`) still gets the collapsed "Screenshot" box; `javascript:` and
  `data:text/html` sources produce no markup at all.

## Not verified
- A real model turn running matplotlib in the workspace (ws_run_python is titan's workspace server; needs a model
  turn - the GPU server was busy with the cache hunt).
