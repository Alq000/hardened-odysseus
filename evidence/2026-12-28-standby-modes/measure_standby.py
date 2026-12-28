#!/usr/bin/env python3
"""Standby modes for qwen4 (user plan 12-27, evidence/2026-12-28-standby-modes/PLAN.md), in the GPU workbench.

  python3 measure_standby.py qwen4 OUT.jsonl [--modes l1,l2,stop] [--reps 3]

The server must already run via `devctl gpu-bg qwen4 sh /work/evals/standby/qwen4-standby.sh` (dev endpoints +
--enable-sleep-mode, proxy on :8000). Steps (each result is one JSON line in OUT; finished steps are skipped on a
re-run, so an interrupted run resumes):
  base1, base2   logprobs of 2 fixed texts (+ the two give the noise floor), decode tok/s, TTFT, VRAM, RAM
  <mode>.<rep>   go to standby -> measure asleep -> wake/ready -> first answer, decode, logprobs vs base1
Modes:
  l1    POST /sleep?level=1 ; POST /wake_up
  l2    POST /sleep?level=2 ; POST /wake_up?tags=weights -> POST /collective_rpc reload_weights ->
        POST /wake_up?tags=kv_cache   (12-24 woke everything at once, so the KV cache blocked the reload)
  stop  kill the server (incl. VLLM:: workers) ; start it again ; wait for /v1/models
  l1e   like l1, but before waking the weights' backup is pushed out of RAM (fsync + POSIX_FADV_DONTNEED on the
        backup files): the worst case, e.g. after a game took the RAM. Needs the file backup (titan_sleep_file.py):
        STANDBY_START=/work/evals/standby/qwen4-standby-file.sh, STANDBY_BACKUP_DIR=<its TITAN_SLEEP_DIR>
With STANDBY_BACKUP_DIR set, every snapshot also records how much of the backup files is in RAM (mincore).
"Locked" RAM = growth of Unevictable / Mlocked in /proc/meminfo (pinned host memory can't be reclaimed or swapped).
"""
import argparse, json, os, statistics as st, subprocess, sys, time, urllib.request, uuid

URL = "http://gpu:8000"
START = ["devctl", "gpu-bg", "qwen4", "sh", os.environ.get("STANDBY_START", "/work/evals/standby/qwen4-standby.sh")]
BACKUP_DIR = os.environ.get("STANDBY_BACKUP_DIR", "")
FILL = "Inventory note: bolts, washers, brackets and gaskets are counted by shelf and bin every evening. "


def http(method, path, body=None, timeout=1800):
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(URL + path, data=data, method=method, headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:600], time.time() - t0
    except Exception as e:  # noqa: BLE001
        return 0, str(e)[:600], time.time() - t0


def wb(script):
    p = f"/work/.gpu-home/standby_{os.getpid()}.sh"
    open(p, "w").write("#!/bin/sh\n" + script + "\n")
    os.chmod(p, 0o755)
    r = subprocess.run(["devctl", "gpu-exec", "sh", p], capture_output=True, text=True, timeout=900)
    return r.stdout.replace("[exit code 0]", "").strip()


def backup_files():
    return sorted(os.path.join(BACKUP_DIR, f) for f in os.listdir(BACKUP_DIR)) if BACKUP_DIR and \
        os.path.isdir(BACKUP_DIR) else []


