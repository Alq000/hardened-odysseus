#!/usr/bin/env python3
"""apply PREREG.md's pass rule: validate.py runs/<serial> runs/<concurrent> N"""
import glob, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def load(run):
    out = {}
    for f in glob.glob(os.path.join(run, "*", "result.json")):
        r = json.load(open(f))
        gone = sum(1 for p in glob.glob(os.path.join(ROOT, "runs", "proxy", os.path.basename(run.rstrip("/")),
                                                     os.path.basename(os.path.dirname(f)), "*.json"))
                   if json.load(open(p)).get("status") == "client-gone")
        out[os.path.basename(os.path.dirname(f))] = dict(r, client_gone=gone)
    return out

s, c = load(sys.argv[1]), load(sys.argv[2])
cc = json.load(open(os.path.join(sys.argv[2], "run.json"))).get("concurrency")
want = int(sys.argv[3]) if len(sys.argv) > 3 else 2
if set(s) != set(c) or len(s) != 24 or cc != want:
    sys.exit(f"INVALID: keys differ or not 24 runs or concurrency {cc} != {want} (serial {len(s)}, concurrent {len(c)})")
tot = lambda d, f: sum(f(r) for r in d.values())
rows = [("passes", tot(s, lambda r: r["passed"]), tot(c, lambda r: r["passed"]), ">="),
        ("timeouts", tot(s, lambda r: r["timed_out"]), tot(c, lambda r: r["timed_out"]), "<="),
        ("tool errors", tot(s, lambda r: r["tool_errors"]), tot(c, lambda r: r["tool_errors"]), "<="),
        ("http errors+client-gone", tot(s, lambda r: r["http_errors"] + r["client_gone"]),
         tot(c, lambda r: r["http_errors"] + r["client_gone"]), "<=")]
ok = True
for name, a, b, op in rows:
    good = b >= a if op == ">=" else b <= a
    ok &= good
    print(f"{name:26s} serial {a:4d}  concurrent {b:4d}  rule concurrent {op} serial  {'ok' if good else 'FAIL'}")
for k in sorted(s):
    if s[k]["passed"] != c[k]["passed"]:
        print(f"  differs: {k}  serial {'PASS' if s[k]['passed'] else 'fail'}  concurrent {'PASS' if c[k]['passed'] else 'fail'}")
m = lambda d, f: sum(r[f] for r in d.values()) / len(d)
print(f"info: tokens/task serial {m(s,'prompt_tokens'):.0f}/{m(s,'gen_tokens'):.0f}  concurrent {m(c,'prompt_tokens'):.0f}/{m(c,'gen_tokens'):.0f}")
span = lambda d: sum(r["wall_s"] for r in d.values())
print(f"info: serial task-time sum {span(s)/3600:.2f} h (concurrent arm: see validate.sh's elapsed line)")
print("VALIDATION " + ("PASSED" if ok else "FAILED: stay serial"))
