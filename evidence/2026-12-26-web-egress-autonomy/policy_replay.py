"""Replay every web_fetch / br_open the agent made in eval runs through titan patch 70's policy (as if the turn were
tainted, i.e. the strictest case) and count: would run without asking vs would ask. Also splits by whether Odysseus
asked for approval at the time."""
import json, sys, glob, os, collections
sys.path.insert(0, sys.argv[1])
os.environ["TITAN_WEB_AUTONOMY"] = "1"
from src import titan_egress as E
tot = collections.Counter(); asks = collections.defaultdict(list)
for run in sys.argv[2:]:
    for ev in sorted(glob.glob(os.path.join(run, "*", "events.jsonl"))):
        task = os.path.dirname(ev); st = E.EgressState()
        try:
            h = json.load(open(os.path.join(task, "history.json")))
            msgs = h if isinstance(h, list) else h.get("messages") or []
            st.observe_messages([m for m in msgs if isinstance(m, dict) and m.get("role") == "user"][:1])
        except Exception:
            pass
        for line in open(ev):
            try: e = json.loads(line)
            except ValueError: continue
            if e.get("type") != "tool_output": continue
            tool = str(e.get("tool") or ""); cmd = e.get("command") or ""
            if E.is_egress_tool(tool):
                was = "asked then" if (e.get("ask_user") or "approval" in str(e.get("output", ""))[:60].lower()) else "ran then"
                sec = st.secret_reason(tool, cmd)
                ok, why = (False, sec) if sec else st.decide(tool, cmd)
                now = "runs now" if ok is not False else "asks now"
                tot[(was, now)] += 1
                if ok is False and len(asks[why]) < 4:
                    asks[why].append(f"{os.path.basename(task)}: {E.tool_urls(tool, cmd)[:1]}")
            st.observe_tool_result(tool, e.get("output"))
for k, v in sorted(tot.items()): print(f"{v:5d}  {k[0]:10s} -> {k[1]}")
print("\nwhy it would ask (examples):")
for why, xs in asks.items(): print(" -", why, "\n     ", "\n      ".join(xs))
