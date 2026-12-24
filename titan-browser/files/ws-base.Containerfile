# ws-base: the shared base of every chat's workspace. Each chat's container adds only its own layer on top.
FROM docker.io/library/python:3.14-slim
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
