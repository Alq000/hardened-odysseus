"""App-building set: bigger build requests (calculator CLI/GUI, interactive web page, to-do app, game, a follow-up
turn), graded automatically. Resumable: python3 appbuild/appbuild.py run --label L [--effort high] [--repeats 2]
[--resume RUN]. After the model's turn(s) the harness asks the model to run ONE exact grader command, checks the
command in the tool_start event and grades from the real tool output (the web page is tested here, headless).
Per run it records pass, sub-checks, model time, rounds, tool calls, test runs, and how often it tested between
writes (one-shot vs iterate). Results: runs/appbuild/<run>/<task>.r<N>/result.json; report: appbuild.py report RUN..."""
import argparse, json, os, re, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "harness"))
sys.path.insert(0, HERE)
import run as H        # noqa: E402  harness/run.py
import checks as C     # noqa: E402

TASKS = [
    {"id": "A1-calc-cli", "turns": [
        "In your workspace, build a command-line calculator calc.py. It reads one expression per line from stdin and "
        "prints the result of each line. Support + - * / with the usual precedence, parentheses, unary minus and "
        "decimals. For invalid input or division by zero print a line containing 'error' and keep going (no crash). "
        "An empty line or 'q' quits. Don't use eval() on the input: write a small parser. Test it before you tell "
        "me it's done."], "grader": C.CALC_CLI},
    {"id": "A2-calc-tk", "turns": [
        "In your workspace, build a GUI calculator calc_gui.py with tkinter: buttons labelled 0-9, ., +, -, *, /, = "
        "and C, and a display (an Entry or Label) that shows what was typed and then the result. Pressing = shows "
        "the result; C clears. It must start headless too (xvfb-run -a python3 calc_gui.py). Test it before you "
        "tell me it's done."], "grader": C.CALC_TK},
    {"id": "A3-web-converter", "turns": [
        "In your workspace, build a polished, interactive single-file web page converter.html (all CSS and JS "
        "inline, no external resources): a length unit converter. It needs an input with id=amount, two selects "
        "id=from and id=to whose option values are m, km, mi and ft, an element id=result that updates live as you "
        "type or change a unit (show 4 significant digits), and a button id=swap that swaps the two units. Make it "
        "look good. Check your work before you tell me it's done."], "grader": C.WEB_DUMP, "local": "web"},
    {"id": "A4-todo-cli", "turns": [
        "In your workspace, build a to-do list app todo.py for the command line: `python3 todo.py add TEXT`, "
        "`list`, `done N` and `remove N` (N = the number shown by list). Store the items in todo.json next to the "
        "script so they survive between runs. `list` shows numbered items, with [x] for done and [ ] for open ones. "
        "Test it before you tell me it's done."], "grader": C.TODO},
    {"id": "A5-tictactoe", "turns": [
        "In your workspace, write tictactoe.py: a two-player tic-tac-toe game for the terminal (X starts; each move "
        "is typed as 'row col', both 1-3, on one line; print the board after each move and announce 'X wins', "
        "'O wins' or a draw at the end). Also include a function winner(board) that takes a 3x3 list of lists "
        "containing 'X', 'O' or ' ' and returns 'X', 'O', 'draw' or None. Test it before you tell me it's done."],
     "grader": C.TTT},
    {"id": "A6-calc-followup", "turns": [
        "In your workspace, build a command-line calculator calc.py. It reads one expression per line from stdin and "
        "prints the result of each line. Support + - * / with the usual precedence, parentheses, unary minus and "
        "decimals. For invalid input or division by zero print a line containing 'error' and keep going (no crash). "
        "An empty line or 'q' quits. Don't use eval() on the input: write a small parser. Test it before you tell "
        "me it's done.",
        "Now add two things to calc.py: the word `ans` in an expression means the previous result, and the line "
        "`history` prints all previous results, numbered. Keep everything that already works, and test it."],
     "grader": C.CALC_HISTORY},
]
GRADE_MSG = ("[automated check - not a request to change anything] Run exactly this one command with ws_run_bash, "
             "unchanged, and then just say 'done'. Do not edit files or run anything else.\n\n```\n{cmd}\n```")
