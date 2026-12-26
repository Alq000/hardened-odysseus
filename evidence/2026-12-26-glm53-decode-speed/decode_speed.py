#!/usr/bin/env python3
"""Decode speed of GLM-5.3-Flash from the eval proxy's request log (no extra GPU run).
Per request: generated tokens / (wall time - time to first byte); only long generations (>= 300 tokens),
HTTP 200, not overlapping another request.   usage: decode_speed.py PROXY_RUN_DIR [LABEL] ..."""
import glob, json, statistics as st, sys
args = sys.argv[1:]
for d, label in zip(args[0::2], args[1::2]):
    v = []
    for f in glob.glob(d.rstrip("/") + "/*/*.json"):
        try:
            r = json.load(open(f))
        except (OSError, ValueError):
            continue
        g = (r.get("counters") or {}).get("gen_tokens") or 0
        dt = (r.get("wall_s") or 0) - (r.get("ttfb_s") or 0)
        if g >= 300 and dt > 2 and r.get("status") == 200 and not r.get("overlap"):
            v.append(g / dt)
    v.sort()
    print(f"{label:28s} n={len(v):4d}  median {st.median(v):5.1f}  p10 {v[len(v)//10]:5.1f}  p90 {v[9*len(v)//10]:5.1f} tok/s")
