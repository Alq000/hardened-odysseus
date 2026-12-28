# Local model switch (GLM-5.3 / Qwen4) in Odysseus's chat bar

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
- **New `files/model_switch.py`**: a small service on a private unix socket (mode 0600) in the launcher's nginx
  directory.
  - `GET /state`: current model, phase, ETA, RAM.
  - `POST /switch {"model": ...}`: needs the `X-Titan-Dial: 1` header and an Origin from `GATE_ORIGINS`, the same
    rule as the gate's approve endpoint.
  - It runs one switch at a time (409 while busy).
  - It stops the running model with `<launcher> stop`, starts the other with `<launcher> serve`, and waits for
    `/v1/models`.
  - It remembers how long each start took and shows the median as the ETA.
  - While idle, it reads the stopped model's files into the page cache. It uses idle I/O priority and only fills
    free RAM above a margin (default 12 GB). The cache stays normal, evictable page cache; nothing is locked.
  - In dev (`MODEL_SWITCH_DRY=1`) it only simulates the switch and never calls a launcher.
- **`files/odysseus` (launcher)**:
  - starts and stops the service next to gate.py;
  - adds nginx routes for `/__overlay/model/(state|switch)` in both server blocks. The phone server's route needs
    login (`auth_request`), like every other titan route there.
- **`install`**: model_switch.py is added to both install file lists.
- **Odysseus patch 74 (`odysseus-patches.py`)**:
  - `static/js/titanModelSwitch.js` (new): a GLM-5.3 | Qwen4 toggle next to Agent | Chat, with the same pill style.
    It asks before switching, shows "Qwen4 loading · ~13s" and locks the buttons while busy.
  - If `/__overlay/model/state` doesn't answer, the toggle never appears, so a plain Odysseus is unchanged.
  - `static/js/modelPicker.js`: Odysseus's `auto-select-model` event takes a new `replaceModel` value. When a switch
    finishes, only chats that used the old local model move to the new one. Chats on any other model (e.g. a cloud
    model) are left alone.
  - `static/index.html`: one script tag.

## Tests (all passed)
- `tests-switch-and-launchers.txt`: 48 passed.
  - **test_model_switch.py (7)**: switch both ways plus state/ETA; header, origin and unknown-model checks; one
    switch at a time; warm-up reads only into free RAM and stops when RAM is short; private socket; **new: dev mode
    simulates the switch and never runs a launcher** (the fake launchers' pid files never appear).
  - **test_launchers.py**: the golden command lists gained exactly one line per mode (see `golden-launcher.diff`).
    The phone-server test now also requires login on `model/`.
- `tests-titan-browser.txt`: the full titan-browser suite, 211 passed, 1 skipped.
- `clean-tree-apply.txt`: the whole patch set (including 73 and 74) applies to a clean Odysseus checkout. The result
  matches the dev tree except `.env.example`, which is missing in the dev copy and unrelated to these patches.

## End-to-end in the browser (screenshots)
The dev launcher is not live, so dev has no `/__overlay/model/*` route. To test the real page, the real JS and the
real switcher together, `test-front-proxy.py` stands in for nginx:
- `/__overlay/model/*` goes to model_switch.py (dev mode, 25 s / 15 s simulated starts);
- everything else goes to the dev Odysseus.

| file | what it shows |
|---|---|
| 1-idle-glm.png | the toggle next to Agent/Chat, GLM-5.3 active |
| 2-confirm.png | the confirmation after clicking Qwen4 (Odysseus's own dialog) |
| 3-switching-bar.png, 3-switching-full.png | "Qwen4 loading · ~13s", buttons locked, slider on Qwen4 |
| 4-ready-qwen.png | done, Qwen4 active |
| 5-no-switcher-hidden.png | switcher stopped, page reloaded: no toggle, the bar looks as before |

**Chat model follow-up**, tested in the live page with `repick-probe.js` and a model list that contains both
models:
- a chat on another model: untouched;
- an event without `replaceModel`: untouched;
- a chat on GLM-5.3-Flash with `replaceModel: GLM-5.3-Flash`: moved to qwen4-35b-a3b, and still there after reload.

## Findings along the way
- **My earlier diagnosis was wrong.** I had said the dev message bar's controls row disappears "while the dev model
  is down". The real cause: dev returns 403 for module scripts whose `Origin` isn't one of its allowed origins.
  My headless browser used the container IP, so app.js never loaded. With the allowed origin the row is always
  there. That 403 is correct protection, not a bug.
- On the empty welcome screen, a model pick reloads the page. This happens the same way when you pick in
  Odysseus's own model picker, so it is existing behavior and not from this change.

## How the agent is kept away from the switch
- The socket lives in the launcher's nginx directory. That directory is not mounted into any container (checked
  against every `-v` in the launcher).
- The agent browser's proxy refuses loopback and private addresses (existing test `test_br_proxy_unix.py`).
- Writes need the `X-Titan-Dial` header and an allowed Origin. The agent's fetch tools can't set either.
- On the phone server, login is required (test above).

## Not verified / needs promote
- A real switch on titan: the switcher runs only once `cc promote` installs the launcher and the service. The real
  launcher stop/serve path is covered only by the fake-launcher tests.
- The first ETA is unknown until one real switch has been timed (then the median of past starts is shown).

## Files
- titan-browser: `files/model_switch.py` (new), `files/odysseus`, `install`, `files/odysseus-patches.py`
  (patch 74), `tests/test_model_switch.py` (new), `tests/test_launchers.py`, the golden launcher files.
- Odysseus (via patch 74): `static/js/titanModelSwitch.js` (new), `static/js/modelPicker.js`, `static/index.html`.
