# Live checks in the dev Odysseus after applying the staged patches (12-27 05:45)

`python3 titan-browser/files/odysseus-patches.py /work/odysseus` -> "all applied"; dev answered again; the patch tests
test_titan_default_effort + test_titan_egress: 43 passed.

## Patch 60: default reasoning effort = high (default-effort.txt)
Two real chats through the dev app to the eval vLLM, the proxy recording what Odysseus sent to the model:
- no effort chosen in the chat (setting titan_default_effort empty) -> request carried reasoning_effort "high";
- effort "max" chosen in the chat -> "max" (the chat's choice still wins).

## Patch 71: password-manager hints on the login page (login-autocomplete.txt, login-*.png)
The dev instance runs with login off, so /login redirects to / and the raw /static/login.html has no CSP nonce
(its inline script is blocked there). Tested the patched login.html as a local copy with the two auth replies
mocked (agent-browser network route):
- first-time setup -> "Create Admin Account", password autocomplete = new-password (login-setup.png);
- normal sign-in -> "Sign In", current-password (login-login.png);
- sign-up link -> "Create Account", new-password (login-signup.png); back to sign-in -> current-password.
So KeePassXC/browser password managers offer to generate+save on setup/sign-up and to fill on sign-in.
Live on the real login page: after promote, with `cc dev-login on`.

## Not yet live-checked
Patch 70 (web autonomy) needs a chat that first reads untrusted web content and then fetches a trusted vs an unknown
site; its 38 unit tests + the eval URL replay are in evidence/2026-12-26-web-egress-autonomy.