def resident():
    """(GiB of the backup files in the page cache, GiB total) via mincore(2) on a never-written private mapping."""
    import ctypes, mmap
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p]
    res = tot = 0
    for f in backup_files():
        n = os.path.getsize(f)
        if not n:
            continue
        with open(f, "rb") as fh:
            m = mmap.mmap(fh.fileno(), n, access=mmap.ACCESS_COPY)
        anchor = ctypes.c_char.from_buffer(m)
        vec = ctypes.create_string_buffer(-(-n // mmap.PAGESIZE))
        if libc.mincore(ctypes.c_void_p(ctypes.addressof(anchor)), ctypes.c_size_t(n), vec) == 0:
            res += sum(b & 1 for b in vec.raw) * mmap.PAGESIZE
        tot += n
        del anchor
        m.close()
    return round(res / 2**30, 2), round(tot / 2**30, 2)


def evict():
    """Push the backup files out of the page cache (written back first, so DONTNEED can drop them)."""
    for f in backup_files():
        fd = os.open(f, os.O_RDONLY)
        try:
            os.fsync(fd)
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)


def snapshot():
    """VRAM per card (MiB), server RSS (GiB), /proc/meminfo fields (GiB)."""
    out = wb("nvidia-smi --query-gpu=index,memory.used --format=csv,noheader,nounits; echo ---; "
             "ps -eo rss,args | awk '/[v]llm|VLLM::/ {s+=$1} END {print s+0}'; echo ---; "
             "grep -E '^(MemAvailable|MemFree|Cached|Unevictable|Mlocked|SwapFree):' /proc/meminfo")
    gpu, rss, mem = (out.split("---") + ["", "", ""])[:3]
    vram = {l.split(",")[0].strip(): int(l.split(",")[1]) for l in gpu.strip().splitlines() if "," in l}
    try:
        rss_g = round(int(rss.split()[-1]) / 1048576, 1)
    except (ValueError, IndexError):
        rss_g = None
    meminfo = {l.split()[0].rstrip(":"): round(int(l.split()[1]) / 1048576, 2) for l in mem.strip().splitlines()
               if len(l.split()) >= 2}
    snap = {"vram_mib": vram, "server_rss_gib": rss_g, "mem_gib": meminfo}
    if BACKUP_DIR:
        snap["backup_in_ram_gib"], snap["backup_total_gib"] = resident()
    return snap


def model_id():
    s, t, _ = http("GET", "/v1/models", timeout=10)
    return json.loads(t)["data"][0]["id"] if s == 200 else None


def wait_ready(limit=900):
    t0 = time.time()
    while time.time() - t0 < limit:
        if model_id():
            return time.time() - t0
        time.sleep(1)
    return None


def stream(msgs, mx):
    body = {"model": model_id(), "messages": msgs, "max_tokens": mx, "stream": True, "ignore_eos": True,
            "stream_options": {"include_usage": True}, "cache_salt": uuid.uuid4().hex,
            "chat_template_kwargs": {"enable_thinking": False}}
    r = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(body).encode(),
                               {"Content-Type": "application/json"})
    t0 = time.time(); first = last = None; n = 0
    with urllib.request.urlopen(r, timeout=600) as f:
        for line in f:
            if not line.startswith(b"data: {"):
                continue
            d = json.loads(line[6:])
            if d.get("usage"):
                n = d["usage"]["completion_tokens"]
            ch = d.get("choices") or []
            if ch and any(ch[0]["delta"].get(k) for k in ("content", "reasoning_content", "reasoning")):
                last = time.time(); first = first or last
    return (first or time.time()) - t0, n, (n - 1) / (last - first) if last and last > first else 0.0


def speed(runs=3):
    ttft_small = stream([{"role": "user", "content": "Say OK."}], 1)[0]
    dec = [round(stream([{"role": "user", "content": "Write a long story about a lighthouse keeper."}], 400)[2], 1)
           for _ in range(runs)]
    long_prompt = " ".join(f"Line {i}: the quick brown fox jumps over the lazy dog number {i}." for i in range(480))
    t0 = time.time(); stream([{"role": "user", "content": long_prompt + "\nSay OK."}], 1); ttft7k = time.time() - t0
    return {"ttft_small_s": round(ttft_small, 3), "ttft_7k_s": round(ttft7k, 2), "decode_tok_s": dec}