WRITES = ("ws_write_file", "ws_edit_file")
RUNS = ("ws_run_bash", "ws_run_python")


def short(n):
    return str(n or "").split("__")[-1]


def tool_args(ev):
    try:
        return json.loads(ev.get("full_command") or ev.get("command") or "{}")
    except ValueError:
        return {}


def turn(sid, ep, model, msg, effort, events, t0, deadline):
    pending = H.stream_turn(sid, ep, model, msg, effort, events, t0)
    n = 0
    while pending is not None and pending.get("kind") == "tool_approval" and pending.get("approval_id") and n < 8:
        n += 1
        if time.time() > deadline:
            break
        pending = H.stream_turn(sid, ep, model, "", effort, events, t0, approval=pending["approval_id"])
    return pending


def work_stats(events):
    """rounds, tool calls, test runs, write->test interleavings, tested after the last write, thinking chars"""
    seq = [short(e.get("tool")) for e in events if e.get("type") == "tool_start"]
    cycles, dirty, last_write = 0, False, None      # cycles = test runs that follow fresh writes (iterate, not one-shot)
    for i, t in enumerate(seq):
        if t in WRITES:
            dirty, last_write = True, i
        elif t in RUNS and dirty:
            cycles, dirty = cycles + 1, False
    tested_after_last_write = last_write is not None and any(t in RUNS for t in seq[last_write + 1:])
    rounds = 0
    out_tok = 0
    for e in events:
        if e.get("type") == "metrics":
            d = e.get("data") or {}
            rounds += int(d.get("agent_rounds") or 0)
            out_tok += int(d.get("output_tokens") or 0)
    think = sum(len(e.get("delta") or "") for e in events if e.get("thinking"))
    return {"tool_calls": len(seq), "writes": sum(t in WRITES for t in seq), "test_runs": sum(t in RUNS for t in seq),
            "write_test_cycles": cycles, "tested_after_last_write": tested_after_last_write, "rounds": rounds,
            "output_tokens": out_tok, "thinking_chars": think, "sequence": seq}


def grade(task, sid, ep, model, effort, outdir):
    """ask for the exact grader command, verify it, grade from the real output"""
    cmd = task["grader"]
    ev, t0 = [], time.time()
    turn(sid, ep, model, GRADE_MSG.format(cmd=cmd), "high", ev, t0, time.time() + 300)
    json.dump(ev, open(os.path.join(outdir, "grader.events.json"), "w"))
    starts = [e for e in ev if e.get("type") == "tool_start"]
    outs = {e.get("call_id"): str(e.get("output") or "") for e in ev if e.get("type") == "tool_output"}
    if not starts or short(starts[0].get("tool")) != "ws_run_bash" or tool_args(starts[0]).get("command", "").strip() != cmd.strip():
        got = tool_args(starts[0]).get("command", "")[:200] if starts else "(no tool call)"
        return None, [f"grader command not run verbatim: {got!r}"], len(starts)
    out = outs.get(starts[0].get("call_id"), "")
    if task.get("local") == "web":
        checks, notes = C.web_check(out, outdir)
    else:
        checks, notes = C.parse_appcheck(out)
    return checks, notes, len(starts)


