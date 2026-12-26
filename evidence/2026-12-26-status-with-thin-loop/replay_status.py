"""Replay recorded race streams through titan_status (patch 32). Run from /work/odysseus:
    python3 /work/evidence/2026-12-26-status-with-thin-loop/replay_status.py"""
import importlib.util, json, os, glob, collections, tempfile, time
os.environ["TITAN_STATUS_DIR"] = tempfile.mkdtemp()
spec = importlib.util.spec_from_file_location("ts", "src/titan_status.py"); S = importlib.util.module_from_spec(spec); spec.loader.exec_module(S)
def sse(ev): return f"data: {json.dumps(ev)}\n\n"
for run in ["20261224-225656-race-thin-glm53", "20261224-174105-race-odysseus-glm53"]:
    finals = collections.Counter(); covered = collections.Counter(); n = 0; worst = 0; bad = []
    for f in sorted(glob.glob(f"/work/evals/runs/{run}/*.r[0-9]/events.jsonl")):
        sid = f; S.start(sid); seen = set(); n += 1
        for line in open(f):
            ev = json.loads(line); ev.pop("t", None)
            if ev.get("type", "").startswith("_"): continue
            t = time.perf_counter(); S.observe(sid, sse(ev)); worst = max(worst, time.perf_counter() - t)
            seen.add(S._chats[sid]["state"])
        S.end(sid); finals[S._chats[sid]["state"]] += 1
        for s in seen: covered[s] += 1
        res = json.load(open(os.path.dirname(f) + "/result.json"))
        if res.get("tool_calls") and "tool" not in seen: bad.append(os.path.basename(os.path.dirname(f)))
    print(f"{run}: {n} streams; final state {dict(finals)}; streams that showed each state {dict(covered)}; tasks with tool calls but no 'tool' state: {bad}; slowest event {worst*1e6:.0f} us")
