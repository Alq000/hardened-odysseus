#!/usr/bin/env python3
"""Residency measurements for glm53/qwen4 in the GPU workbench (needs the GPUs to itself; nothing else running).

  python3 measure.py glm53|qwen4 [--steps cold,warm,l1,l2,evict] [--evict 0,20,50]

Each step writes JSON lines to /work/evals/residency/results-<model>-<stamp>.jsonl:
  cold   - evict 100% of the model files, start the server (dev mode), time to /v1/models + phases from the log
  warm   - restart with the files cached
  l1     - sleep level 1 / wake: times, VRAM and host RSS asleep, first-request time after wake
  l2     - sleep level 2 / wake + reload_weights, same numbers
  evict  - for each share: sleep L2, evict that share of the files, wake + reload (wake reads them back)
The server is started via devctl gpu-bg with residency/<model>-dev.sh (VLLM_SERVER_DEV_MODE=1); proxy.py on :8000
forwards every path to vLLM on :8001, so the dev endpoints are reached through http://gpu:8000 from here only.
"""
import argparse, json, os, re, subprocess, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "http://gpu:8000"
MODEL_DIR = {"glm53": "/models/turboderp/GLM-5.3-Flash-exl3-3.05bpw", "qwen4": "/models/Qwen4-35B-A3B-FP8"}
LOG = "/work/gpu-logs/{m}.log"


def http(method, path, body=None, timeout=1800):
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(URL + path, data=data, method=method, headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), time.time() - t0
    except Exception as e:  # noqa: BLE001
        return 0, str(e), time.time() - t0


def wb(script_body):
    """run a small shell script inside the workbench (devctl can't take args starting with '-')."""
    p = f"/work/.gpu-home/residency_{os.getpid()}.sh"
    open(p, "w").write("#!/bin/sh\n" + script_body + "\n")
    os.chmod(p, 0o755)
    out = subprocess.run(["devctl", "gpu-exec", "sh", p], capture_output=True, text=True, timeout=900).stdout
    return out.replace("[exit code 0]", "").strip()


def gpu_mem():
    out = wb("nvidia-smi --query-gpu=index,memory.used --format=csv,noheader,nounits")
    return {l.split(",")[0].strip(): int(l.split(",")[1]) for l in out.splitlines() if "," in l}


def host_rss_gib():
    out = wb("ps -eo rss,comm | awk '/python|vllm|VLLM/ {s+=$1} END {print s}'")
    try:
        return round(int(out.split()[-1]) / 1048576, 1)
    except (ValueError, IndexError):
        return None


def mem_avail_gib():
    out = wb("awk '/MemAvailable|^Cached/ {print $1, $2}' /proc/meminfo")
    d = {l.split()[0].rstrip(":"): int(l.split()[1]) for l in out.splitlines() if len(l.split()) == 2}
    return {k: round(v / 1048576, 1) for k, v in d.items()}


def fcache(cmd, m, pct=None):
    out = wb(f"python3 -I {HERE}/fcache.py {cmd} {MODEL_DIR[m]}" + (f" {pct}" if pct is not None else ""))
    return json.loads(out.splitlines()[-1])


def first_request():
    body = {"model": served(), "messages": [{"role": "user", "content": "Say OK."}], "max_tokens": 8,
            "temperature": 0, "chat_template_kwargs": {"enable_thinking": False}}
    st, txt, dt = http("POST", "/v1/chat/completions", body, timeout=900)
    return {"status": st, "seconds": round(dt, 2)}


_SERVED = None


def served():
    global _SERVED
    if not _SERVED:
        st, txt, _ = http("GET", "/v1/models", timeout=10)
        _SERVED = json.loads(txt)["data"][0]["id"]
    return _SERVED


PHASES = [("weights_s", r"Loading weights took ([\d.]+) seconds"),
          ("model_load_s", r"Model loading took [\d.]+ GiB memory and ([\d.]+) seconds"),
          ("compile_s", r"torch\.compile takes ([\d.]+) s"),
          ("graph_capture_s", r"Graph capturing finished in ([\d.]+) secs"),
          ("engine_init_s", r"init engine \(profile, create kv cache, warmup model\) took ([\d.]+) s"),
          ("model_init_s", r"Initializing model took ([\d.]+) seconds")]


