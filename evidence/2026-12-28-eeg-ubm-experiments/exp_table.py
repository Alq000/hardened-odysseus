#!/usr/bin/env python3
"""Table of results/ubm_exp.jsonl: per variant, per subject accuracy / pressed-correct / false presses per min at rest,
plus means. Same subjects and protocol for every row."""
import collections, json, sys
rows = [json.loads(l.replace("NaN", "null")) for l in open(sys.argv[1] if len(sys.argv) > 1 else "/work/eeg/results/ubm_exp.jsonl")]
g = collections.OrderedDict()
for r in rows:
    if "accuracy" in r:
        g.setdefault(r["pipeline"] + f" w{r['window']:g}", {})[r["subject"]] = r
subs = sorted({s for v in g.values() for s in v})
print("| variant | " + " | ".join(f"S{s} acc / pressed / FP/min" for s in subs) + " | mean acc | mean pressed | FP/min pooled (rest min) | fit s |")
print("|---|" + "---|" * (len(subs) + 4))
for k, v in g.items():
    cells = []
    for s in subs:
        r = v.get(s)
        fp = "n/a" if r is None or r["false_presses_per_min_rest"] is None else f"{r['false_presses_per_min_rest']:.0f}"
        cells.append("-" if r is None else f"{r['accuracy']:.2f} / {r['pressed_correct_frac']:.2f} / {fp}")
    rs = list(v.values())
    rm = sum(r["rest_minutes"] for r in rs)
    fp = sum((r["false_presses_per_min_rest"] or 0) * r["rest_minutes"] for r in rs) / rm if rm else float("nan")
    print(f"| {k} | " + " | ".join(cells) + f" | {sum(r['accuracy'] for r in rs)/len(rs):.3f} | "
          f"{sum(r['pressed_correct_frac'] for r in rs)/len(rs):.2f} | {fp:.1f} ({rm:.2f}) | "
          f"{sum(r['fit_s'] for r in rs)/len(rs):.0f} |")
