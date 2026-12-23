#!/usr/bin/env python3
"""vision_fetch.py OUT.safetensors - download ONLY the vision tower of the original GLM-5.3-Flash (BF16, ~1 GiB)
from Hugging Face, byte-exact, using range requests into the shard that holds it.

The EXL3 checkpoint stores the vision tower quantized (trellis/suh/svh), which this vLLM build can't load; the
original BF16 weights are what the vision code expects. The repo revision is pinned (resolved once, recorded in the
file's metadata) and every tensor is checked against the shard header (dtype, shape, byte length)."""
import json, os, struct, sys, time, urllib.request

REPO = "zai-org/GLM-5.3-Flash"
DT = {"BF16": 2, "F16": 2, "F32": 4}


def fetch(url, rng=None, tries=5):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "glm53-vision-fetch"})
            if rng:
                req.add_header("Range", f"bytes={rng[0]}-{rng[1]}")
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            if rng and len(data) != rng[1] - rng[0] + 1:
                raise IOError(f"short read {len(data)} of {rng[1] - rng[0] + 1}")
            return data
        except Exception as e:
            if i == tries - 1:
                raise
            print(f"  retry ({e})", flush=True)
            time.sleep(3 * (i + 1))


def main(out):
    sha = json.loads(fetch(f"https://huggingface.co/api/models/{REPO}"))["sha"]
    base = f"https://huggingface.co/{REPO}/resolve/{sha}/"
    print(f"{REPO} at revision {sha}")
    idx = json.loads(fetch(base + "model.safetensors.index.json"))["weight_map"]
    names = sorted(k for k in idx if k.startswith("model.visual."))
    shards = sorted({idx[k] for k in names})
    if not names or len(shards) != 1:
        sys.exit(f"unexpected layout: {len(names)} vision tensors in {shards}")
    shard = shards[0]
    n = struct.unpack("<Q", fetch(base + shard, (0, 7)))[0]
    head = json.loads(fetch(base + shard, (8, 8 + n - 1)))
    start = 8 + n
    metas = []
    for k in names:
        m = head[k]
        a, b = m["data_offsets"]
        numel = 1
        for d in m["shape"]:
            numel *= d
        if m["dtype"] not in DT or b - a != numel * DT[m["dtype"]]:
            sys.exit(f"{k}: header says {m['dtype']} {m['shape']} but {b - a} bytes")
        metas.append((k, m["dtype"], m["shape"], start + a, start + b))
    total = sum(e - s for *_, s, e in metas)
    print(f"{len(metas)} tensors, {total / 2**30:.2f} GiB from {shard}")
    # merge byte ranges that touch, so the download is a few large requests
    spans = []
    for k, _, _, s, e in sorted(metas, key=lambda x: x[3]):
        if spans and s <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], e)
        else:
            spans.append([s, e])
    blob = {}
    got = 0
    for s, e in spans:
        pos = s
        while pos < e:                                  # 64 MiB pieces, each retried on its own
            end = min(e, pos + (64 << 20))
            blob[pos] = fetch(base + shard, (pos, end - 1))
            got += end - pos
            print(f"\r  {got / 2**30:.2f} / {total / 2**30:.2f} GiB", end="", flush=True)
            pos = end
    print()

    def read(s, e):
        out_b = bytearray()
        for p in sorted(blob):
            q = p + len(blob[p])
            if q <= s or p >= e:
                continue
            out_b += blob[p][max(s, p) - p:min(e, q) - p]
        return bytes(out_b)
    header, off, parts = {"__metadata__": {"source": f"{REPO}@{sha}", "shard": shard}}, 0, []
    for k, dt, shape, s, e in metas:
        data = read(s, e)
        if len(data) != e - s:
            sys.exit(f"{k}: got {len(data)} bytes, expected {e - s}")
        header[k] = {"dtype": dt, "shape": shape, "data_offsets": [off, off + len(data)]}
        parts.append(data)
        off += len(data)
    hj = json.dumps(header, separators=(",", ":")).encode()
    hj += b" " * ((8 - len(hj) % 8) % 8)
    tmp = out + ".part"
    with open(tmp, "wb") as f:
        f.write(struct.pack("<Q", len(hj)))
        f.write(hj)
        for p in parts:
            f.write(p)
    os.replace(tmp, out)
    print(f"wrote {out} ({os.path.getsize(out) / 2**30:.2f} GiB)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: vision_fetch.py OUT.safetensors")
    main(sys.argv[1])
