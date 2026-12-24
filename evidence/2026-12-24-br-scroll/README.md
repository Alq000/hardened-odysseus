# br_scroll returned the same text every time (BACKLOG 1.2)

**Bug:** `br_scroll` scrolled the page, but `describe()` always returned `document.body.innerText` from the top. Each
scroll gave the model the same first screenful, so it scrolled again and again (seen in eval traces).

**Fix (files/br_server.py, titan-only, needs promote):**
- `VIEW_JS` reads scrollY, page height, viewport height and the first visible text near the viewport top (the anchor).
- `view_offset()` finds the anchor in innerText near the proportional estimate. If there is no anchor, it uses the
  estimate snapped to a line start.
- `describe(..., from_view=True)` starts the text there, with "[N characters above this point]" and a
  `VIEW: scrolled to Y of H px (P% of the page seen)` header.
- `br_scroll` compares scrollY before and after. If the page did not move, it says so: top/bottom reached, or the page
  scrolls inside a box. That lets the model stop looping.
- Other tools (br_open, br_read, ...) are unchanged: they still start at the page top.

**Tested:** unit_tests.txt has 7 passing tests for the offset logic (tests/test_br_scroll_offset.py).
**Not yet verified:** `VIEW_JS` in a real Chromium. That waits until the glm53 benchmark finishes (no browser load
during an eval). br_server runs on titan, not in dev, so the live check is also part of promote.
Diff: br_server.diff. Backup: /tmp/br_server.pre-scroll.py
