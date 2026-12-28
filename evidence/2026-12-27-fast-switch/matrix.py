#!/usr/bin/env python3
"""glm53 start-time matrix (12-27 fast-switch work). Each cell = variant x page-cache state, REPS starts.
Variants:  N  = normal load (titan today)          C1 = preprocessed cache, 1 thread      C8 = cache, 8 threads
States:    cold = model files + cache files dropped from the page cache before the start
           warm = the files this variant reads are read into the page cache first (= they stayed cached, e.g. while
                  qwen4 ran)
           half = warm, then 50 % of those bytes dropped (whole files, largest first)
Per start: time to /v1/models, weights time, decode tok/s (3 runs), ~7K-token TTFT, RAM/VRAM before and after, the
page-cache share of what it reads. Results append to runs/resid2/matrix.jsonl; finished (cell, rep) are skipped.
All runs: frac 0.7 + KDA_CKPT=2, MAX_NUM_SEQS 1 (= the config heading for promote)."""
import json, os, re, subprocess, sys, time, urllib.request

REPS = int(os.environ.get("REPS", "3"))
OUT = "/work/evals/runs/resid2/matrix.jsonl"
MODEL = "/models/turboderp/GLM-5.3-Flash-exl3-3.05bpw"
WC = "/models-cc/wcache"
CELLS = [("N", "cold"), ("N", "warm"), ("C1", "cold"), ("C1", "warm"), ("C8", "cold"), ("C8", "warm"), ("C8", "half")]
ENV = {"N": [], "C1": [f"TITAN_WCACHE_DIR={WC}", "TITAN_WCACHE_THREADS=1"],
       "C8": [f"TITAN_WCACHE_DIR={WC}", "TITAN_WCACHE_THREADS=8"]}
COMMON = ["VLLM_SERVER_DEV_MODE=1", "EXL3_HYBRID_GPU_FRAC=0.7", "MAX_MODEL_LEN=245760", "KDA_CKPT=2", "MAX_NUM_SEQS=1"]


def peek(script, timeout=1800):
    with open("/work/.gpu-home/mx-cmd.sh", "w") as f:
        f.write(script + "\n")
    r = subprocess.run(["devctl", "gpu-exec", "sh", "/work/.gpu-home/mx-cmd.sh"], capture_output=True, text=True,
                       timeout=timeout, env=dict(os.environ, GPU_TIMEOUT=str(timeout)))
    return r.stdout


def stop():
    peek('pkill -f "harness/[p]roxy.py 8000"; pkill -f "[v]llm serve"; for i in $(seq 60); do '
         'pgrep -f "[v]llm serve|VLLM::" >/dev/null || break; sleep 2; done; pkill -9 -f "VLLM::|[v]llm serve"; sleep 5')


def mem():
    out = peek('nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | tr "\\n" " "; echo; '
               'free -m | awk "/Mem:/{print \\$3, \\$6, \\$7}"')
    lines = out.strip().splitlines()
    vram = [int(x) for x in lines[0].split()] if lines else []
    used, cache, avail = (int(x) for x in lines[1].split()) if len(lines) > 1 else (0, 0, 0)
    return {"vram_mb": vram, "ram_used_mb": used, "page_cache_mb": cache, "ram_avail_mb": avail}


def cached(d):
    out = peek(f"python3 /work/evals/residency/fcache.py status {d} 2>/dev/null | tail -1")
    for line in reversed(out.strip().splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)["cached_pct"]
            except ValueError:
                pass
    return None


def prepare(variant, state):
    reads = WC if variant != "N" else MODEL
    for d in (MODEL, WC):                                   # cold baseline for everything
        peek(f"python3 /work/evals/residency/fcache.py evict {d} 100 >/dev/null 2>&1")
    if state in ("warm", "half"):
        peek(f'find {reads} -type f -size +1M -exec cat {{}} + > /dev/null')
    if state == "half":
        peek(f"python3 /work/evals/residency/fcache.py evict {reads} 50 >/dev/null 2>&1")
    return {"model_cached_pct": cached(MODEL), "wcache_cached_pct": cached(WC), "reads": reads}


def speed():
    r = subprocess.run([sys.executable, "/work/evals/resid2/speed.py"], capture_output=True, text=True, timeout=900)
    dec = re.search(r"decode tok/s \(3 runs\): ([\d. ]+)", r.stdout)
    ttft = re.search(r"TTFT: ([\d.]+)", r.stdout)
    return {"decode_tok_s": [float(x) for x in dec.group(1).split()] if dec else None,
            "ttft_7k_s": float(ttft.group(1)) if ttft else None}


def start(name, variant):
    log = f"/work/gpu-logs/mx-{name}.log"
    t0 = time.time()
    subprocess.run(["devctl", "gpu-bg", f"mx-{name}", "env", *COMMON, *ENV[variant], "sh",
                    "/work/evals/servers/glm53-cc.sh"], capture_output=True)
    subprocess.run(["devctl", "gpu-bg", "proxy", "sh", "/work/evals/servers/proxy.sh"], capture_output=True)
    ok = False
    while time.time() - t0 < 1500:
        try:
            urllib.request.urlopen("http://gpu:8000/v1/models", timeout=3).read()
            ok = True
            break
        except Exception:  # noqa: BLE001
            pass
        if os.path.exists(log) and "Engine core initialization failed" in open(log, errors="replace").read():
            break
        time.sleep(1)
    ready = round(time.time() - t0, 1)
    text = open(log, errors="replace").read() if os.path.exists(log) else ""
    w = re.findall(r"Loading weights took ([\d.]+) seconds", text)
    hit = re.findall(r"weights ready in ([\d.]+) s", text)
    return ok, ready, {"weights_s": float(w[0]) if w else (max(map(float, hit)) if hit else None),
                       "cache_hit": bool(hit), "cache_miss": "cache miss" in text,
                       "init_engine_s": float(m.group(1)) if (m := re.search(r"init engine .*? took ([\d.]+) s", text)) else None}


def main():
    done = set()
    if os.path.exists(OUT):
        for line in open(OUT):
            d = json.loads(line)
            done.add((d["variant"], d["state"], d["rep"]))
    for rep in range(1, REPS + 1):                        # interleaved: every cell once, then again
        for variant, state in CELLS:
            if (variant, state, rep) in done:
                continue
            name = f"{variant}-{state}-{rep}"
            print(f"== {name} {time.strftime('%H:%M:%S')}", flush=True)
            stop()
            prep = prepare(variant, state)
            before = mem()
            ok, ready, info = start(name, variant)
            after = mem()
            sp = speed() if ok else {}
            row = {"variant": variant, "state": state, "rep": rep, "ok": ok, "ready_s": ready, **info, **sp,
                   **prep, "mem_before": before, "mem_after": after, "at": time.strftime("%Y-%m-%d %H:%M:%S")}
            with open(OUT, "a") as f:
                f.write(json.dumps(row) + "\n")
            print(json.dumps(row), flush=True)
    stop()


if __name__ == "__main__":
    main()
