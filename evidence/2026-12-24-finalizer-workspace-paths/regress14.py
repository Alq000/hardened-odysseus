import sys, json, glob, os, tomllib; sys.path.insert(0, "/work/odysseus")
import src.agent_evidence as ae
prompts = {}
for f in glob.glob("/work/evals/tasks/*.toml"):
    d = tomllib.load(open(f, "rb"))
    for t in d.get("task", [d]):
        if "id" in t: prompts[t["id"]] = t.get("prompt") or t.get("turns", [{}])[0].get("user", "") if isinstance(t.get("turns"), list) else t.get("prompt", "")
def decide():
    out = {}
    for f in sorted(glob.glob("/work/evals/runs/baseline-qwen4-all/*/events.jsonl")):
        tid = f.split("/")[-2].rsplit(".r", 1)[0]
        p = prompts.get(tid) or ""
        req = ae.infer_completion_requirements(p)
        te = [json.loads(l) for l in open(f)]; te = [e for e in te if e.get("type") == "tool_output"]
        d = ae.EvidenceLedger.from_tool_events(te, req).evaluate()
        out[f.split("/")[-2]] = (d.status.value, tuple(d.missing_artifacts), req.required_artifacts)
    return out
before = decide()
_alias, _changed = ae._titan_ws_alias, ae._titan_ws_changed
def alias(tool, command):
    t, c = _alias(tool, command)
    if t == "write_file" and t != tool:
        a = json.loads(c); p = a["path"]
        if p == "/work" or p.startswith("/work/"): a["path"] = "/workspace" + p[5:]
        c = json.dumps(a)
    return t, c
ae._titan_ws_alias = alias
ae._titan_ws_changed = lambda tool, out: ["/workspace" + p[5:] for p in _changed(tool, out)]
after = decide()
print(f"tasks with prompts: {sum(1 for k in before if before[k][2] or True)}; runs: {len(before)}; with required artifacts: {sum(1 for v in before.values() if v[2])}")
for k in before:
    if before[k][:2] != after[k][:2]:
        print(f"  CHANGED {k}: {before[k][0]} {list(before[k][1])} -> {after[k][0]} {list(after[k][1])}")
print("unchanged:", sum(1 for k in before if before[k][:2] == after[k][:2]))
print("blocked after:", [k for k, v in after.items() if v[0] == "blocked"])
for k in ("X01-tdd-parse-duration.r1","X01-tdd-parse-duration.r2"):
    f=f"/work/evals/runs/baseline-qwen4-all/{k}/events.jsonl"
    req=ae.infer_completion_requirements(prompts["X01-tdd-parse-duration"])
    te=[json.loads(l) for l in open(f)]; te=[e for e in te if e.get("type")=="tool_output"]
    d=ae.EvidenceLedger.from_tool_events(te, req).evaluate()
    print(k, d.status.value, "|", d.reason, "| verifier_required", req.verifier_required, req.verifier_commands)
