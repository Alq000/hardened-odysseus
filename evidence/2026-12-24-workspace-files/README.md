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
- **The drawer in a browser.** The dev launcher isn't live (no `/titan-work` mount in dev), so in dev the button stays hidden. Plan: after the benchmark, apply patch 47 in dev and show the drawer with the API mocked in the headless browser. The real check comes on titan after promote.
- **File permissions on titan:** files written inside the workspace containers must be readable by the app's user. Unreadable ones answer 403, with no crash. To check after promote.

## Files changed
`titan-browser/files/odysseus` (one mount), `titan-browser/files/bar.js` (section 7), `titan-browser/files/odysseus-patches.py` (patch 47).
