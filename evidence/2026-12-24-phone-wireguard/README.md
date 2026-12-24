# Feature D: phone access over WireGuard only (launcher part)

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed (files/odysseus; titan-only, reaches titan through cc promote)
- **Opt-in config:** phone mode is off unless `~/.config/odysseus/phone.env` exists. The file must be chmod 600
  and may contain only `PHONE_IF=<iface>` and `PHONE_PEERS=<ip/32,...>`. Anything else stops the launcher, so
  there is no shell injection: the file is read with sed and never sourced.
- **Separate nginx server** (phone_nginx_server_block.conf):
  - It listens on **the WireGuard address only**.
  - Only the listed peers are allowed (`allow <peer>; deny all;`). This matters because Linux accepts traffic for a
    local address on any network card, so a LAN host routing to 10.7.0.1 would otherwise reach it.
  - Odysseus pages use Odysseus's own login. The login is required: the launcher refuses phone mode with AUTH off.
  - titan's own `/__overlay/*` endpoints (gate decide/pending, browser view, metrics, bar.js) **require login
    too**, via nginx `auth_request`, which calls the app's `/api/runtime`: 200 when logged in, 401 otherwise.
    On loopback these endpoints never needed a login.
  - Other `/__overlay/` paths return 404.
- **Origins:** the phone's origin `http://<wg-ip>:7001` is added to ORIGINS, and from there to Odysseus's
  ALLOWED_ORIGINS and the gate's GATE_ORIGINS. The gate's approvals are unchanged.
- **Peer check:** PHONE_PEERS must lie inside the WireGuard network (Python `ipaddress`). A LAN range is refused.
- **WireGuard down:** the launcher prints "phone access OFF" and Odysseus starts normally, local only.
- **Startup check:** the launcher now runs `nginx -t` on the generated config before starting (all modes) and
  checks for the auth_request module.
- **New commands:**
  - `odysseus phone-help`: setup steps (phone-help.txt). Keys are generated on each device and only public keys are
    exchanged. The phone's AllowedIPs is titan only.
  - `odysseus phone-check`: the reachability test (below).

## Tested here
| Test | Result |
|---|---|
| Phone setup block run under `bash -eu` with stub `ip`/`nginx` (launcher_phone_block_tests.txt) | 8 cases behave as intended: good config, perms 644, an injection attempt (no file created), peer outside the WG network, missing peers, WG down, AUTH off, nginx without auth_request |
| Generated nginx server block rendered with sample values | variables expanded and nginx `$vars` left literal (phone_nginx_server_block.conf) |
| `bash -n` on the launcher | passes |

## Not verified (cannot be done in the sandbox: no nginx, no WireGuard, no titan network)
**On titan after promote:**
1. `odysseus start` must print "phone access ON". The launcher runs `nginx -t` on the real config, and `ss` should
   list port 7001 only on 127.0.0.1 and the WireGuard IP.
2. `odysseus phone-check` must print `OK`. It curls every local IPv4 address on port 7001:
   - LAN and other addresses must get *no connection*;
   - the WireGuard IP must get **403**, because titan itself is not a listed peer.

   Paste its output back.
3. On the phone, with WireGuard on, `http://10.7.0.1:7001` should show the login page, then the chat. With
   WireGuard off it should not load. On the LAN Wi-Fi without WireGuard it should not load either.

**Still to do:**
- The mobile layout check (screenshots at phone size in the dev Odysseus). This is a browser task and runs after the
  benchmark.

**Recommended:** turn on Odysseus's 2FA (TOTP) for the account you use from the phone.
