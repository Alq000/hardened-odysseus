# Patch 31: animated theme backgrounds - browser measurement (dev Odysseus, 12-24)

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
Upstream's animated backgrounds redraw a full-screen canvas on every display refresh (60-165 per second), keep
drawing while the window sits unfocused behind a game, and re-read CSS variables per particle per frame. Patch 31
(`static/js/theme.js`): at most 30 frames/s (localStorage `odysseus.fx.fps`, 10-60), paused after 3 s unfocused
(`odysseus.fx.pauseUnfocused` = '0' turns that off) or when the tab is hidden, motion scaled to time so the look is
the same at any frame rate, CSS reads cached for 250 ms.

## How it was measured
Headless Chromium (agent-browser) on http://127.0.0.2:7101/ with patches 1-51 live. Both versions of `theme.js`
were loaded into the same page: the patched one, and upstream's (from a clean upstream worktree, served for the
duration of the test only as `static/js/zz_theme_upstream_tmp.js`, deleted afterwards). Canvas drawing calls were
wrapped; a frame counts as drawn when any drawing call happened since the previous display frame. 1.5 s warm-up,
then 4 s counted per effect. Scripts: `measure_fps.js`, `measure_pause.js`; raw: `fps_raw.txt`, `pause_raw.txt`.
The headless display runs at 60 Hz, so upstream's numbers here are its minimum; on a 144 Hz monitor it draws 144/s.

## Frames drawn per second (window focused)
| effect | upstream | patch 31 |
|---|---|---|
| rain | 60.3 | 30.3 |
| synapse | 60.3 | 30.3 |
| constellations | 60.3 | 30.3 |
| perlin-flow | 57.5 | 30.3 |
| petals | 60.3 | 30.3 |
| sparkles | 60.3 | 30.3 |
| embers | 60.3 | 30.3 |
| starfield-depth | 60.3 | 30.3 |

## Unfocused window (visible, behind another app)
Headless Chromium keeps `document.hasFocus()` true even after a blur event, so the test stubs `document.hasFocus`
to return false and fires `blur` (the same signals a real focus loss gives):
| state (effect: rain) | upstream | patch 31 |
|---|---|---|
| focused | 60.5 | 30.5 |
| unfocused for > 3 s | 60.3 | 0 |
| focused again | - | 30.5 |

A hidden tab is not compared: Chrome itself stops `requestAnimationFrame` in hidden tabs for both versions.

## Result
Patch 31 halves the drawing work at 60 Hz (and cuts it by ~80% on a 144 Hz screen) for all 8 effects, and stops it
entirely while the window is unfocused; drawing resumes on focus. Screenshot of an effect running with the patch:
`01-constellations-patched.png` (top of the page).

## Not measured
- CPU/GPU percent on a real desktop (headless has no compositor load to compare); a real 144 Hz screen.
