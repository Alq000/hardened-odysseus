# cc: Claude Code's sandbox image. Built FROM the reviewed Odysseus image (same Python packages for running
# Odysseus's tests, plus its Chromium and agent-browser for screenshots); adds Claude Code from Anthropic's signed
# apt repository (key fingerprint checked), git, tmux and a few tools. Built by `cc build`.
ARG BASE
FROM ${BASE}
USER root
RUN set -eu; \
    command -v apt-get >/dev/null || { echo "cc: the Odysseus image is not Debian-based - cc.Containerfile needs updating"; exit 1; }; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates curl gnupg git git-lfs tmux ripgrep less procps jq sqlite3 file patch make ffmpeg; \
    install -d -m 0755 /etc/apt/keyrings; \
    curl -fsSL https://downloads.claude.ai/keys/claude-code.asc -o /etc/apt/keyrings/claude-code.asc; \
    gpg --show-keys --with-colons /etc/apt/keyrings/claude-code.asc | grep -q '^fpr:::::::::31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE:$' \
      || { echo "cc: Claude Code signing key fingerprint MISMATCH - stopping"; exit 1; }; \
    echo "deb [signed-by=/etc/apt/keyrings/claude-code.asc] https://downloads.claude.ai/claude-code/apt/stable stable main" \
      > /etc/apt/sources.list.d/claude-code.list; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends claude-code; \
    rm -f /etc/apt/sources.list.d/claude-code.list; \
    apt-get clean; rm -rf /var/lib/apt/lists/*; \
    claude --version; command -v chromium; command -v agent-browser
COPY managed-settings.json /etc/claude-code/managed-settings.json
COPY cc_devctl /usr/local/bin/devctl
COPY cc_shot /usr/local/bin/shot
RUN chmod 755 /usr/local/bin/devctl /usr/local/bin/shot && chmod 644 /etc/claude-code/managed-settings.json \
    && printf 'set -g mouse off\nset -g history-limit 50000\nset -g status-right "cc sandbox"\n' > /etc/tmux.conf
ENV AGENT_BROWSER_EXECUTABLE_PATH=/usr/bin/chromium
ENTRYPOINT []
CMD ["sleep", "infinity"]
