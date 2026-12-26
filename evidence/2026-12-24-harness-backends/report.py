#!/usr/bin/env python3
"""Report for one run, or a paired comparison of two runs.

  python3 report.py runs/<A>                 success rate, time, tokens, cache, turns, errors (by category) + failures
  python3 report.py runs/<A> runs/<B>        paired comparison B vs A on the tasks both ran, 95% bootstrap intervals
  python3 report.py runs/<A> runs/<B> runs/<C>...   race: every arm vs A (paired, CIs) + per-category success
Writes report.md next to the run (or compare-<A>-vs-<B>.md in runs/).
"""
import collections, csv, datetime, glob, json, os, random, statistics as st, sys

GPU_CSV = os.environ.get("GPU_CSV", "/work/gpu-logs/gpustats.csv")
_GPU = None


def gpu_samples():
    """(unix time, power W, SM MHz, thermal slowdown, power cap) per GPU sample from the 5 s nvidia-smi log."""
    global _GPU
    if _GPU is None:
        _GPU = []
        try:
            for r in csv.reader(open(GPU_CSV)):
                r = [x.strip() for x in r]
                if len(r) < 14 or r[0] == "timestamp":
                    continue
                try:
                    t = datetime.datetime.strptime(r[0][:19], "%Y/%m/%d %H:%M:%S").timestamp()
                    _GPU.append((t, float(r[2].split()[0]), float(r[4].split()[0]),
                                 r[12] != "Not Active", r[11] != "Not Active"))
                except (ValueError, IndexError):
                    continue
        except OSError:
            pass
    return _GPU


def gpu_window(r):
    """GPU conditions while one task ran: result.json's mtime = end, minus wall time = start."""
    end = r.get("_end")
    if not end:
        return None
    xs = [g for g in gpu_samples() if end - r["wall_s"] - 2 <= g[0] <= end + 2]
    if not xs:
        return None
    n = len(xs)
    return {"W": sum(g[1] for g in xs) / n, "MHz": sum(g[2] for g in xs) / n,
            "thermal": 100.0 * sum(g[3] for g in xs) / n, "powercap": 100.0 * sum(g[4] for g in xs) / n}


def gpu_summary(res):
    ws = [w for w in (gpu_window(r) for r in res) if w]
    if not ws:
        return None
    return {k: mean([w[k] for w in ws]) for k in ws[0]} | {"tasks": len(ws)}


def load(run):
    res = []
    for f in sorted(glob.glob(os.path.join(run, "*", "result.json"))):
        r = json.load(open(f))
        r["_end"] = os.path.getmtime(f)
        res.append(r)
    return res


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def fmt(x, d=1):
    return "–" if x is None else (f"{x:.{d}f}" if isinstance(x, float) else str(x))


def table(rows, head):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(fmt(c) if not isinstance(c, str) else c for c in r) + " |" for r in rows]
    return "\n".join(out)


def summary_rows(res):
    groups = collections.defaultdict(list)
    for r in res:
        groups[r["category"]].append(r)
    groups["ALL"] = res
    rows = []
    for cat in sorted(groups, key=lambda c: (c == "ALL", c)):
        g = groups[cat]
        hits = sum(r.get("cache_hit_rate") is not None for r in g)
        rows.append([cat, len(g), 100.0 * mean([r["passed"] for r in g]), mean([r["wall_s"] for r in g]),
                     mean([r.get("agent_calls") for r in g]), mean([r.get("prompt_tokens") for r in g]),
                     mean([r.get("gen_tokens") for r in g]),
                     None if not hits else 100.0 * (sum(r.get("prompt_tokens", 0) * (r.get("cache_hit_rate") or 0) for r in g)
                                                     / max(1, sum(r.get("prompt_tokens", 0) for r in g if r.get("cache_hit_rate") is not None))),
                     mean([r["tool_calls"] for r in g]), sum(r["tool_errors"] for r in g),
                     sum(r.get("approvals_gate", 0) + r.get("approvals_odysseus", 0) for r in g),
                     sum(r.get("timed_out", False) for r in g)])
    return rows


def boot_ci(diffs, n=10000, seed=1):
    rnd = random.Random(seed)
    if not diffs:
        return None, None, None
    ms = sorted(mean([rnd.choice(diffs) for _ in diffs]) for _ in range(n))
    return mean(diffs), ms[int(0.025 * n)], ms[int(0.975 * n)]


