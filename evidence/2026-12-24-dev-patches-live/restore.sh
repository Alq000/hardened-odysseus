#!/bin/bash
# Restore /work/odysseus to a saved snapshot (the tree the glm53 baseline ran on): bash restore.sh [SNAPDIR]
set -euo pipefail
S=${1:-$(cat /work/snapshots/LATEST)}
cd "${ODY:-/work/odysseus}"
git status --short | grep '^??' | cut -c4- | while read -r f; do rm -rf -- "$f"; done
git checkout -- . && git apply --binary "$S/tracked.diff" && tar xzf "$S/untracked.tgz"
diff <(git diff HEAD --binary) "$S/tracked.diff" >/dev/null && echo "restored $S (tracked diff identical)"
