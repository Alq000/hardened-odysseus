#!/usr/bin/env python3
"""Report for kdaab/run.sh.  analyze.py OUTDIR  -> markdown on stdout."""
import bisect, datetime, glob, json, os, statistics as st, sys
O = sys.argv[1]
ARMS = [a for a in ("F1", "K1", "F2", "K2", "C1", "F3", "C2") if os.path.exists(f"{O}/{a}.sweep-cool.json")]


def load_stats():
    rows = []
    for l in open("/work/gpu-logs/gpustats.csv"):
        p = [x.strip() for x in l.split(",")]
        if p[0].startswith("timestamp") or len(p) < 13:
            continue
        try:
            t = datetime.datetime.strptime(p[0], "%Y/%m/%d %H:%M:%S.%f").replace(tzinfo=datetime.timezone.utc).timestamp()
            rows.append((t, int(p[1]), float(p[9]), float(p[4].split()[0]), p[12] == "Active", float(p[2].split()[0])))
        except Exception:
            pass
    rows.sort()
    return rows


S = load_stats(); TS = [r[0] for r in S]


def gpu(t0, t1):
    w = S[bisect.bisect_left(TS, t0):bisect.bisect_right(TS, t1)] or S[max(0, bisect.bisect_left(TS, t0) - 2):bisect.bisect_left(TS, t0)]
    if not w:
        return {"tmax": None, "sm": None, "thr": None}
    return {"tmax": max(r[2] for r in w), "tmean": st.mean(r[2] for r in w), "sm": st.mean(r[3] for r in w),
            "thr": sum(r[4] for r in w) / len(w), "w": st.mean(r[5] for r in w)}


def J(a, ph):
    p = f"{O}/{a}.{ph}.json"
    return json.load(open(p)) if os.path.exists(p) else None


def fit(xs, ys):
    mx, my = st.mean(xs), st.mean(ys)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    return my - b * mx, b


def corr(xs, ys):
    return st.correlation(xs, ys) if len(xs) > 2 and len(set(xs)) > 1 else float("nan")


