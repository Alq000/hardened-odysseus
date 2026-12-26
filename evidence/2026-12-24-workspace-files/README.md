# Workspace files drawer (backlog 5.1)

## What you get
A **Files** button on the message bar, next to Browser. It opens a drawer with this chat's `/work`:
- folders first, sizes and dates, breadcrumbs, `..`, refresh;
- pictures, PDFs, video and text open in a new tab, and every file has a download link;
- read-only.

The button only appears where Odysseus has patch 47 and the workspaces are mounted (`/api/titan/workspace/status`).

## How
- **Launcher:** `-v "$WORKROOT:/titan-work:ro"` (`launcher.diff`): the chats' workspaces, read-only, inside the app.
- **Odysseus patch 47:** new `routes/titan_workspace_routes.py`, registered in `app.py`.
  - The chat folder is `c-<sha256(chat id)[:12]>`, the same as `ws_mcp.env_id`.
  - Only the chat's owner gets in (`_verify_session_owner`, the same check `/api/history` uses).
  - Paths are realpath-confined to that folder; symlinks are never listed or followed.
  - Pictures, PDF and video are served inline. Text (including HTML/SVG the model wrote) is always `text/plain`. Anything else downloads. All responses carry `nosniff` and a no-script CSP, so a file the model wrote never runs on Odysseus's origin.
  - An unreadable file answers 403 instead of crashing.
- **bar.js section 7:** the drawer.

## Self-review hardening (symlink swap)
- The model controls the workspace. A file checked by path could be swapped for a symlink before being opened, and the open would follow it, e.g. to Odysseus's own data. Those bytes would only reach the logged-in owner, but the hole is cheap to close.
- Fix: files are opened with `O_NOFOLLOW`, then the opened descriptor's real path (`/proc/self/fd`) must lie inside the chat's folder.
- `race_test_old_route.txt`: the first version **fails** the late-swap test (it served the outside file).
- `race_test_hardened_route.txt`: all pass.

## Tests
- `tests.txt`: **11 passed** (the 9 below plus 2 symlink-swap race tests) (`test_titan_workspace_routes.py`, shipped with the patch).
  - listing and subfolders, folders first, symlink hidden;
  - `../`, `/work/../..`, symlink to outside and another chat's folder all refused;
  - another owner's chat → 404;
  - content types: PNG inline, HTML as text/plain with CSP, binary as an attachment, `download=1`;
  - no mount → 503, and `status` false/true.
- `full_app_requests.txt`: through the real `app.py` (all patches applied), `status` answers 200 and an unknown chat gets 404 from the owner check, so the router is registered.
- `patch_apply_clean_tree.txt`: applies to a clean tree; idempotent.

## Not yet verified
- **Real files from a real mount** (the dev launcher has no `/titan-work` mount); comes on titan after promote.

## Browser check (12-24, patch 47 live in dev, API answers mocked in the browser)
The dev API correctly answers `{"available": false}` (no mount), so the button stays hidden - as designed. To drive the
real UI code, agent-browser intercepted `/api/titan/workspace/status` (`{"available": true}`) and `.../files`
(a listing with 2 folders and 4 files) on a dev chat page:
- the "Files" button appears on the message bar (`02-files-button.png`); clicking it opens the drawer with folders,
  sizes, dates and download buttons (`01-files-drawer.png`; screenshots cropped to the drawer/button);
- clicks (`click_behaviour.txt`): a file opens `/api/titan/workspace/<chat>/file?path=%2Fwork%2Freport.md` in a new tab
  with `noopener`; a folder requests `.../files?path=%2Fwork%2Ffigures`; the download link carries `download=1`;
  a type that doesn't open (`model.bin`, `opens: false`) has no open action, only download.
- Fixed on the way: the folder/file icons were emoji, which showed as empty boxes without an emoji font (headless
  Chromium, many Linux desktops). Now small inline SVG icons (`bar.js.svg-icons.diff`).
- Found on the way: the browser preview card's polling storm (300-400 requests/s per tab) - see
  `evidence/2026-12-24-preview-poll-storm`.
- **File permissions on titan:** files written inside the workspace containers must be readable by the app's user. Unreadable ones answer 403, with no crash. To check after promote.

## Files changed
`titan-browser/files/odysseus` (one mount), `titan-browser/files/bar.js` (section 7), `titan-browser/files/odysseus-patches.py` (patch 47).
