# Podman rules in the regression suite narrowed (decision 4)

The launcher tests had three podman "rules" and three known exceptions in the current code, all on the R1/R2/R3
question in NEEDS-KING. Verified on titan instead of asking:
- R1 ("a container joining a pod must not set --userns") and R2 ("keep-id + SETUID/SETGID caps needs --user"):
  `devctl rebuild` runs `odysseus recreate` (removes the dev pod) and then starts dev, which creates the pod fresh
  and runs the dev app with `--pod ody-dev --userns keep-id:uid=1000,gid=1000`, the caps and no --user. It came up
  and has served every dev session since (verification.txt: the rebuild log tail).
- R3 ("keep-id + CDI GPU fails in crun"): the cc-gpu workbench has used exactly that daily since 12-24.

Now:
- R1 flags only userns modes other than keep-id (auto/host/... joining a pod is still unverified, so still flagged);
- R2 is exempt when the container is told to run as exactly the keep-id uid (`-e PUID=<uid>`, nothing to drop);
- R3 is dropped.
Exceptions list: empty. The checker self-test covers each case. 34/34 launcher tests pass.
Files: tests/test_launchers.py only (no launcher behaviour changed).