def phases(log_text):
    out = {}
    for k, rx in PHASES:
        m = re.findall(rx, log_text)
        if m:
            out[k] = max(float(x) for x in m)
    return out


def start_server(m):
    wb("pkill -f vllm; pkill -f glm53-serve; pkill -f 'vllm serve'; sleep 5; true")
    open(LOG.format(m=m), "w").close() if os.path.exists(LOG.format(m=m)) else None
    t0 = time.time()
    subprocess.run(["devctl", "gpu-bg", m, "sh", f"{HERE}/{m}-dev.sh"], check=True, capture_output=True)
    global _SERVED
    _SERVED = None
    while time.time() - t0 < 2400:
        st, _, _ = http("GET", "/v1/models", timeout=5)
        if st == 200:
            break
        time.sleep(2)
    up = time.time() - t0
    log = open(LOG.format(m=m), errors="replace").read() if os.path.exists(LOG.format(m=m)) else ""
    return {"up_s": round(up, 1), **phases(log)}


def sleep_wake(level):
    r = {"level": level}
    st, txt, dt = http("POST", f"/sleep?level={level}")
    r["sleep_status"], r["sleep_s"] = st, round(dt, 2)
    time.sleep(3)
    r["vram_asleep_mib"], r["host_rss_asleep_gib"], r["mem_asleep"] = gpu_mem(), host_rss_gib(), mem_avail_gib()
    return r


def wake(level, r):
    t0 = time.time()
    st, txt, _ = http("POST", "/wake_up")
    r["wake_status"] = st
    if level == 2 and st == 200:
        st2, txt2, _ = http("POST", "/collective_rpc", {"method": "reload_weights"})
        r["reload_status"], r["reload_body"] = st2, txt2[:300]
    r["wake_total_s"] = round(time.time() - t0, 2)
    r["first_request_after_wake"] = first_request()
    r["vram_awake_mib"] = gpu_mem()
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model", choices=list(MODEL_DIR))
    ap.add_argument("--steps", default="cold,warm,l1,l2,evict")
    ap.add_argument("--evict", default="0,20,50")
    a = ap.parse_args()
    out = os.path.join(HERE, f"results-{a.model}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
    emit = lambda d: (open(out, "a").write(json.dumps(d) + "\n"), print(json.dumps(d), flush=True))
    steps = a.steps.split(",")
    emit({"step": "env", "model": a.model, "cache": fcache("status", a.model), "mem": mem_avail_gib()})
    if "cold" in steps:
        emit({"step": "cold", "evict": fcache("evict", a.model, 100), "cache_before": fcache("status", a.model),
              **start_server(a.model), "first_request": first_request(), "vram": gpu_mem(),
              "host_rss_gib": host_rss_gib()})
    if "warm" in steps:
        emit({"step": "warm", "cache_before": fcache("status", a.model), **start_server(a.model),
              "first_request": first_request(), "vram": gpu_mem(), "host_rss_gib": host_rss_gib()})
    if http("GET", "/v1/models", timeout=5)[0] != 200:
        emit({"step": "start", **start_server(a.model)})
    for lvl, name in ((1, "l1"), (2, "l2")):
        if name in steps:
            r = sleep_wake(lvl)
            emit({"step": name, **wake(lvl, r)})
    if "evict" in steps:
        for pct in [float(x) for x in a.evict.split(",")]:
            r = sleep_wake(2)
            r["evict"] = fcache("evict", a.model, pct)
            r["cache_before_wake"] = fcache("status", a.model)
            emit({"step": f"evict{int(pct)}", **wake(2, r)})
    emit({"step": "restart_compare", "cache_before": fcache("status", a.model), **start_server(a.model),
          "first_request": first_request()})
    print(f"results: {out}")


if __name__ == "__main__":
    main()
