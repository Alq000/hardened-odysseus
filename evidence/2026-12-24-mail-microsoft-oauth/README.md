# Mail: Gmail and Outlook / Microsoft 365 (MIT) accounts in Odysseus

## What you can do after `cc promote`
- **Gmail:** this already works upstream. Settings → Integrations → Add Integration → Email → Gmail. Paste a Google
  **App Password** (https://myaccount.google.com/apppasswords; you need 2-Step Verification turned on first). Your
  normal Google password won't work. Add each Gmail account the same way, since multiple accounts are supported.
  Nothing about this changed.
  (Odysseus's "Connect with Google" OAuth also works if you set `GOOGLE_OAUTH_CLIENT_ID`/`SECRET` in the new
  `mail-oauth.env`. I don't recommend it for personal Gmail, though. Google's full-mail scope is "restricted", and
  an unverified app in testing mode gets refresh tokens that expire after 7 days. App passwords don't expire.)
- **Outlook / Microsoft 365 (incl. MIT):** this is new (patch 30). Pick the "Outlook / Office 365" preset, enter your
  address and click **Connect with Microsoft**. That signs you in at Microsoft (MFA etc. happen there), and
  Odysseus then uses IMAP/SMTP with an OAuth token (XOAUTH2).

### One-time setup for Microsoft (needed; I can't do it from the sandbox)
1. Go to https://entra.microsoft.com, open App registrations and choose New registration. Any name works. For
   supported account types, pick "Accounts in any organizational directory and personal Microsoft accounts".
2. Under Authentication → Add a platform → **Mobile and desktop applications**, set the redirect URI to
   `http://127.0.0.1:7001/api/email/oauth/microsoft/callback` and set **Allow public client flows = Yes**.
   No client secret is needed.
3. API permissions → Add → "APIs my organization uses" → **Office 365 Exchange Online** → Delegated →
   `IMAP.AccessAsUser.All` and `SMTP.Send`. (`offline_access`, `openid` and `email` get added automatically.)
4. On titan, put the Application (client) ID into `~/.config/odysseus/mail-oauth.env`:
   `MS_OAUTH_CLIENT_ID=<id>` (optionally also `MS_OAUTH_TENANT=mit.edu`). Then run `chmod 600` on it and
   `odysseus recreate`.

**Caveat for MIT (unverified):** many university tenants only let an admin approve third-party apps that ask for
mailbox access. If the Microsoft sign-in page says "Need admin approval", MIT IS&T has to approve your app
registration. If they won't, the fallback is forwarding MIT mail to a Gmail account. I can't check MIT's policy from
here.

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
- `titan-browser/files/odysseus-patches.py`: **patch 30**, 28 anchored `edit()`s plus a new test file. The diff is
  `odysseus-patches.py.diff`.
  - `routes/email/email_helpers.py`:
    - Microsoft token endpoint, refresh, and the id_token address. The refresh keeps Microsoft's rotated refresh
      token.
    - `_get_valid_oauth_token()` for both providers.
    - IMAP and SMTP sending use XOAUTH2 for `google` and `microsoft`.
    - The Outlook auth error now points to the new button.
  - `routes/email/email_routes.py`:
    - `/api/email/oauth/microsoft/authorize` and `/callback` (authorization code + **PKCE S256**). The verifier
      lives in an **encrypted HttpOnly SameSite=Lax cookie** scoped to the callback path and bound to the signed
      state's nonce, so only the browser that started the flow can finish it.
    - Same guards as Google: owner check, and the signed-in address must equal the account's configured username.
    - Tokens are encrypted at rest. Outlook hosts are auto-filled (IMAP 993 TLS, SMTP 587 STARTTLS).
    - "Test connection" handles Microsoft OAuth (host and port pinned to Office 365).
  - `static/js/settings.js`, `static/js/settings/oauthReturn.js`:
    - The Outlook preset has `oauth: 'microsoft'`, and the OAuth box in both account forms follows the provider.
    - When you edit a saved but not-yet-connected Office 365 account, the Microsoft box shows.
    - The Outlook note explains the setup, and the return banner names the provider.
    - Reminder emails can use Microsoft accounts.
  - `tests/test_email_microsoft_oauth.py`: 13 tests.
- `titan-browser/files/odysseus` (launcher, **not live in dev; runs only after promote**):
  - New optional `~/.config/odysseus/mail-oauth.env`, passed to the app container with `--env-file`.
  - The launcher refuses to start unless the file is chmod 600 and holds only `MS_OAUTH_*` / `GOOGLE_OAUTH_*`
    KEY=VALUE lines, so it can't be used to inject things like `LD_PRELOAD`.
  - The diff is `odysseus-launcher.diff`.

## Tested
- `tests.txt`: the 13 new tests pass. All of the repo's mail tests: 496 passed, 2 failed. The 2 failures are
  `test_email_library_module_graph_js.py`, which needs `playwright` (not installed). They fail identically on the
  unpatched tree (`preexisting_failures_unpatched_tree.txt`).
- The patch set applies to a clean `git worktree` of HEAD, a second run reports "already patched", and the result
  is byte-identical to /work/odysseus for every file (checked with cmp). The worktrees were removed afterwards.
- `launcher_config_check.txt`: the launcher's file check, on a good file, a non-allowed key, the wrong mode, a
  quoted value with a space, and a missing file.
- Live in the dev Odysseus (screenshots):
  - `shots/01-add-outlook-account.png`: Add account → Outlook preset. The Microsoft OAuth box replaces the password
    field, and the Outlook hosts are filled in.
  - `shots/03-edit-saved-outlook-account.png`: reopening the saved (unconnected) account shows "Connect with
    Microsoft".
  - `shots/02-connect-without-client-id.png` and `live_authorize_dev.txt`: clicking it in dev saves the account and
    hits the route, which refuses cleanly because dev has no `MS_OAUTH_CLIENT_ID`. The test account was deleted
    afterwards (`accounts_after_cleanup.json`).

## Not verified
- **A real sign-in at Microsoft / MIT.** The sandbox can't reach login.microsoftonline.com or Office 365, and there's
  no app registration yet. Token exchange, refresh and XOAUTH2 are tested against mocks of Microsoft's documented
  responses only.
- The redirect URI `http://127.0.0.1:7001/...`: Microsoft documents loopback http URIs as allowed for "Mobile and
  desktop" registrations. Not tried.
- Without a client ID, clicking the button shows a raw JSON error page. Google's button behaves the same upstream.
  It's a candidate for the error-cleanup work in Phase 3.

## Security notes
- Mail content is untrusted input for the agent (prompt injection). Odysseus's own email tools let the agent read
  mail and draft/send. Sending through Odysseus's tool approval stays as it is; nothing about approvals changed.
- The tokens give full IMAP and SMTP-send access to the mailbox. They're stored encrypted with Odysseus's key, in
  the same way as the Google tokens.