print("# KDA prefill checkpoints: A/B report\n")
print("Arms in order: " + ", ".join(ARMS) + " (F = frac 0.7, K = + KDA checkpoints (vLLM scheduler as is), C = + checkpoints + aligned middle chunks (KDA_CKPT=2); both MAX_MODEL_LEN 245760, MAX_NUM_SEQS 1)\n")
print("## Uncached prefill: TTFT (s), median of 3, with the hottest GPU's temperature\n")
sizes = None
for ph in ("sweep-cool", "sweep-hot"):
    print(f"### {ph}\n")
    tab = {}
    for a in ARMS:
        d = J(a, ph) or []
        for r in d:
            r.update(gpu(r["t0"], r["t1"]))
        by = {}
        for r in d:
            by.setdefault(r["prompt_tokens"] // 500 * 500, []).append(r)
        tab[a] = by
        sizes = sorted(set(sizes or []) | set(by))
    print("| ~tokens | " + " | ".join(f"{a} TTFT | {a} tok/s | {a} °C" for a in ARMS) + " |")
    print("|---|" + "---|---|---|" * len(ARMS))
    for s in sizes:
        cells = []
        for a in ARMS:
            rs = tab[a].get(s) or []
            if rs:
                m = st.median(r["ttft_s"] for r in rs); tok = st.median(r["prompt_tokens"] for r in rs)
                cells += [f"{m:.2f}", f"{tok / m:.0f}", f"{st.mean(r['tmax'] for r in rs if r['tmax']):.0f}"]
            else:
                cells += ["", "", ""]
        print(f"| {s} | " + " | ".join(cells) + " |")
    print()
    for a in ARMS:
        d = J(a, ph) or []
        if len(d) > 3:
            c, b = fit([r["prompt_tokens"] for r in d], [r["ttft_s"] for r in d])
            print(f"- {a}: TTFT ≈ {c:.2f} s + tokens / {1 / b:.0f} tok/s (linear fit over all sizes)")
    print()

print("## Heat phase: repeated ~56K uncached prefills\n")
print("| arm | n | tok/s first 3 | tok/s last 3 | GPU °C first→last | SM MHz first→last | thermal-slowdown share | corr(tok/s, °C) |")
print("|---|---|---|---|---|---|---|---|")
pool = []
for a in ARMS:
    d = J(a, "heat") or []
    for r in d:
        r.update(gpu(r["t0"], r["t1"])); r["tps"] = r["prompt_tokens"] / r["ttft_s"]
        pool.append((a[0], r))
    if len(d) >= 6:
        f, l = d[:3], d[-3:]
        print(f"| {a} | {len(d)} | {st.mean(r['tps'] for r in f):.0f} | {st.mean(r['tps'] for r in l):.0f} | "
              f"{st.mean(r['tmax'] for r in f):.0f}→{st.mean(r['tmax'] for r in l):.0f} | "
              f"{st.mean(r['sm'] for r in f):.0f}→{st.mean(r['sm'] for r in l):.0f} | "
              f"{st.mean(r['thr'] for r in d):.2f} | {corr([r['tmax'] for r in d], [r['tps'] for r in d]):+.2f} |")
print()
# all 56K requests (sweeps + heat): tok/s vs temperature within each arm type
for k in ("F", "K"):
    rs = [r for kk, r in pool if kk == k]
    for a in ARMS:
        if a[0] == k:
            for ph in ("sweep-cool", "sweep-hot"):
                rs += [r for r in (J(a, ph) or []) if r["prompt_tokens"] > 40000 and r.update(gpu(r["t0"], r["t1"])) is None
                       and r.setdefault("tps", r["prompt_tokens"] / r["ttft_s"])]
    if len(rs) > 3:
        c, b = fit([r["tmax"] for r in rs], [r["tps"] for r in rs])
        print(f"- {k} arms, all ~56K prefills (n={len(rs)}): {min(r['tmax'] for r in rs):.0f}-{max(r['tmax'] for r in rs):.0f} °C, "
              f"slope {b:+.1f} tok/s per °C, corr {corr([r['tmax'] for r in rs], [r['tps'] for r in rs]):+.2f}, "
              f"tok/s median {st.median(r['tps'] for r in rs):.0f}")
print()

print("## Correctness: prompt logprobs (same text, uncached), mean |Δ logprob| per token\n")
L = {a: J(a, "logprobs") for a in ARMS if J(a, "logprobs")}
pairs = [(x, y) for i, x in enumerate(L) for y in list(L)[i + 1:]]
print("| pair | kind | " + " | ".join(f"text {i + 1} ({len(L[next(iter(L))][i]['logprobs'])} tok)" for i in range(len(L[next(iter(L))]))) + " | max |Δ| | top-1 agree |" if L else "")
if L:
    print("|---|---|" + "---|" * (len(L[next(iter(L))]) + 2))
for x, y in pairs:
    kind = "same setting (noise)" if x[0] == y[0] else f"{x[0]} vs {y[0]}"
    cells, mx, agree = [], 0, []
    for tx, ty in zip(L[x], L[y]):
        assert tx["token_ids"] == ty["token_ids"]
        d = [abs(a - b) for a, b in zip(tx["logprobs"], ty["logprobs"]) if a is not None and b is not None]
        cells.append(f"{st.mean(d):.4f}"); mx = max(mx, max(d))
        agree.append(sum(1 for a, b in zip(tx["logprobs"], ty["logprobs"]) if a is not None and b is not None
                         and (a > -0.693) == (b > -0.693)) / len(d))
    print(f"| {x}-{y} | {kind} | " + " | ".join(cells) + f" | {mx:.2f} | {st.mean(agree) * 100:.2f} % |")
print("\n(top-1 agree = both arms put the real next token above / below p = 0.5 alike)\n")

print("## Long-context retrieval (needles, reasoning_effort low, max_tokens 4000)\n")
for a in ARMS:
    d = J(a, "needle2") or []
    if d:
        by = {}
        for r in d:
            by.setdefault(r["prompt_tokens"] // 10000 * 10, []).append(r["ok"])
        print(f"- {a}: " + ", ".join(f"~{k}K: {sum(v)}/{len(v)}" for k, v in sorted(by.items()))
              + ("" if all(r["ok"] for r in d) else "  misses: " + "; ".join(f"{r['prompt_tokens']} d{r['depth']} {r['answer']!r}" for r in d if not r["ok"])))
print()
for a in ARMS:
    try:
        ld, rd = int(open(f"{O}/{a}.load_start").read()), int(open(f"{O}/{a}.ready").read())
        print(f"- {a}: server load {rd - ld} s")
    except Exception:
        pass