def logprobs():
    out = []
    for chars in (11000, 33000):                       # ~3K and ~9K tokens
        text = (FILL * (chars // len(FILL) + 1))[:chars]
        body = {"model": model_id(), "prompt": text, "max_tokens": 1, "temperature": 0, "prompt_logprobs": 0,
                "cache_salt": uuid.uuid4().hex}
        s, t, _ = http("POST", "/v1/completions", body, timeout=600)
        if s != 200:
            return {"error": f"HTTP {s}: {t[:200]}"}
        c = json.loads(t)["choices"][0]
        out.append({"ids": c["prompt_token_ids"],
                    "lp": [None if x is None else next(iter(x.values()))["logprob"] for x in c["prompt_logprobs"]]})
    return out


def lp_diff(a, b):
    """mean and max |logprob difference| over the same tokens (both texts)."""
    if not isinstance(a, list) or not isinstance(b, list):
        return None
    d = [abs(x - y) for ta, tb in zip(a, b) if ta["ids"] == tb["ids"]
         for x, y in zip(ta["lp"], tb["lp"]) if x is not None and y is not None]
    return {"n": len(d), "mean_abs": round(st.mean(d), 5) if d else None, "max_abs": round(max(d), 4) if d else None}


def stop_server():
    wb("pkill -f '[v]llm serve' ; pkill -f 'VLLM::' ; sleep 3 ; pkill -9 -f '[v]llm serve' ; pkill -9 -f 'VLLM::' ; "
       "true")
    for _ in range(60):
        if not model_id():
            break
        time.sleep(1)


def start_server():
    subprocess.run(START, capture_output=True, text=True, timeout=120)
    return wait_ready()


def standby(mode):
    """-> (record, ok). Goes to standby, measures, wakes, measures."""
    rec = {"before": snapshot()}
    t0 = time.time()
    if mode == "stop":
        stop_server(); rec["standby_status"] = "stopped"
    else:
        s, t, _ = http("POST", f"/sleep?level={2 if mode == 'l2' else 1}")
        rec["standby_status"] = s
        if s != 200:
            rec["standby_error"] = t[:300]
    rec["standby_s"] = round(time.time() - t0, 2)
    time.sleep(3)
    rec["asleep"] = snapshot()
    if mode == "l1e":
        t0 = time.time()
        evict()
        rec["evict_s"] = round(time.time() - t0, 2)
        rec["evicted"] = snapshot()
    t0 = time.time()
    if mode in ("l1", "l1e"):
        rec["wake"] = [http("POST", "/wake_up")[:2]]
    elif mode == "l2":
        rec["wake"] = [http("POST", "/wake_up?tags=weights")[:2]]
        rec["wake"].append(http("POST", "/collective_rpc", {"method": "reload_weights"})[:2])
        rec["wake"].append(http("POST", "/wake_up?tags=kv_cache")[:2])
    else:
        rec["wake"] = [("start", start_server())]
    rec["wake"] = [(s, str(t)[:300]) for s, t in rec["wake"]]
    rec["wake_s"] = round(time.time() - t0, 2)
    ok = all(s in (200, "start") for s, _ in rec["wake"]) and (mode != "stop" or rec["wake"][0][1] != "None")
    rec["ready_after_wake_s"] = round(wait_ready(120) or -1, 2)
    return rec, ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model"); ap.add_argument("out")
    ap.add_argument("--modes", default="l1,l2,stop"); ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()
    done = {}
    if os.path.exists(a.out):
        for line in open(a.out):
            r = json.loads(line); done[r["step"]] = r
    def write(r):
        with open(a.out, "a") as f:
            f.write(json.dumps(r) + "\n")
        done[r["step"]] = r
        print(r["step"], {k: v for k, v in r.items() if k in ("standby_s", "wake_s", "ok", "lp_vs_base1", "speed")},
              flush=True)
    if not model_id():
        sys.exit("server not up")
    for b in ("base1", "base2"):
        if b not in done:
            write({"step": b, "t": time.time(), "snap": snapshot(), "speed": speed(), "lp": logprobs()})
    noise = lp_diff(done["base1"]["lp"], done["base2"]["lp"])
    if "noise" not in done:
        write({"step": "noise", "lp_base1_vs_base2": noise})
    for mode in a.modes.split(","):
        for rep in range(1, a.reps + 1):
            step = f"{mode}.{rep}"
            if step in done:
                continue
            rec, ok = standby(mode)
            rec.update(step=step, t=time.time(), ok=ok)
            if ok:
                rec["speed"] = speed(runs=2)
                rec["lp"] = logprobs()
                rec["lp_vs_base1"] = lp_diff(done["base1"]["lp"], rec.pop("lp"))
            write(rec)
            if not ok:                                  # broken server: restart clean, don't repeat a broken mode
                stop_server(); start_server()
                break


if __name__ == "__main__":
    main()