def one(run):
    res = load(run)
    meta = json.load(open(os.path.join(run, "run.json")))
    lines = [f"# Eval report: {os.path.basename(run)}", "",
             f"model `{meta['served_model']}` (label {meta['model_label']}), {len(meta['tasks'])} tasks x "
             f"{meta['repeats']} repeats = {len(res)} runs, effort `{meta.get('effort') or 'Default'}`", "",
             table(summary_rows(res), ["category", "n", "success %", "wall s", "model calls", "prompt tok",
                                       "gen tok", "cache hit %", "tool calls", "tool errors", "approvals", "timeouts"]),
             "", "cache hit % = prompt tokens served from vLLM's prefix cache (token-weighted).", ""]
    g = gpu_summary(res)
    lines += ([f"GPU conditions during the tasks (both GPUs, 5 s samples, {g['tasks']} tasks): {g['W']:.0f} W avg, "
               f"SM {g['MHz']:.0f} MHz, thermal slowdown {g['thermal']:.0f}% of samples, power cap {g['powercap']:.0f}%.", ""]
              if g else ["GPU conditions: no gpustats samples for this run.", ""])
    lines += ["## Per task (all repeats)", ""]
    by = collections.defaultdict(list)
    for r in res:
        by[r["task"]].append(r)
    rows = []
    for t, g in by.items():
        gw = [w for w in (gpu_window(r) for r in g) if w]
        rows.append([t, f"{sum(r['passed'] for r in g)}/{len(g)}", mean([r["wall_s"] for r in g]),
                     mean([r.get("agent_calls") for r in g]), mean([r.get("prompt_tokens") for r in g]),
                     f"{mean([w['W'] for w in gw]):.0f} W / {mean([w['MHz'] for w in gw]):.0f}" if gw else "–",
                     " ".join(sorted({x for r in g for x in r["tools"]}))[:70]])
    lines += [table(rows, ["task", "pass", "wall s", "calls", "prompt tok", "GPU W / MHz", "tools used"]), "", "## Failures", ""]
    for r in res:
        if not r["passed"]:
            bad = [c for c in r["checks"] if not c["ok"]]
            lines.append(f"- **{r['task']}.r{r['repeat']}**: " + "; ".join(f"{c['check']} {json.dumps(c['detail'])[:120]}" for c in bad)
                         + f" — answer: {json.dumps((r['answer'] or '')[:200])}")
    md = "\n".join(lines) + "\n"
    open(os.path.join(run, "report.md"), "w").write(md)
    print(md)


def compare(a, b):
    ra, rb = load(a), load(b)
    ka = collections.defaultdict(list)
    kb = collections.defaultdict(list)
    for r in ra:
        ka[r["task"]].append(r)
    for r in rb:
        kb[r["task"]].append(r)
    common = sorted(set(ka) & set(kb))
    lines = [f"# Paired comparison: B = {os.path.basename(b)}  vs  A = {os.path.basename(a)}", "",
             f"{len(common)} tasks in both; per task the mean over repeats, then B - A; 95% bootstrap CI over tasks.", ""]
    rows = []
    for key, label, scale in (("passed", "success (pp)", 100.0), ("wall_s", "wall time (s)", 1.0),
                              ("prompt_tokens", "prompt tokens", 1.0), ("gen_tokens", "generated tokens", 1.0),
                              ("agent_calls", "model calls", 1.0), ("tool_errors", "tool errors", 1.0)):
        d = []
        for t in common:
            xa, xb = mean([r.get(key) for r in ka[t]]), mean([r.get(key) for r in kb[t]])
            if xa is not None and xb is not None:
                d.append(scale * (float(xb) - float(xa)))
        m, lo, hi = boot_ci(d)
        ma = mean([scale * float(mean([r.get(key) for r in ka[t]]) or 0) for t in common])
        mb = mean([scale * float(mean([r.get(key) for r in kb[t]]) or 0) for t in common])
        rows.append([label, ma, mb, m, f"[{fmt(lo)}, {fmt(hi)}]"])
    lines += [table(rows, ["metric", "A", "B", "B - A", "95% CI"]), ""]
    ga, gb = gpu_summary([r for t in common for r in ka[t]]), gpu_summary([r for t in common for r in kb[t]])
    if ga and gb:
        lines += [table([["avg power (W)", ga["W"], gb["W"]], ["avg SM clock (MHz)", ga["MHz"], gb["MHz"]],
                         ["thermal slowdown (% samples)", ga["thermal"], gb["thermal"]],
                         ["power cap (% samples)", ga["powercap"], gb["powercap"]]],
                        ["GPU conditions", "A", "B"]), ""]
        if abs(gb["MHz"] - ga["MHz"]) / ga["MHz"] > 0.03 or abs(gb["thermal"] - ga["thermal"]) > 15:
            lines += ["**GPU conditions differ between the runs (clock > 3% or thermal slowdown > 15 points): "
                      "time differences are partly hardware, not only the change under test.**", ""]
    else:
        lines += ["GPU conditions: no gpustats samples for one or both runs (can't rule out clock/thermal effects).", ""]
    flips = [(t, mean([r["passed"] for r in ka[t]]), mean([r["passed"] for r in kb[t]])) for t in common]
    lines += ["Tasks that changed:", ""] + [f"- {t}: {fmt(x*100,0)}% -> {fmt(y*100,0)}%" for t, x, y in flips if x != y]
    md = "\n".join(lines) + "\n"
    open(os.path.join(os.path.dirname(a), f"compare-{os.path.basename(a)}-vs-{os.path.basename(b)}.md"), "w").write(md)
    print(md)


