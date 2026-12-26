# Encrypted backup (decision 5, restic + KeePassXC) and a login for the dev Odysseus (decision 3)

Both are titan-side script changes: they reach titan only through `cc promote`. Not live anywhere yet.

## Backup: `odysseus backup` / `odysseus restore` (files/odysseus)
First plan: tar + age. Switched to **restic** (pacman: `restic`) after your "use existing tools if better" note,
because restic is clearly better here:
- incremental and deduplicated: daily backups only cost the changes;
- authenticated: a modified or forged backup is refused (age only encrypts, so anyone with the public key could
  have planted a fake archive);
- `restic check` verifies the backups; snapshots and retention are built in;
- KeePassXC works natively, via `RESTIC_PASSWORD_COMMAND=keepassxc-cli show -s -a Password <db.kdbx> <entry>`.

What a backup holds:
- always: Odysseus's data (chats, settings, memories, mail accounts; the Hugging Face cache is skipped),
  ~/.config/odysseus, your no-agent list, the gate's per-chat choices, the agent browser's vault, ChromaDB (volume export);
- `--browser`: also the agent browser's logins and cookies;
- `--work`: also the chats' environments.

How it works:
- the KeePassXC password is asked once, up front, before Odysseus is paused;
- the repository and password are checked first: a wrong password never pauses anything;
- the pod is paused while restic reads, for a consistent copy, and unpaused even if the backup fails;
- restic runs under `podman unshare`, so the app's files (owned by its container user) are read and restored with
  their owners.

Restore:
- refuses while Odysseus runs;
- restores into a fresh folder, then moves back only the paths a backup holds. Anything else in a snapshot is
  ignored (test: a planted ~/.ssh/authorized_keys is not placed);
- what was there before goes to ~/.local/share/odysseus-restore.<time>/old (nothing is deleted), and ChromaDB too.

Config `~/.config/odysseus/backup.env` (chmod 600, checked):
- only RESTIC_REPOSITORY / RESTIC_PASSWORD_COMMAND / RESTIC_PASSWORD_FILE lines;
- a plain RESTIC_PASSWORD line is refused.

## Dev login: `cc dev-login on|off` (files/cc, files/odysseus)
- `on` leaves ~/cc/dev/login-on and restarts dev; the launcher then starts the dev app with AUTH_ENABLED=true, like
  your real instance.
- The dev account database starts empty: the first visit shows Odysseus's "create admin account" page. I can create
  it over http://dev:7101 (POST /api/auth/setup), or you do it yourself.
- The dev data is empty and dev is bound to 127.0.0.2, so this only adds protection.
- Point: evals then run like your real setup. Today, with auth off, owner-bound tools (memory, notes, documents,
  vault) fail, so the evals can't test them.
- Needed afterwards (my side, after the running eval chain): the eval harness and my screenshot tools log in with a
  cookie.

## Tests (tests.txt)
New launcher tests, all pass:
- backup order: KeePassXC < pause < restic backup < unpause, and restic runs under podman unshare;
- the password and repository reach restic;
- the right paths and the huggingface exclude; --browser/--work are opt-in;
- the staging copy is removed afterwards;
- the pod is unpaused when restic fails;
- 3 config mistakes stop before anything runs;
- a wrong password never pauses;
- restore refuses while running;
- restore keeps the old state and ignores foreign paths;
- ChromaDB is swapped with the old volume saved;
- odd snapshot names are refused;
- dev-login: AUTH on in dev only, `on`/`off` restart dev, other words are refused.

Whole titan-browser suite: 185 passed, 1 skipped.

## Not verified
- **Real restic run:** the tests use a fake restic. I couldn't get a real restic binary into the sandbox (GitHub
  release downloads redirect to release-assets.githubusercontent.com, which isn't on the allow list; PyPI has only a
  placeholder package). The restic commands used (init, backup --tag --exclude, snapshots, check
  --read-data-subset, restore --target, cat config) are standard.
- **shellcheck:** not installed in the sandbox; `cc promote` runs it.
- **A real round trip on titan** (needs `sudo pacman -S restic` and the promote): `odysseus backup init`,
  `odysseus backup`, `odysseus backup check`, then a restore test into the real folders (it keeps the old state).

Files changed: files/odysseus (backup/restore + dev login line + usage), files/cc (dev-login + usage),
tests/test_launchers.py, tests/fakebin.py.
