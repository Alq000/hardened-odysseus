# Auto-idle: the local model stops when unused and starts when you type

What you asked for (12-27): "go idle quickly by itself ... start starting the model when I begin to type ... simple".

## How it works
- **Idle detection** (model_switch.py, every 15 s): vLLM's own counters on the model socket - requests running or
  waiting, prompt + generated tokens (the same signals h3img's `wait_glm_idle` uses). Nothing for N minutes (and the
  model has been up that long) -> the model is **stopped**: RAM and VRAM free, nothing pinned. Phase "parked".
  Status polls (`/metrics`, `/v1/models`) don't count as use.
- **Default N = 10 min** (launcher), changeable in the overlay's Auto menu: never / 5 / 10 / 15 / 30 / 60 min
  (screenshot 4). Saved in the switcher's state folder.
- **Stand-in** on the model socket while parked (and while the switch starts a model) - the same pattern as h3img's
  "knock". GET /v1/models -> the last real answer (Odysseus's model list stays; nothing wakes); /metrics -> zeros +
  `titan_model_parked 1` (the status export shows `parked`); a chat request -> **held**, the model started, the
  request forwarded when it answers. Odysseus waits up to 300 s for a response to begin, so a message sent while
  parked just has a slow first token. The stand-in takes over the socket atomically (rename) before a model stops, so
  requests during a switch also wait instead of failing.
- **Start on typing**: the first keystroke in the chat box (at most every 30 s) asks the switcher to start the
  parked model (`POST /__overlay/model/warm`, same header/origin checks as the switch).
- **Never into a game**: an automatic start is refused - the request gets a 503 that says why, typing shows it as a
  toast - when another program holds the GPUs (> 2 GiB video memory in use with no model up) or RAM is short
  (model's need + 8 GB). It never starts a model you stopped yourself; running `glm53 stop` by hand or h3img taking
  the socket ends the parked state.
- Launchers: started by the switch (`MODEL_SWITCH_HOLD=1`) the socket bridge binds only once vLLM answers
  (`wget` probe, then socat `unlink-early`) and stop leaves the stand-in's socket alone. Run by hand: unchanged.

## UI (dev Odysseus, simulated switcher behind a test proxy; 6 s idle, 8 s simulated start)
- `0-chat-bar-parked-typing-ready.png`: parked (dashed outline = the parked model, "idle · starts when you type")
  -> typing "Hello" -> "Qwen4 loading · ~9s" -> ready, **the draft is still there**.
- `4-auto-menu-local-model-idle.png`: the new "Local model" section of the Auto menu.
- `5-chat-bar-crowded-1280x720*.png`: every chip shown (Effort too): the status text shortens with "…" instead of
  pushing the send button out of the bar (it did: 26-120 px over the edge before the fix).

## Bugs found and fixed on the way (UI check)
1. Draft lost: waking a parked model sent Odysseus an auto-select for the same model, and picking a model on the
   welcome screen reloads the page. Now: no auto-select when the model didn't change; for real switches the draft is
   kept across the reload (sessionStorage, restored on load). Verified: wake while typing keeps "Hello"; switch
   GLM -> Qwen with a draft keeps it.
2. Parked model not recognisable (the dimmed pill was invisible) -> dashed outline.
3. Send button pushed out of the bar by the status text -> the status shrinks.
4. Found, NOT fixed (upstream, dev only): with login off, every toast's log request gets a 401 and Odysseus's fetch
   wrapper sends the page to /login (= a reload). Your real Odysseus has login on. In BACKLOG.
5. llm_gate: GET status polls no longer count as activity (the overlay polls /metrics every few seconds, which kept
   auto-sleep from ever firing).

## Tests
- `tests-auto-idle.txt`: 12 tests, all pass - real model_switch process + fake launchers: idle stop, status polls
  don't count, real work keeps it up, held request answered after the start, requests during a switch (5 parallel)
  all answered, game on the GPUs / short RAM -> 503 with reason and no start, never starts an unchosen model, hand
  removal ends parking, an old idle clock doesn't stop a freshly started model, failed start answers the held request
  and leaves no stand-in, /warm (header + origin checks), idle setting validation, stand-in passes only inference
  (dev endpoints 403, chunked / duplicate Content-Length 400), private socket, no dead socket after shutdown.
- `tests-titan-browser.txt`: whole titan-browser suite 223 passed, 1 skipped (includes the launcher tests; the phone
  server's model ops are pinned to exactly state|switch|warm|idle behind the login check).
- Patch set on a clean tree: applies; the result equals the dev tree; idempotent (a second run changes nothing -
  this was broken since patch 75 by the order of the configuration-reference regeneration; fixed).

## Not verified here
- The real launchers on titan (podman, the `wget` in your bridge image - documented as alpine/busybox, so it should
  be there) - only after your promote. The first real start through the stand-in is the thing to watch.

## Files changed
titan-browser: `files/model_switch.py`, `files/glm53`, `files/qwen4`, `files/odysseus`, `files/bar.js`,
`files/llm_gate.py`, `files/odysseus_status.py` + schema, `files/odysseus-patches.py` (patch 74 JS, env-reference
order), `tests/test_auto_idle.py` (new), `tests/test_launchers.py`. Odysseus (dev tree, = patch 74):
`static/js/titanModelSwitch.js`, `static/index.html` (?v=74b). Diffs: this commit in the repo history.
