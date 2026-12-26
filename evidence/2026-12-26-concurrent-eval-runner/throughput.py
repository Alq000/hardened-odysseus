#!/usr/bin/env python3
"""aggregate generation throughput with k simultaneous requests (k = 1,2,3), 3 trials each.
Distinct prompts per request (different chats don't share their tail). -> JSON lines + a summary."""
import json, sys, threading, time, urllib.request, uuid
URL = "http://gpu:8000/v1/chat/completions"
MODEL = json.load(urllib.request.urlopen("http://gpu:8000/v1/models"))["data"][0]["id"]
FILLER = ("The workshop log lists tools, parts and the order of each repair step. " * 220)   # ~3K tokens

def one(res, i):
    body = {"model": MODEL, "max_tokens": 400, "temperature": 0.6, "stream": False,
            "messages": [{"role": "user", "content": f"[{uuid.uuid4().hex}] {FILLER}\nWrite a detailed 500-word "
                                                     f"maintenance guide for machine #{i}."}]}
    t = time.time()
    r = json.load(urllib.request.urlopen(urllib.request.Request(URL, json.dumps(body).encode(),
                                                                {"Content-Type": "application/json"}), timeout=900))
    res.append({"gen": r["usage"]["completion_tokens"], "prompt": r["usage"]["prompt_tokens"], "s": time.time() - t,
                "details": r["usage"].get("prompt_tokens_details")})

summary = {}
for k in (1, 2, 3):
    rates = []
    for trial in range(3):
        res = []
        t0 = time.time()
        ths = [threading.Thread(target=one, args=(res, i)) for i in range(k)]
        [t.start() for t in ths]; [t.join() for t in ths]
        wall = time.time() - t0
        rate = sum(r["gen"] for r in res) / wall
        rates.append(rate)
        print(json.dumps({"k": k, "trial": trial, "wall_s": round(wall, 2), "agg_gen_tok_s": round(rate, 2), "reqs": res}), flush=True)
    summary[k] = sorted(rates)[1]                                  # median of 3
print("SUMMARY " + json.dumps({f"k{k}": round(v, 2) for k, v in summary.items()} |
                              {"x2": round(summary[2] / summary[1], 2), "x3_over_2": round(summary[3] / summary[2], 2)}))
