# Brain panel feed only while you're watching - 2026-12-28

User: "the panel thing shouldn't be running 24/7, only when I'm actually viewing it."
Before: brainfeed ran permanently (the sandbox copy had been up 14.7 h, 2.1 GB RSS, reading the recording 10x/s with
no viewer). It is NOT installed on titan yet; this is how it should run when it is.

## Changes
- `eeg/service/brainfeed.py` (`brainfeed.diff`):
  - **Paused with no viewer:** no reads, no maths. It waits on an event until a panel connects, then restarts its
    clock (no catch-up burst).
  - **`--idle-exit S`** (default 60): exits after S seconds without a viewer.
  - **systemd socket activation:** takes the listening socket from systemd (fd 3) and **refuses it unless it is on
    127.0.0.1**. Without activation it still listens on 127.0.0.1 itself.
- `eeg/web/panel/panel.js`:
  - 30 s after the panel's tab is hidden it closes the feed (badge "PAUSED"), so the service pauses and then exits.
    It reconnects when the tab is visible again, which starts the service again on demand.
  - Rendering already stops in hidden tabs (requestAnimationFrame).
- `eeg/systemd/brainfeed.socket` + `brainfeed.service` (for titan, to review):
  - systemd holds 127.0.0.1:8766 and starts the service on the first connection.
  - Hardened: PrivateNetwork=yes (it needs no network: the socket is handed over), ProtectSystem=strict,
    ProtectHome=read-only, NoNewPrivileges, RestrictAddressFamilies=AF_UNIX, MemoryMax=4G.

## Tests (real output)
- `ondemand-test.txt`, with `systemd-socket-activate` standing in for the systemd socket:
  1. Before any viewer: **0** brainfeed processes (only the socket is held).
  2. Panel connects: the service starts, hello after 2.6 s (loading the recording).
  3. 30 frames in 3 s while viewing.
  4. Viewer gone: **0.00 s CPU in 5 s** while paused.
  5. Exited 21 s after the last viewer (idle-exit 20 s); 0 processes left.
- `refuse-non-loopback.txt`: socket on 0.0.0.0 -> "refusing a socket on 0.0.0.0 - loopback (127.0.0.1) only",
  nothing served.
- `panel-hidden-visible-service-log.txt`: real panel in a browser.
  - Tab hidden: after 30 s the badge is "PAUSED" and the service logs "no viewer - paused".
  - Visible again: the badge is "REPLAY" and the service logs "viewer connected - running".
  - Browser closed: "no viewer for 60 s - exiting".
- EEG test suite: 10 passed (`tests.txt`).

## Not verified
- The unit files on titan: `systemd-analyze verify` can't run here (no user systemd manager).
- PrivateNetwork/PrivateUsers in a *user* unit need unprivileged user namespaces, which are normal on Arch, but not
  checked on titan. If the service fails to start there, those two lines are the first suspects.
