#!/usr/bin/env python3
"""Timeline of every model request the eval proxy saw for a run (incl. _superseded/_canary), flagging requests that
did not come from the eval task they are filed under: no tools (Odysseus background: titles, memory extraction,
compaction...), a first user message that isn't the task prompt (someone chatting in the UI), or overlap.
   python3 forensics.py RUN [--from HH:MM --to HH:MM]"""
import glob, json, os, re, sys, time, tomllib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
run = sys.argv[1]
tasks = {t["id"]: t for t in tomllib.load(open(os.path.join(ROOT, "tasks", "tasks.toml"), "rb"))["task"]}

def parse(raw):
    th = ct = ""; tools = []; fin = None
    for line in (raw or "").splitlines():
        if not line.startswith("data: ") or line.strip() == "data: [DONE]":
            continue
        try:
            d = json.loads(line[6:])
        except ValueError:
            continue
        for c in d.get("choices", []):
            dl = c.get("delta", {})
            th += dl.get("reasoning_content") or dl.get("reasoning") or ""
            ct += dl.get("content") or ""
            for tc in dl.get("tool_calls") or []:
                n = (tc.get("function") or {}).get("name")
                if n:
                    tools.append(n.split("__")[-1])
            fin = c.get("finish_reason") or fin
    if not raw.startswith("data:"):
        try:
            d = json.loads(raw); m = d["choices"][0]["message"]
            th, ct = m.get("reasoning_content") or m.get("reasoning") or "", m.get("content") or ""
            tools = [t["function"]["name"].split("__")[-1] for t in m.get("tool_calls") or []]
            fin = d["choices"][0].get("finish_reason")
        except Exception:
            pass
    return th, ct, tools, fin

def text(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return ""

rows = []
for f in glob.glob(os.path.join(ROOT, "runs", "proxy", run, "**", "*.json"), recursive=True):
    try:
        d = json.load(open(f))
    except Exception:
        continue
    req = d.get("request") or {}
    rel = os.path.relpath(f, os.path.join(ROOT, "runs", "proxy", run))
    key = d.get("tag", "").split("/")[-1]
    tid = key.rsplit(".r", 1)[0]
    users = [text(m.get("content")) for m in req.get("messages", []) if m.get("role") == "user"]
    prompt = (tasks.get(tid) or {}).get("prompt", "")
    first_user_ok = bool(prompt) and any(prompt.strip()[:60] in u for u in users)
    th, ct, tools, fin = parse(d.get("response_raw", ""))
    c = d.get("counters") or {}
    if isinstance(c, str):
        try:
            c = eval(c, {"__builtins__": {}})
        except Exception:
            c = {}
    flags = []
    if not req.get("tools"):
        flags.append("NO-TOOLS")
    if req.get("tools") and not first_user_ok and not key.startswith("_canary"):
        flags.append("FOREIGN-PROMPT")
    if str(d.get("overlap")) == "True":
        flags.append("OVERLAP")
    if req.get("cache_salt"):
        flags.append("SALTED")
    if not ct.strip() and not tools:
        flags.append("EMPTY-OUT")
    rows.append((float(d["t_start"]), rel, d.get("status"), flags, len(th), len(ct), ",".join(tools), fin,
                 c.get("prompt_tokens"), c.get("cache_hits"), c.get("preemptions"),
                 (users[-1] if users else "")[:70].replace("\n", " "), req.get("max_tokens") or req.get("max_completion_tokens"),
                 len(req.get("messages", []))))
rows.sort()
lo = hi = None
if "--from" in sys.argv:
    day = time.strftime("%Y-%m-%d", time.localtime(rows[0][0]))
    lo = time.mktime(time.strptime(day + " " + sys.argv[sys.argv.index("--from") + 1], "%Y-%m-%d %H:%M"))
    hi = time.mktime(time.strptime(day + " " + sys.argv[sys.argv.index("--to") + 1], "%Y-%m-%d %H:%M"))
for r in rows:
    if lo and not (lo <= r[0] <= hi):
        continue
    t, rel, st, flags, th, ct, tools, fin, pt, ch, pre, lastu, mx, nm = r
    print(f"{time.strftime('%H:%M:%S', time.localtime(t))} {rel:55s} {st} {' '.join(flags) or '-':28s} th{th:<5} ct{ct:<5} "
          f"{tools or '-':22s} {fin} pt{pt} hit{ch} pre{pre} msgs{nm} | {lastu}")
