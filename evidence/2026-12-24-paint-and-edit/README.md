# Paint & edit: mask inpainting for pictures in the chat (feature C)

## What you get
- **Opening it:** a "Paint & edit" button on pictures in the chat (titan's pictures and attached photos). It opens a full-screen painter:
  - brush and eraser (mouse, pen or touch);
  - size slider, undo (30 steps), clear;
  - a box for what should happen there.
- **"Attach to message":**
  - attaches `titan-edit-<id>-picture.png` and `titan-edit-<id>-mask.png`, both at the picture's full resolution (mask: white = may change);
  - prefills "Edit /work/uploads/…-picture.png with ws_edit_picture, changing only the part inside the mask /work/uploads/…-mask.png: <your text>".
  - Nothing is sent until you press send.
- **The hand-off:** Odysseus (patch 45) gives those two files to the chat's workspace instead of the model, the same way as patch 27's videos. titan's workspace server checks them and puts them in `/work/uploads/`. The model calls `ws_edit_picture(picture, instruction, mask)`, and titan's gate asks before anything renders.
- **Rendering:** h3vid runs Qwen-Image-2.1's edit as before, then `masked_edit_graph` pastes the result over the original **only inside the mask**. The mask grows by 8 px and gets a 12 px soft edge, so nothing outside the painted area can change.

## Why this way
- No new network endpoint on titan: the files travel through Odysseus's existing, logged-in upload path.
- The mask path gets the same workspace checks as the picture (`host_file` in ws_mcp, `source_path` in h3vid).
- The inbox accepts only the exact name `titan-edit-<id>.png`, PNG signature, ≤ 64 MiB. Everything else is deleted.

## Tests (all run here)
- `titan-browser/tests/test_masked_edit.py`: **16 passed**.
  - Tool: mask → job + approval text. Bad masks (missing, `..`, outside `/work`, not a picture) are refused before asking.
  - Inbox: right files land; wrong names, fake PNGs and traversal names are deleted; videos still work.
  - Graph: the normal edit is unchanged, the composite is wired original ← edit through the mask, every link resolves, and node input names match ComfyUI v0.47.3 (the pinned commit; checked by reading its source).
  - Feather limits follow ComfyUI's (blur radius ≤ 31, sigma ≤ 10).
- `e2e45.txt`: the real Odysseus `build_user_content` (patched tree) gets picture + mask + an ordinary photo.
  - The model gets 2 hand-off lines and only the ordinary photo inline.
  - titan's real `take_uploads` then puts both files in the chat's `/work/uploads/` and empties the inbox.
- `tests_document_processor.txt`: 163 passed, 1 failed. The failure is old and unrelated (patch 30 changed the Outlook message an upstream test still checks; backlog 1.12). It fails the same way without patch 45.
- All titan-browser tests: 63 passed + 1 environment failure (no matplotlib in this sandbox; fails on the old ws_mcp too).

## Not yet verified
- **The painter in a browser.** bar.js section 6 is live in dev, but the screenshot / click-through waits until the benchmark is done: no browser load during an eval.
- **A real render.** It needs the GPUs with the h3img workbench (ComfyUI + Qwen-Image), after the benchmark: a known picture, a painted mask, and a pixel diff showing changes only inside the mask.
- **On titan:** ws_mcp.py, h3vid.py, h3img_client.py and the h3img CLI run only after `cc promote`.

## Files changed
- titan-browser: `files/bar.js` (section 6), `files/ws_mcp.py` (mask argument, inbox pictures), `files/h3vid.py` (masked picedit), `files/h3img_client.py` (`masked_edit_graph`), `files/h3img` (`vrun picedit IMAGE "…" [MASK]`), `tests/test_masked_edit.py`.
- Odysseus: patch 45 in `odysseus-patches.py` (`src/document_processor.py`).
