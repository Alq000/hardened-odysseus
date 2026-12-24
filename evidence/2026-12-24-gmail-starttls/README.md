# BACKLOG 1.7: Gmail via Google OAuth was set to smtp.gmail.com:587 with smtp_security="ssl"

- **Bug (upstream):** the Google OAuth callback fills in `smtp_host=smtp.gmail.com`, `smtp_port=587` for a new account
  but leaves `smtp_security` at the column default `"ssl"`. Implicit TLS against the STARTTLS port 587 fails, so
  sending mail from a freshly connected Gmail account fails. The Microsoft path (patch 30) already sets `"starttls"`.
- **Fix, patch 39:** one line, `row.smtp_security = "starttls"`, inside the same `if not row.smtp_host:` block.
  Accounts with SMTP settings already configured are untouched.
- **Tested:** test_titan_gmail_starttls.py (shipped with the patch) calls the real callback route with mocked
  Google responses and an in-memory DB.
  - With patch 39: 2 passed.
  - With patch 39's line removed: the 587 test fails, so the test catches the bug.
  - tests_patched_tree.txt: those 2 plus 61 upstream OAuth/email tests pass. The patch applies to a clean tree and a
    second run is idempotent.
- **Not tested:** a real Gmail send. That needs the user's account on titan, after promote.
