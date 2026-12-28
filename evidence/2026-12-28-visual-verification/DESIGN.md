# Visual verification - design (12-27), from the user's request
Goal: for anything visual (GUIs, web pages, images, 3D, charts) the agent checks correctness AND looks by measuring
what can be measured and looking at the rest; polish only when the task asks for it.

## What exists / blocks (checked 12-27)
- Patch 75 (staged): tool images reach the model as pixels. Before, the model could never see screenshots.
- titan's GLM runs text-only (no vision mode). Seeing needs GLM53_VISION=1; its VRAM/context/speed cost is not
  measured yet (BACKLOG 1.12b, GPU).
- Workspace image (ws-base): Xvfb + Tk + Pillow are there -> GUI screenshots are possible. There is no browser, so
  web pages made in the workspace can't be rendered there. The agent's own browser only reaches the public internet
  (by design), so it can't open workspace files either.

## Pieces
1. ws_look (ws_mcp.py): one call renders the thing and returns pictures + measured facts.
   - GUI: run the command under Xvfb at 1-3 window sizes, screenshot each. For Tk apps, a helper walks the widget
     tree: text cut off (font.measure(text) > widget width), fg/bg WCAG contrast, widgets outside the window.
   - Web page (needs a browser in ws-base): open the file at e.g. 1280x800 and 390x844, screenshot, plus a DOM audit:
     elements whose text overflows (scrollWidth > clientWidth), computed-colour contrast below 4.5:1, console errors.
   - 3D: render fixed views (front/side/3/4) with whatever the model used (e.g. trimesh/pyrender/matplotlib).
   - Charts / images: the file itself plus size facts.
2. Skills per area (Odysseus skills; the thin loop already receives matching skills, patch 63): turn the request
   into checkable criteria, measure each with code where possible (e.g. face: landmark coordinates and proportions
   vs a reference image), look for the rest, fix, re-check.
3. Fresh-eyes reviewer: a separate request to the same model with only the request + pictures + facts and a
   "review someone else's work, list concrete defects" prompt. Kept only if the planted-defect eval shows it finds
   clearly more than self-checking in context.
4. Quality level per chat: Working (default; broken text/contrast/clipping are bugs and always fixed) vs Polished
   (reviewer loop until no significant defects or no improvement for 2 rounds). Picked from the wording, shown in the
   bar like Effort, user can override.
5. Eval: visual tasks with planted defects (cut-off label, low contrast, overlapping widgets, wrong proportions),
   judged blind; numbers per piece.

## Decision needed (NEEDS-KING)
Browser in the workspace image for web-page checks: Chromium (Debian package, ~150-250 MB more in ws-base) driven
by a small script, or Playwright (pip, pinned, + its own Chromium). It changes the shared workspace image
(promote + rebuild). Without it, only GUI (Tk) apps and image files can be checked visually.
