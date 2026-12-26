#!/usr/bin/env python3
"""Find the replayed request that breaks the prefix cache: idle reset, check, then send requests START..END one by
one (max_tokens 256) with a cache check after each; stop at the first confirmed corruption.
  python3 cachebug/find_trigger.py START END [--only]   (--only: reset before EACH request = which single request breaks it;
  --check-at 14,28 (check after that many requests) --dense-from K (check after every request from #K)
  --no-reset (fresh server: keep its state); --every N: check only after every N requests, so the canary's blocks can be evicted in between)"""
import json, os, sys, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "harness"))
import cache_canary, repro  # noqa: E402
URL = repro.URL


def reset():
    r = urllib.request.urlopen(urllib.request.Request(URL.rsplit("/v1", 1)[0] + "/reset_prefix_cache", b"", method="POST"), timeout=60)
    return r.status


def healthy(canary):
    ok, info = cache_canary.check(URL, canary, n=1, expect_tool="br_open")
    if not ok:
        ok, info = cache_canary.check(URL, canary, n=3, expect_tool="br_open")
    return ok, info


def main():
    a, b = int(sys.argv[1]), int(sys.argv[2]); only = "--only" in sys.argv
    every = int(sys.argv[sys.argv.index("--every") + 1]) if "--every" in sys.argv else 1
    at = {int(x) for x in sys.argv[sys.argv.index("--check-at") + 1].split(",")} if "--check-at" in sys.argv else set()
    dense = int(sys.argv[sys.argv.index("--dense-from") + 1]) if "--dense-from" in sys.argv else None
    noreset = "--no-reset" in sys.argv
    reqs = repro.traffic(); canary = cache_canary.first_request(repro.RUN)
    print("reset", "skipped" if noreset else reset(), "start healthy:", healthy(canary)[0], flush=True)
    for i in range(a, b + 1):
        if only:
            reset(); healthy(canary)                       # canary blocks cached again, like in the replay
        res = repro.send(reqs[i], 256)
        due = (i + 1 in at) or (dense is not None and i >= dense) if (at or dense is not None) else not (i - a + 1) % every
        if not due:
            print(f"#{i} sent ({res.get('t')} s)", flush=True); continue
        ok, info = healthy(canary)
        print(f"#{i} sent ({res.get('t')} s) -> {'ok' if ok else 'CORRUPTED'} cached {info['cached']}", flush=True)
        if not ok and not only:
            break


if __name__ == "__main__":
    main()
