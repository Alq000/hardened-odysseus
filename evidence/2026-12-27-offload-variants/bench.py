#!/usr/bin/env python3
"""Decode/TTFT bench for one server variant (serial, fixed prompts).  bench.py LABEL OUTDIR
- TTFT: 2 prompts (~8K, ~24K tokens), unique prefix so nothing is cached, max_tokens 1.
- Decode: 3 fixed prompts x 512 generated tokens (ignore_eos, temperature 0); tok/s over tokens 2..512.
- CPU expert pools: busy % of their cores during decode (/proc/stat is kernel-wide).
- Cache canary on a recorded agent request (cached vs bypassed must agree).
Writes OUTDIR/LABEL.json."""
import glob, json, os, sys, time, urllib.request, uuid
sys.path.insert(0, "/work/evals/harness")
import cache_canary  # noqa: E402
URL = "http://gpu:8000/v1"
LABEL, OUT = sys.argv[1], sys.argv[2]
MODEL = json.load(urllib.request.urlopen(URL + "/models"))["data"][0]["id"]
POOLS = [0, 1, 6, 7, 12, 13, 18, 19, 3, 4, 9, 10, 15, 16, 21, 22]   # titan's plan (glm53.log [glm53-host])
FILL = "Inventory note: bolts, washers, brackets and gaskets are counted by shelf and bin every evening. "
DECODE = ["Write a long, detailed technical explanation of how a four-stroke engine works, section by section.",
          "Write a detailed Python tutorial on building a command-line todo app with tests, with full code.",
          "Explain, step by step and at length, how TCP congestion control evolved from Tahoe to BBR.",
          # agent-like: re-emit a file with one small change (what coding agents do a lot; n-gram/MTP friendly)
          "Return the following Python file in full, unchanged except that every function gets a one-line docstring."
          " Output only the code.\n\n```python\n" + "\n".join(
              f"def step_{i}(state, value):\n    total = state.get('total', 0) + value * {i}\n"
              f"    state['total'] = total\n    state.setdefault('log', []).append(('step_{i}', value))\n"
              f"    return state\n" for i in range(40)) + "```"]


def stream(body):
    req = urllib.request.Request(URL + "/chat/completions", json.dumps(dict(body, stream=True,
                                 stream_options={"include_usage": True})).encode(), {"Content-Type": "application/json"})
    t0, first, last, usage, n = time.time(), None, None, None, 0
    with urllib.request.urlopen(req, timeout=600) as r:
        for line in r:
            line = line.strip()
            if not line.startswith(b"data:") or line == b"data: [DONE]":
                continue
            ev = json.loads(line[5:])
            if ev.get("usage"):
                usage = ev["usage"]
            for c in ev.get("choices") or []:
                d = c.get("delta") or {}
                if d.get("content") or d.get("reasoning_content") or d.get("reasoning"):
                    now = time.time()
                    first = first or now
                    last = now
                    n += 1
    return t0, first, last, usage, n


def cpu_busy():
    out = {}
    for line in open("/proc/stat"):
        p = line.split()
        if p[0].startswith("cpu") and p[0] != "cpu":
            v = list(map(int, p[1:8]))
            out[int(p[0][3:])] = (sum(v) - v[3] - v[4], sum(v))
    return out


res = {"label": LABEL, "model": MODEL, "at": time.time(), "ttft": [], "decode": []}
for n_rep in (110, 330):                                   # ~8K and ~24K tokens
    t0, first, _, u, _ = stream({"model": MODEL, "max_tokens": 1, "temperature": 0,
                                 "messages": [{"role": "user", "content": f"[{uuid.uuid4().hex}] " + FILL * n_rep + "\nSay OK."}]})
    res["ttft"].append({"prompt_tokens": u and u["prompt_tokens"], "ttft_s": round((first or time.time()) - t0, 3)})
    print("ttft", res["ttft"][-1], flush=True)
for p in DECODE:
    a = cpu_busy()
    t0, first, last, u, n = stream({"model": MODEL, "max_tokens": 512, "temperature": 0, "ignore_eos": True,
                                    "chat_template_kwargs": {"enable_thinking": False},
                                    "messages": [{"role": "user", "content": p}]})
    b = cpu_busy()
    gen = u["completion_tokens"] if u else n
    busy = sum(b[c][0] - a[c][0] for c in POOLS if c in a) / max(1, sum(b[c][1] - a[c][1] for c in POOLS if c in a))
    res["decode"].append({"prompt": DECODE.index(p), "gen": gen, "tok_s": round((gen - 1) / (last - first), 2) if last and first and last > first else None,
                          "wall_s": round(last - t0, 2) if last else None, "pool_busy": round(busy, 3)})
    print("decode", res["decode"][-1], flush=True)
reqs = sorted(glob.glob("/work/evals/runs/proxy/*/*/*.json"), key=os.path.getmtime)
req = next((json.load(open(f))["request"] for f in reversed(reqs[-400:]) if json.load(open(f)).get("request", {}).get("tools")), None)
healthy, info = cache_canary.check(URL, req) if req else (None, {})
res["canary"] = {"healthy": healthy, **{k: info.get(k) for k in ("cached_ok", "salted_ok")}}
res["canary_detail"] = {k: info.get(k) for k in ("expect", "cached", "salted")}   # 12-27: frac50 0/3+0/3 unexplained
if info.get("salted_ok", "1/").startswith("0/"):
    healthy = None; res["canary"]["healthy"] = None   # bypassed answers disagree with each other: inconclusive, not healthy
print("canary", res["canary"], flush=True)
rates = [d["tok_s"] for d in res["decode"][:3] if d["tok_s"]]   # the 3 prose prompts
res["decode_tok_s_median"] = sorted(rates)[len(rates) // 2] if rates else None
res["decode_tok_s_code"] = res["decode"][3]["tok_s"]
os.makedirs(OUT, exist_ok=True)
json.dump(res, open(os.path.join(OUT, LABEL + ".json"), "w"), indent=1)
print("SUMMARY", LABEL, "decode", res["decode_tok_s_median"], "code", res["decode_tok_s_code"], "ttft", [t["ttft_s"] for t in res["ttft"]], "canary", healthy)
