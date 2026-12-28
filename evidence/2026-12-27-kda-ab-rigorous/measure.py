#!/usr/bin/env python3
"""KDA-checkpoint A/B, client side, one server arm.  measure.py LABEL OUTDIR
Phases (all serial, MAX_NUM_SEQS=1 server):
  sweep-cool  uncached prefill (unique cache_salt), 6 sizes 1K..56K x 3, max_tokens 1 -> TTFT
  heat        repeated 56K uncached prefills for HEAT_S seconds (TTFT of each -> throughput vs time/temperature)
  sweep-hot   same as sweep-cool
  logprobs    prompt_logprobs of 3 fixed natural texts (3K, 9K, 20K tokens), uncached: per-token logprob of the
              real next token -> compare arms (and arm vs its own repeat = noise floor)
  needle      2 hidden facts at 3 depths in 30K and 120K of text, thinking off, answer checked
Every request is logged with wall-clock start/end, so GPU temperature/clocks/throttle come from gpustats.csv later.
Resumable per phase (OUTDIR/LABEL.PHASE.json)."""
import json, os, sys, time, urllib.request, uuid, random
URL = "http://gpu:8000/v1"
LABEL, OUT = sys.argv[1], sys.argv[2]
HEAT_S = int(os.environ.get("HEAT_S", "600"))
MODEL = json.load(urllib.request.urlopen(URL + "/models"))["data"][0]["id"]
FILL = "Inventory note: bolts, washers, brackets and gaskets are counted by shelf and bin every evening. "
SIZES = (47, 110, 330, 660, 1320, 2640)          # ~1K, 2.3K, 7K, 14K, 28K, 56K tokens


def post(path, body, stream=False):
    req = urllib.request.Request(URL + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=1800)


def ttft(n_rep):
    body = {"model": MODEL, "max_tokens": 1, "temperature": 0, "stream": True, "stream_options": {"include_usage": True},
            "cache_salt": uuid.uuid4().hex,
            "messages": [{"role": "user", "content": f"[{uuid.uuid4().hex}] " + FILL * n_rep + "\nSay OK."}]}
    t0, first, usage = time.time(), None, None
    with post("/chat/completions", body) as r:
        for line in r:
            line = line.strip()
            if not line.startswith(b"data:") or line == b"data: [DONE]":
                continue
            ev = json.loads(line[5:])
            usage = ev.get("usage") or usage
            if first is None and any((c.get("delta") or {}).get(k) for c in ev.get("choices") or []
                                     for k in ("content", "reasoning_content", "reasoning")):
                first = time.time()
    t1 = time.time()
    return {"t0": t0, "t1": t1, "prompt_tokens": usage and usage["prompt_tokens"], "ttft_s": round((first or t1) - t0, 3)}


def phase(name, fn):
    p = f"{OUT}/{LABEL}.{name}.json"
    if os.path.exists(p):
        return
    print(f"[{LABEL}] {name} start {time.strftime('%H:%M:%S')}", flush=True)
    res = fn()
    json.dump(res, open(p, "w"), indent=1)
    print(f"[{LABEL}] {name} done", flush=True)


def sweep():
    rows = []
    for rep in range(3):
        for n in SIZES:
            r = ttft(n); r["rep"] = rep; rows.append(r)
            print(f"  {r['prompt_tokens']:>6} tok  {r['ttft_s']:6.2f} s", flush=True)
    return rows


def heat():
    rows, end = [], time.time() + HEAT_S
    while time.time() < end:
        r = ttft(SIZES[-1]); rows.append(r)
        print(f"  heat {r['prompt_tokens']} tok {r['ttft_s']:.2f} s ({r['prompt_tokens']/r['ttft_s']:.0f} tok/s)", flush=True)
    return rows


def texts():
    """Deterministic natural text: Odysseus's docs + sources, concatenated in sorted order."""
    out = []
    for root in ("/work/odysseus/docs", "/work/odysseus/src"):
        for dp, _, fs in sorted(os.walk(root)):
            for f in sorted(fs):
                if f.endswith((".md", ".py")):
                    try:
                        out.append(open(os.path.join(dp, f), encoding="utf-8").read())
                    except Exception:
                        pass
    return "\n\n".join(out)


def logprobs():
    corpus, res = texts(), []
    for chars in (11000, 33000, 75000):               # ~3K, 9K, 20K tokens
        body = {"model": MODEL, "prompt": corpus[:chars], "max_tokens": 1, "temperature": 0, "prompt_logprobs": 0,
                "cache_salt": uuid.uuid4().hex}
        t0 = time.time()
        d = json.load(post("/completions", body))
        c = d["choices"][0]
        lp = [None if x is None else next(iter(x.values()))["logprob"] for x in c["prompt_logprobs"]]
        res.append({"chars": chars, "t0": t0, "t1": time.time(), "n": len(lp), "token_ids": c["prompt_token_ids"],
                    "logprobs": lp})
        print(f"  logprobs {len(lp)} tokens", flush=True)
    return res


def needle():
    corpus, res, rnd = texts(), [], random.Random(7)
    facts = [("the vault code for project Heron", "4182-QX"), ("the ferry captain's middle name", "Ottoline")]
    for n_chars in (110000, 440000):                   # ~30K, ~120K tokens
        hay = corpus[:n_chars]
        for depth in (0.1, 0.5, 0.9):
            for q, a in facts:
                cut = hay.rfind("\n", 0, int(len(hay) * depth)) + 1
                doc = hay[:cut] + f"\nNOTE: {q} is {a}.\n" + hay[cut:]
                # GLM-5.3's template has no thinking switch (v1 sent enable_thinking=False: ignored, so 40 tokens ended
                # mid-thought). needle2: low effort, room to think, the answer is the final content.
                body = {"model": MODEL, "max_tokens": 4000, "temperature": 0, "cache_salt": uuid.uuid4().hex,
                        "reasoning_effort": "low",
                        "messages": [{"role": "user", "content": doc + f"\n\nQuestion: what is {q}? Answer with the value only."}]}
                t0 = time.time()
                d = json.load(post("/chat/completions", body))
                ans = d["choices"][0]["message"].get("content") or ""
                res.append({"chars": n_chars, "depth": depth, "q": q, "expect": a, "answer": ans.strip()[:80],
                            "ok": a.lower() in ans.lower(), "prompt_tokens": d["usage"]["prompt_tokens"],
                            "t0": t0, "t1": time.time()})
                print(f"  needle {d['usage']['prompt_tokens']} tok depth {depth}: {'OK' if res[-1]['ok'] else 'MISS'} {ans.strip()[:40]!r}", flush=True)
    return res


PH = {"sweep-cool": sweep, "heat": heat, "sweep-hot": sweep, "logprobs": logprobs, "needle2": needle}
for name in os.environ.get("PHASES", "sweep-cool heat sweep-hot logprobs needle2").split():
    phase(name, PH[name])
print(f"[{LABEL}] all phases done", flush=True)