RACE_METRICS = (("passed", "success (pp)", 100.0), ("wall_s", "wall time (s)", 1.0),
                ("prompt_tokens", "prompt tokens", 1.0), ("gen_tokens", "generated tokens", 1.0),
                ("agent_calls", "model calls", 1.0), ("tool_errors", "tool errors", 1.0))


def _by_task(res):
    k = collections.defaultdict(list)
    for r in res:
        k[r["task"]].append(r)
    return k


def race(runs):
    """N arms on the same task set: per-arm means and paired B-A vs the first run (the reference), 95% bootstrap
    CIs over tasks, plus per-category success. Writes race-<ref>-<n>arms.md next to the reference run."""
    arms = [(os.path.basename(r), _by_task(load(r))) for r in runs]
    common = sorted(set.intersection(*(set(k) for _, k in arms)))
    ref_name, ref = arms[0]
    lines = [f"# Race: {len(arms)} arms, reference A = {ref_name}", "",
             f"{len(common)} tasks in all arms; per task the mean over repeats; B - A paired over tasks, 95% bootstrap CI.", "",
             "Arms: " + ", ".join(f"`{n}` ({sum(len(k[t]) for t in common)} runs)" for n, k in arms), ""]
    head = ["metric"] + [n for n, _ in arms]
    rows = []
    for key, label, scale in RACE_METRICS:
        rows.append([label] + [mean([scale * float(mean([r.get(key) for r in k[t]]) or 0) for t in common]) for _, k in arms])
    lines += ["## Means", "", table(rows, head), ""]
    for n, k in arms[1:]:
        rows = []
        for key, label, scale in RACE_METRICS:
            d = []
            for t in common:
                xa, xb = mean([r.get(key) for r in ref[t]]), mean([r.get(key) for r in k[t]])
                if xa is not None and xb is not None:
                    d.append(scale * (float(xb) - float(xa)))
            m, lo, hi = boot_ci(d)
            rows.append([label, m, f"[{fmt(lo)}, {fmt(hi)}]", "yes" if lo is not None and (lo > 0 or hi < 0) else "no"])
        flips = [(t, mean([r["passed"] for r in ref[t]]), mean([r["passed"] for r in k[t]])) for t in common]
        lines += [f"## B = {n} vs A", "", table(rows, ["metric", "B - A", "95% CI", "CI excludes 0"]), "",
                  "Tasks that changed: " + (", ".join(f"{t} {fmt(x*100,0)}->{fmt(y*100,0)}%" for t, x, y in flips if x != y) or "none"), ""]
    cats = sorted({r.get("category", "?") for _, k in arms for t in common for r in k[t]})
    rows = [[c] + [mean([100.0 * r["passed"] for t in common for r in k[t] if r.get("category", "?") == c]) for _, k in arms] for c in cats]
    lines += ["## Success % per category", "", table(rows, ["category"] + [n for n, _ in arms]), ""]
    gs = [gpu_summary([r for t in common for r in k[t]]) for _, k in arms]
    if all(gs):
        lines += ["## GPU conditions", "", table([["avg power (W)"] + [g["W"] for g in gs], ["avg SM clock (MHz)"] + [g["MHz"] for g in gs],
                                                  ["thermal slowdown (% samples)"] + [g["thermal"] for g in gs]], head), ""]
    md = "\n".join(lines) + "\n"
    open(os.path.join(os.path.dirname(runs[0]), f"race-{ref_name}-{len(arms)}arms.md"), "w").write(md)
    print(md)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        one(os.path.abspath(sys.argv[1]))
    elif len(sys.argv) == 3:
        compare(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]))
    elif len(sys.argv) > 3:
        race([os.path.abspath(a) for a in sys.argv[1:]])
    else:
        sys.exit(__doc__)
