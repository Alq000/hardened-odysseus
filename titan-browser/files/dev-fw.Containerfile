# dev-fw: installs the DEV Odysseus pod's firewall (dev_fw.py, mounted read-only) and exits. Same pinned base as ws-base.
FROM docker.io/library/python:3.14-slim@sha256:080b4f1282edb604b21e61dfca35d1d215ed6cd1c17de27ccfc34e6fadc4ee49
RUN apt-get update \
 && apt-get install -y --no-install-recommends nftables iproute2 \
 && rm -rf /var/lib/apt/lists/*