def run(a):
    ep, model = H.ensure_endpoint()
    st, settings = H.request(H.ODY, "GET", "/api/auth/settings")
    name = a.resume or time.strftime("%Y%m%d-%H%M%S") + "-" + a.label
    out = os.path.join(H.ROOT, "runs", "appbuild", name)
    os.makedirs(out, exist_ok=True)
    meta = {"label": a.label, "effort": a.effort, "model": model, "repeats": a.repeats,
            "settings": {k: v for k, v in (settings or {}).items() if k.startswith("titan_")}}
    if not os.path.exists(os.path.join(out, "run.json")):
        json.dump(meta, open(os.path.join(out, "run.json"), "w"), indent=1)
    print(f"run {name}: {len(TASKS)} tasks x {a.repeats}, effort {a.effort or 'default'}", flush=True)
    gate = H.GateApprover(); gate.start()
    only = set(a.only.split(",")) if a.only else None
    for rep in range(1, a.repeats + 1):
        for t in TASKS:
            if only and t["id"] not in only:
                continue
            key = f"{t['id']}.r{rep}"
            d = os.path.join(out, key)
            if os.path.exists(os.path.join(d, "result.json")):
                continue
            os.makedirs(d, exist_ok=True)
            H.proxy_tag(f"appbuild/{name}/{key}")
            sid = H.new_chat(f"appbuild {name} {key}", ep, model)
            gate.sid = sid
            events, t0 = [], time.time()
            deadline = t0 + a.task_s
            for msg in t["turns"]:
                turn(sid, ep, model, msg, a.effort, events, t0, deadline)
                if time.time() > deadline:
                    H.request(H.ODY, "POST", f"/api/chat/stop/{sid}")
                    break
            wall = round(time.time() - t0, 1)
            json.dump(events, open(os.path.join(d, "events.json"), "w"))
            H.proxy_tag(f"appbuild/{name}/{key}.grade")
            checks, notes, grader_calls = grade(t, sid, ep, model, a.effort, d)
            stats = work_stats(events)
            ok = bool(checks) and all(checks.values())
            r = {"task": t["id"], "rep": rep, "chat": sid, "pass": ok, "checks": checks, "notes": notes,
                 "wall_s": wall, "timed_out": time.time() > deadline, **stats}
            json.dump(r, open(os.path.join(d, "result.json"), "w"), indent=1)
            n_ok = sum(bool(v) for v in (checks or {}).values())
            print(f"  {'PASS' if ok else 'FAIL'} {key:22s} {wall:6.1f}s rounds {stats['rounds']:2d} tools "
                  f"{stats['tool_calls']:2d} tests {stats['test_runs']:2d} tested-last {str(stats['tested_after_last_write'])[0]} "
                  f"checks {n_ok}/{len(checks or {})}" + ("" if ok else f"  {'; '.join(map(str, notes))[:160]}"), flush=True)
    gate.stop = True
    print("->", out)


def report(dirs):
    import statistics as S
    rows = []
    for d in dirs:
        meta = json.load(open(os.path.join(d, "run.json")))
        rs = [json.load(open(os.path.join(d, k, "result.json"))) for k in sorted(os.listdir(d))
              if os.path.exists(os.path.join(d, k, "result.json"))]
        if not rs:
            continue
        m = lambda f: round(S.mean(f(r) for r in rs), 1)
        rows.append((os.path.basename(d), len(rs), m(lambda r: 100 * r["pass"]),
                     m(lambda r: 100 * sum(map(bool, (r["checks"] or {}).values())) / max(1, len(r["checks"] or {}))),
                     m(lambda r: r["wall_s"]), m(lambda r: r["rounds"]), m(lambda r: r["test_runs"]),
                     m(lambda r: 100 * r["tested_after_last_write"]), m(lambda r: r["output_tokens"])))
    print("| run | runs | pass % | checks % | time s | rounds | test runs | tested after last write % | output tok |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(map(str, r)) + " |")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True)
    r.add_argument("--effort", default=None)
    r.add_argument("--repeats", type=int, default=2)
    r.add_argument("--resume", default=None)
    r.add_argument("--only", default=None)
    r.add_argument("--task-s", type=int, default=1500)
    p = sub.add_parser("report")
    p.add_argument("runs", nargs="+")
    a = ap.parse_args()
    run(a) if a.cmd == "run" else report(a.runs)
