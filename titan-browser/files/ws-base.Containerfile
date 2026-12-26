# ws-base: the shared base of every chat's workspace. Each chat's container adds only its own layer on top.
# pinned 2026-12-26 (podman image inspect on titan); bump deliberately
FROM docker.io/library/python:3.14-slim@sha256:080b4f1282edb604b21e61dfca35d1d215ed6cd1c17de27ccfc34e6fadc4ee49
RUN apt-get update \
 && apt-get install -y --no-install-recommends git curl ca-certificates build-essential procps less nano jq \
      unzip xz-utils file \
      libtk8.6 libtcl8.6 xvfb xauth fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*
# Pinned versions with hashes (ws-base-requirements.txt); pip refuses anything else.
COPY ws-base-requirements.txt /tmp/ws-base-requirements.txt
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/ws-base-requirements.txt \
 && rm /tmp/ws-base-requirements.txt
WORKDIR /work
CMD ["sleep", "infinity"]
