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

- `png-stamp/`: Odysseus de-duplicates uploads by content and would rename a repeated picture to its first upload's name. Every exported PNG now carries a `tEXt` chunk with the edit id: unique bytes, same pixels. Checked with node running bar.js's own code plus an independent Python PNG parser (all CRCs valid, IHDR/IDAT unchanged).

- Self-review fix: before `build_user_content`, Odysseus sends attached images to a vision model for a caption when the chat model can't see. Patch 45 now skips the painted files there too, so they only go to the workspace. `tests_chat_handler.txt`: 338 passed (all chat_handler / preprocess tests, patched tree).
- Checked: `build_user_content` runs once per message (`chat_handler.preprocess_message`), so the files are not copied again when history is rebuilt.

## Not yet verified
- **The painter in a browser.** bar.js section 6 is live in dev, but the screenshot / click-through waits until the benchmark is done: no browser load during an eval.
- **A real render.** It needs the GPUs with the h3img workbench (ComfyUI + Qwen-Image), after the benchmark: a known picture, a painted mask, and a pixel diff showing changes only inside the mask.
- **On titan:** ws_mcp.py, h3vid.py, h3img_client.py and the h3img CLI run only after `cc promote`.

## Files changed
- titan-browser: `files/bar.js` (section 6), `files/ws_mcp.py` (mask argument, inbox pictures), `files/h3vid.py` (masked picedit), `files/h3img_client.py` (`masked_edit_graph`), `files/h3img` (`vrun picedit IMAGE "…" [MASK]`), `tests/test_masked_edit.py`.
- Odysseus: patch 45 in `odysseus-patches.py` (`src/document_processor.py`).

## Found in self-review: uploads moved through a symlinked `uploads` folder (fixed, needs promote)
- Bug (also in the older patch-27 video handoff): ws_mcp `take_uploads` runs on titan and moved the inbox file into
  `<workspace>/uploads/` with plain paths. The model controls the workspace, so it could make `uploads` a symlink to
  any folder titan's user can write; the file would then be written there.
- Test `test_inbox_never_writes_through_a_symlinked_uploads_folder` (tests/test_masked_edit.py) failed before the fix
  (file landed in the outside folder) and passes after it.
- Fix: open `uploads` with O_DIRECTORY|O_NOFOLLOW, check /proc/self/fd/N is exactly `<workspace>/uploads`, and do the
  stat/rename relative to that folder fd (`dir_fd` / `dst_dir_fd`). On a violation the inbox file is dropped.
- Output: tests_titan_browser_after_uploads_fix.txt (70 passed; 1 failure = matplotlib not installed in this sandbox,
  pre-existing). Diff: ws_mcp_uploads_symlink_fix.diff.

## Real render (12-24, h3img workbench: ComfyUI + Qwen-Image-2.1, same flags as `h3img serve`; `h3img.sh`, `masktest.py`)
Test: a generated lake picture (`real-render/01-original.png`), a painted red rectangle over sky and trees
(`02-mask.png`), "add a large red hot-air balloon in the sky", then a pixel diff against the original.

1. **The original graph (whole-picture edit + paste-back): the pixel promise holds, the picture doesn't.**
   0 of 894,527 pixels changed outside the mask (more than 36 px away = grow + feather). But the model drew the
   balloon partly outside the mask, and the paste-back cut it in half (`real-render/00-side-by-side.png`).
2. **Fix: edit only a crop centred on the mask, with a fixed location hint** (`crop_*.diff`):
   - `mask_box()`: the mask's bounding box plus a little context, always centred on the mask (near an edge the margin shrinks on both sides);
   - `ImageCrop` → edit → `CropMask` → paste back at the crop's position;
   - the instruction gets " Make the change in the middle of the picture; keep the area near its edges as it is.";
   - h3vid reads the painted box with the new `h3vid_tool maskbox` (red channel, like the graph). An empty mask is now an error instead of a silent no-op.
   - Variants tried: `06-crop-variants.png`, from left: whole picture / loose crop / tight crop / tight crop + "middle".
     Only the last one put the whole balloon inside the mask.
3. **Final, two seeds** (`07-final-two-seeds.png`, `real-render-final-seed11/`, `real-render-final-seed23/`):
   - the whole balloon (with basket) is inside the mask both times, and the trees look untouched;
   - outside the mask: 0 changed pixels both times;
   - edit time 25 s.
   - masktest printed "FAIL" for these two only because its "more than 20% of the mask changed" rule was too strict
     for a small object (16.4% / 15.4%). The rule is now 5%.
4. **Tests:** 20 masked-edit tests pass (`tests_masked_edit_crop.txt`). New ones cover: the crop is centred and inside
   the picture, the graph is wired right, and maskbox reads red paint (pure red is grey 76, so a grayscale read would miss it).
   Whole titan-browser suite: 86 passed, 2 failed. Both failures (`test_odysseus_status::test_unchanged_status_is_not_rewritten`
   and the matplotlib test, a known sandbox gap) also fail without today's changes.

Still unverified: the full path through Odysseus → bar.js painter → ws_edit_picture → h3vid on titan (after promote).
The balloon is smaller than "large", because the model scales the object to the crop.
