#!/usr/bin/env python3
"""Reproduce the glm53 prefix-cache corruption: replay logged eval traffic against the model server at full speed
and run a cache check (same request cached vs cache_salt) every few minutes; stop at the first confirmed mismatch.
Survives interrupts: progress in OUT/state.json, rerun the same command to continue.

  python3 repro.py ARM --hours 2 [--max-tokens 256] [--concurrency 1] [--abort-frac 0] [--check-min 5]
Writes /work/evals/cachebug/out/ARM/{checks.jsonl,requests.jsonl,state.json,summary.json}."""
import argparse, glob, json, os, random, sys, threading, time, urllib.request, uuid
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "harness"))
import cache_canary  # noqa: E402

RUN = "<glm53-baseline-run>"
URL = "http://gpu:8000/v1"


def traffic():
    """The run's own agent requests in time order (no canaries, no salted, no background/foreign)."""
    reqs = []
    for f in glob.glob(os.path.join(ROOT, "runs", "proxy", RUN, "**", "*.json"), recursive=True):
        if "/_canary" in f:
            continue
        try:
            d = json.load(open(f))
        except Exception:
            continue
        r = d.get("request") or {}
        if r.get("cache_salt") or str(d.get("status")) != "200" or not r.get("messages"):
            continue
        reqs.append((float(d["t_start"]), r))
    reqs.sort(key=lambda x: x[0])
    return [r for _, r in reqs]


def send(req, max_tokens, abort_after=None):
    body = dict(req)
    body["max_tokens"] = min(int(body.get("max_tokens") or max_tokens), max_tokens)
    body["stream"] = True
    body["stream_options"] = {"include_usage": True}
    t0 = time.time(); n = 0
    r = urllib.request.Request(URL + "/chat/completions", json.dumps(body).encode(),
                               {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=900) as resp:
            for line in resp:
                n += 1
                if abort_after and time.time() - t0 > abort_after:
                    return {"aborted": True, "t": round(time.time() - t0, 1), "lines": n}   # client goes away
        return {"ok": True, "t": round(time.time() - t0, 1), "lines": n}
    except Exception as e:
        return {"error": str(e)[:200], "t": round(time.time() - t0, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("arm"); ap.add_argument("--hours", type=float, default=2.0)
    ap.add_argument("--max-tokens", type=int, default=256); ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--abort-frac", type=float, default=0.0); ap.add_argument("--check-min", type=float, default=5.0)
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    out = os.path.join(HERE, "out", a.arm); os.makedirs(out, exist_ok=True)
    st_path = os.path.join(out, "state.json")
    st = json.load(open(st_path)) if os.path.exists(st_path) else {"i": 0, "elapsed": 0.0, "sent": 0, "args": vars(a)}
    reqs = traffic()
    canary = cache_canary.first_request(RUN)
    print(f"[{a.arm}] {len(reqs)} logged requests, resume at #{st['i']}, {st['elapsed'] / 60:.0f} min done", flush=True)
    lock = threading.Lock(); stop = threading.Event()
    rnd = random.Random(st["i"])

    def worker():
        while not stop.is_set():
            with lock:
                i = st["i"]; st["i"] += 1
            req = reqs[i % len(reqs)]
            abort = rnd.uniform(2, 20) if a.abort_frac and rnd.random() < a.abort_frac else None
            res = send(req, a.max_tokens, abort)
            with lock:
                st["sent"] += 1
                with open(os.path.join(out, "requests.jsonl"), "a") as f:
                    f.write(json.dumps({"at": time.time(), "i": i, **res}) + "\n")

    seg0 = time.time(); base = st["elapsed"]
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(a.concurrency)]  # noqa
    for t in threads:
        t.start()
    verdict = "no corruption within the time limit"
    try:
        while True:
            time.sleep(a.check_min * 60)
            with lock:
                st["elapsed"] = base + time.time() - seg0
                json.dump(st, open(st_path, "w"))
            ok, info = cache_canary.check(URL, canary, n=1, expect_tool="br_open")
            if not ok:                                   # confirm with 3+3 before calling it
                ok, info = cache_canary.check(URL, canary, n=3, expect_tool="br_open")
            rec = {"at": time.time(), "min": round(st["elapsed"] / 60, 1), "sent": st["sent"], "healthy": ok, **info}
            with open(os.path.join(out, "checks.jsonl"), "a") as f:
                f.write(json.dumps(rec) + "\n")
            print(f"[{a.arm}] {rec['min']} min, {st['sent']} requests: {'ok' if ok else 'CORRUPTED'} "
                  f"(cached {info['cached_ok']}, bypassed {info['salted_ok']})", flush=True)
            if not ok:
                verdict = f"CORRUPTED after {rec['min']} min / {st['sent']} requests"
                stop.set()
                for t in threads:                        # vLLM refuses a reset while blocks are in use - but still
                    t.join(timeout=900)                  # answers 200 - so wait until the load is really idle
                time.sleep(5)
                try:                                     # does dropping the prefix cache fix it? (dev mode only)
                    rr = urllib.request.urlopen(urllib.request.Request(URL.rsplit("/v1", 1)[0] + "/reset_prefix_cache",
                                                                       b"", method="POST"), timeout=60)
                    reset = f"reset_prefix_cache (idle) HTTP {rr.status}"
                except Exception as e:
                    reset = f"reset_prefix_cache failed: {e}"
                ok2, info2 = cache_canary.check(URL, canary, n=3, expect_tool="br_open")
                with open(os.path.join(out, "checks.jsonl"), "a") as f:
                    f.write(json.dumps({"at": time.time(), "after_reset": True, "reset": reset, "healthy": ok2, **info2}) + "\n")
                verdict += f"; after {reset}: {'HEALTHY' if ok2 else 'still corrupted'} (cached {info2['cached_ok']})"
                break
            if st["elapsed"] >= a.hours * 3600:
                break
    finally:
        stop.set()
        with lock:
            st["elapsed"] = base + time.time() - seg0
            json.dump(st, open(st_path, "w"))
    json.dump({"arm": a.arm, "verdict": verdict, "minutes": round(st["elapsed"] / 60, 1), "requests": st["sent"],
               "args": vars(a)}, open(os.path.join(out, "summary.json"), "w"), indent=1)
    print(f"[{a.arm}] {verdict}", flush=True)


if __name__ == "__main__":
    main()
