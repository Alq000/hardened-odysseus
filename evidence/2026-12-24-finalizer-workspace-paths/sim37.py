import sys, json, glob, re, tomllib; sys.path.insert(0, "/work/odysseus")
from pathlib import Path
import src.agent_evidence as ae
import src.agent_runtime.identity as idn
from src.agent_runtime.completion import completion_answer
prompts = {t["id"]: t.get("prompt", "") for t in tomllib.load(open("/work/evals/tasks/tasks.toml", "rb"))["task"]}
def streamed_final(evs):
    # text of the last model round (what the finalizer gets)
    rounds = {}
    for e in evs:
        if "delta" in e and "type" not in e and not e.get("thinking"):
            rounds.setdefault(e.get("round"), []).append(e["delta"])
    if not rounds: return ""
    return "".join(rounds[max(rounds, key=lambda r: (r is not None, r or 0))])
def run(tag, only):
    res = {}
    for f in sorted(glob.glob("/work/evals/runs/baseline-qwen4-all/*/events.jsonl")):
        k = f.split("/")[-2]; tid = k.rsplit(".r", 1)[0]
        req = ae.infer_completion_requirements(prompts.get(tid, ""))
        if not (req.required_artifacts or req.verifier_required): continue
        evs = [json.loads(l) for l in open(f)]
        L = ae.EvidenceLedger.from_tool_events([e for e in evs if e.get("type") == "tool_output"], req)
        d = L.evaluate(); ans, why = completion_answer(streamed_final(evs), L, d)
        res[k] = (d.status.value, ans)
        if k in only: print(f"--- {tag} {k}: {d.status.value} | {d.reason}\n{ans[:420]}\n")
    return res
SHOW = {"X01-tdd-parse-duration.r1", "W01-fibonacci.r1"}
before = run("BEFORE", SHOW)
def virt(p):
    p = str(p or "").strip()
    return "/workspace" + p[5:] if p == "/work" or p.startswith("/work/") else p
_m = ae._artifact_path_matches_required
ae._artifact_path_matches_required = lambda a, r, w="": _m(virt(a), virt(r), w)
_t = idn.is_test_command
def is_test(command):
    if _t(command): return True
    words = idn.executable_words(command)
    if not words or not re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", Path(words[0]).name): return False
    args = [a for a in words[1:] if a not in {"-I", "-S", "-s", "-E", "-B", "-u"}]
    return bool(args) and bool(re.fullmatch(r"(?:[\w./-]*/)?(?:test_[\w-]+|[\w-]+_test)\.py", args[0]))
idn.is_test_command = is_test; ae.is_test_command = is_test
after = run("AFTER", SHOW)
print("status changes:")
for k in before:
    if before[k][0] != after[k][0]: print(f"  {k}: {before[k][0]} -> {after[k][0]}")
print("incomplete-notice before:", sum('The task is incomplete' in v[1] for v in before.values()), "after:", sum('The task is incomplete' in v[1] for v in after.values()), "of", len(before))
