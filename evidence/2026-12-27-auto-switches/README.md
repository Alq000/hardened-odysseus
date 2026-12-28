# Auto menu: one-click trusted preset + "after reading web pages" switches

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
- **files/gate.py**: preset `trusted` = click / type / press in the agent's browser, installs in the chat's
  workspace, pictures, videos.
  - Mail is **not** in it.
  - `GET /policy` lists the presets; `POST /preset` turns one on or off. It is UI socket only and needs the header
    and Origin, like `/decide`.
  - The launcher's nginx gate route now also allows `preset`.
- **files/bar.js (Auto menu)**:
  - an "Allow all trusted actions" button, which shows "✓ Trusted autonomy on" once the preset is on;
  - a new section "After reading web pages (all chats)" with 5 switches: open links it picks on any site, create
    and edit documents, search my other chats, start deep research, save memories. They are saved in Odysseus's
    setting `titan_auto_after_web`.
- **Odysseus patch 73**: when one of those switches is on, the matching tool runs without asking after web content.
  - "Links" only covers plain URLs, and never after private data was read in the turn.
  - Secrets in anything going out always ask first (checked before every other rule).
- **Fix found while taking these screenshots (bar.js)**: the menu opens upwards, and with the new section it grew
  taller than the room above the bar. At 1400×1000, its top 271 px were off screen and could not be reached
  (`0-before-fix-menu-off-screen.png`). Now:
  - the menu is wider (430 px, at most the screen width minus 24 px);
  - its height is capped to the room above the button, and it scrolls;
  - on phones it is moved sideways to stay on screen (it was 101 px off the left edge).

## Tested
- gate tests: 35 passed (including `test_gate_trusted_preset_one_click_not_mail`).
- egress tests: 48 passed (patch 73: off by default, each group, links rules, secrets always first).
- Full titan-browser suite after the menu fix: see evidence/2026-12-27-model-switch/tests-titan-browser.txt
  (211 passed, 1 skipped). The bar.js fix is UI-only.
- `ui-checks.txt`:
  - the menu box at 3 window sizes, before and after the fix;
  - an after-web switch round trip on the dev Odysseus: click → setting `research` → still checked after reload →
    cleared again.
- The whole patch set (incl. 73) applies to a clean Odysseus checkout
  (evidence/2026-12-27-model-switch/clean-tree-apply.txt).

## Screenshots (dev Odysseus)
| file | what it shows |
|---|---|
| 0-before-fix-menu-off-screen.png | before the fix: the top of the menu is cut off |
| 1-auto-menu-desktop.png | after: 1400×1000, everything visible |
| 2-auto-menu-1280x720-scrolls.png | after: a smaller window, the menu scrolls |
| 3-auto-menu-phone.png | after: phone width, inside the screen |
| 4-trusted-button-simulated-policy.png | the trusted button (see below) |

**The trusted button only appears once the new gate.py runs.** Dev uses the installed gate.py, whose `/policy` has
no presets yet, so the button is correctly hidden there. Screenshot 4 was taken through
`test-front-proxy-presets.py`, which adds the `presets` field that the new gate.py returns. The button's behavior
itself is covered by the gate test, not by this screenshot.

## Needs promote
gate.py, bar.js, the launcher's nginx route, and patch 73 (NEEDS-KING entry "PROMOTE Auto settings").
