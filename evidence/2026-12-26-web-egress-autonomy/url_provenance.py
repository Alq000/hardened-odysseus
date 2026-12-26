"""How often did the agent fetch/open a URL it had already seen (user prompt, earlier tool output) vs a URL it made up?
Reads eval run folders (events.jsonl + history.json). Uses titan_egress's own URL extraction/normalisation."""
import json, sys, glob, os, collections
sys.path.insert(0, sys.argv[1])          # a tree with src/titan_egress.py
from src import titan_egress as E
tot = collections.Counter(); examples = collections.defaultdict(list)
for run in sys.argv[2:]:
    for ev in sorted(glob.glob(os.path.join(run, "*", "events.jsonl"))):
        task = os.path.dirname(ev)
        seen = set()
        try:
            h = json.load(open(os.path.join(task, "history.json")))
            msgs = h if isinstance(h, list) else h.get("messages") or h.get("history") or []
            for m in msgs:
                if isinstance(m, dict) and m.get("role") == "user":
                    seen.update(E.urls_in(m.get("content"))); break
        except Exception:
            pass
        for line in open(ev):
            try: e = json.loads(line)
            except ValueError: continue
            if e.get("type") != "tool_output": continue
            tool = str(e.get("tool") or "")
            if E.is_egress_tool(tool):
                for u in E.tool_urls(tool, e.get("command") or e.get("full_command") or ""):
                    n = E.normalize(u)
                    if n in seen: k = "seen"
                    else:
                        p = E.plain_navigation_problem(n)
                        k = "unseen-plain" if not p else "unseen-unusual"
                    k2 = k + (" (approval asked)" if e.get("ask_user") or "approval" in str(e.get("output",""))[:60].lower() else "")
                    tot[k2] += 1
                    if len(examples[k]) < 12: examples[k].append(f"{os.path.basename(task)} {tool.rsplit('__',1)[-1]} {n[:110]}")
            seen.update(E.urls_in(e.get("output")))
for k, v in sorted(tot.items()): print(f"{v:5d}  {k}")
for k, xs in examples.items():
    print("\n#", k); print("\n".join(xs))
