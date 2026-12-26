# Agent-browser preview polled the server hundreds of times per second (bar.js fix)

## Found
While checking the Files drawer in a browser, a fetch log showed ~200 requests to `/__overlay/browser/frame` in 0.8 s.

## Cause
`pull()` (bar.js, section 2: the inline browser preview card) fetches the next frame and reschedules itself every 200 ms.
It is also called from `place()` on every DOM change of the page and from the card's fold observer. Whenever no fetch
was in flight - nearly always, because the endpoint answers 204 in ~1.5 ms when there is no new frame - each such
call started one more self-rescheduling chain. Chains never stop while the card is visible, so they pile up: 300-400
requests/s per open chat tab after a few seconds (`measurement.txt`). On titan every open tab with a preview card
would load nginx and br_server like that.

## Fix (`bar.js.poll-fix.diff`)
One rate-limited chain: outside calls only schedule the next fetch (`pull()`), never sooner than 200 ms after the
previous one; the fetch itself is `pullNow()`; a running fetch or a pending timer means nothing new is started.

## Tested (dev Odysseus, page reloaded per version, 5 s windows after 10 s and after 45 s)
| bar.js | frame requests/s after 10 s | after 45 s |
|---|---|---|
| old | 401 | 297.6 |
| fixed | 5 | 5 |
5/s = exactly the intended 200 ms poll. The preview still updates (the chain keeps running while the card is visible).

## Files
`titan-browser/files/bar.js` (titan file: live in dev, reaches titan via cc promote).
