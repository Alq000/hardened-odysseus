# Phone layout: the message bar wraps, approval cards sit above it (bar.js sections 5 and 8)

## Problem (`01-before-390x844.png`, iPhone-sized 390×844)
- titan's overlay adds buttons to Odysseus's message bar (Files, Browser, Auto, ...). Upstream's own buttons
  (effort, Agent/Chat switch, Send) are about 307 px wide and fit a phone; with titan's buttons the row measured
  611 px inside a 344 px box. Depending on which buttons a chat shows, the Agent/Chat switch and Send were pushed
  to the edge or off the screen.
- The live speed bar ("model: not running" here) sat on top of the message box's bottom edge.

## Change (`bar.js.phone.diff`, both fixes; served live to the dev instance, no Odysseus patch)
New section 8 at the end of `titan-browser/files/bar.js`, only for screens up to 640 px wide:
- the message bar's button row wraps onto a second row (right-aligned), so Agent/Chat and Send always stay on screen;
- the effort button drops its "Effort:" label to save room;
- the speed bar moves to the free top-left corner and shortens with an ellipsis (tap still toggles short/long).
  It sits under Odysseus's sidebar (z-index 300 vs 400), so the opened menu covers it instead of the other way
  round (`07-sidebar-open-after-390.png`).

## Result
- `02-after-390x844.png`: every button on screen, Agent/Chat and Send fully visible, nothing overlapping.
- `03-after-desktop-1280x800.png`: desktop unchanged (speed bar bottom-right, one-row message bar).
- Measured in the phone view after the change: all bar buttons inside the 390 px viewport (rightmost edge 367 px).
- `node --check bar.js` OK; `tests/test_launchers.py` 22 passed.

Screenshots were taken with the dev instance's own overlay; one local-only button that is not part of the public
`bar.js` was hidden with a style rule before each screenshot.

## Approval cards (`04-…` before, `05-…`/`06-…` after)
- The gate's approval cards were pinned at `bottom: 90px` in the middle of the window. On a phone the (now taller)
  message box reaches higher than that, so a card covered the Browser/Auto buttons and the Agent/Chat switch
  (`04-approval-card-before-390.png`).
- Now (section 5) the cards are placed from the message box's real position: 8 px above it and centred on it
  (re-checked every second and on resize), with the old 90 px as the minimum and as the fallback.
  `05-approval-card-after-390.png` (phone), `06-approval-card-after-desktop.png` (desktop: above the box and centred
  on it, not on the window behind the sidebar).
- The card in these shots is a fake gate reply served to the headless browser only (agent-browser network route on
  `/__overlay/gate/pending`); no button was clicked and nothing reached the real gate.

## Not verified
- A real phone over WireGuard (needs the promoted launcher's phone mode on titan).
- A chat with the Files button and approval cards on a phone (needs a chat in the dev instance; after the GPU queue).
