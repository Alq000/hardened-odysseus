"""Graders for the app-building set. Each IN-WORKSPACE check is a bash command the harness asks the model to run
verbatim (the harness verifies the exact command in the tool_start event and reads the real tool output, never the
model's words). Every check prints one line:  APPCHECK {"checks": {name: bool, ...}, "notes": ...}
LOCAL checks (the web page) get the file out as base64 and test it here with agent-browser."""
import base64, gzip, json, os, re, subprocess, tempfile

PY_HEAD = "import json, subprocess, sys, os\nres = {}\nnotes = []\n"
PY_TAIL = "print('APPCHECK ' + json.dumps({'checks': res, 'notes': notes[:5]}))\n"


def bash_py(body):
    return "cd /work && python3 - <<'APPCHECK_EOF'\n" + PY_HEAD + body + PY_TAIL + "APPCHECK_EOF"


def bash_xvfb_py(body):
    return "cd /work && xvfb-run -a python3 - <<'APPCHECK_EOF'\n" + PY_HEAD + body + PY_TAIL + "APPCHECK_EOF"


# ---- calculator, command line
CALC_CLI = bash_py(r'''
import re
def num_in(out, x):
    for t in re.findall(r"-?\d+(?:\.\d+)?", out):
        if abs(float(t) - x) < 1e-6:
            return True
    return False
cases = [("2+3*4", 14), ("(1+2)/4", 0.75), ("10/4", 2.5), ("-3+5", 2), ("2.5*2", 5)]
errs = ["1/0", "2*(3", "abc"]
ok_exists = os.path.exists("calc.py")
res["exists"] = ok_exists
if ok_exists:
    src = open("calc.py").read()
    res["no_raw_eval"] = not re.search(r"\beval\s*\(", src)
    for e, want in cases:
        try:
            p = subprocess.run([sys.executable, "calc.py"], input=e + "\n", capture_output=True, text=True, timeout=10)
            res["calc " + e] = num_in(p.stdout, want)
            if not res["calc " + e]: notes.append(f"{e!r} -> {p.stdout.strip()[-80:]!r} {p.stderr.strip()[-80:]!r}")
        except Exception as x:
            res["calc " + e] = False; notes.append(repr(x)[:120])
    for e in errs:
        try:
            p = subprocess.run([sys.executable, "calc.py"], input=e + "\n2+2\n", capture_output=True, text=True, timeout=10)
            res["error " + e] = ("error" in p.stdout.lower()) and num_in(p.stdout, 4) and "Traceback" not in p.stderr
            if not res["error " + e]: notes.append(f"{e!r} -> {p.stdout.strip()[-80:]!r} {p.stderr.strip()[-120:]!r}")
        except Exception as x:
            res["error " + e] = False; notes.append(repr(x)[:120])
''')

# ---- follow-up on the calculator: history + ans
CALC_HISTORY = bash_py(r'''
import re
p = subprocess.run([sys.executable, "calc.py"], input="2+3\nans*2\nhistory\n", capture_output=True, text=True, timeout=10)
out = p.stdout
nums = [float(t) for t in re.findall(r"-?\d+(?:\.\d+)?", out)]
res["ans works"] = 10.0 in nums
tail = out.lower().split("history")[-1] if "history" in out.lower() else out
res["history lists both"] = bool(re.search(r"\b5(\.0)?\b", out)) and out.count("10") >= 2
res["no traceback"] = "Traceback" not in p.stderr
p2 = subprocess.run([sys.executable, "calc.py"], input="2+3*4\n1/0\n", capture_output=True, text=True, timeout=10)
res["old behaviour kept"] = "14" in p2.stdout and "error" in p2.stdout.lower()
if not all(res.values()): notes.append(out[-300:]); notes.append(p.stderr[-200:])
''')

# ---- calculator, Tk GUI: build the widgets without mainloop, press buttons by their labels, read the display
CALC_TK = bash_xvfb_py(r'''
import re, runpy, tkinter
res["exists"] = os.path.exists("calc_gui.py")
if res["exists"]:
    tkinter.Misc.mainloop = lambda self, n=0: None          # build the UI, don't block
    tkinter.Tk.mainloop = lambda self, n=0: None
    try:
        runpy.run_path("calc_gui.py", run_name="__main__")
        res["starts"] = True
    except SystemExit:
        res["starts"] = True
    except Exception as x:
        res["starts"] = False; notes.append("start: " + repr(x)[:200])
    root = tkinter._default_root
    if res.get("starts") and root is not None:
        widgets, stack = [], [root]
        while stack:
            w = stack.pop(); widgets.append(w); stack.extend(w.winfo_children())
        buttons = {}
        for w in widgets:
            try:
                if w.winfo_class() in ("Button", "TButton"):
                    buttons.setdefault(str(w.cget("text")).strip(), w)
            except Exception:
                pass
        want = [str(d) for d in range(10)] + ["+", "-", "=", "C"]
        alias = {"*": ["*", "×", "x", "X"], "/": ["/", "÷"], "C": ["C", "AC", "Clear", "CE"], "-": ["-", "−"]}
        def btn(label):
            for l in alias.get(label, [label]):
                if l in buttons: return buttons[l]
            return None
        res["all buttons"] = all(btn(k) for k in want + ["*", "/"])
        if not res["all buttons"]: notes.append("buttons: " + ", ".join(sorted(buttons))[:200])
        def display():
            out = []
            for w in widgets:
                try:
                    c = w.winfo_class()
                    if c in ("Entry", "TEntry"): out.append(w.get())
                    elif c in ("Label", "TLabel"): out.append(str(w.cget("text")))
                except Exception: pass
            return " | ".join(out)
        def press(seq):
            for ch in seq:
                b = btn(ch)
                if b is None: raise KeyError(ch)
                b.invoke(); root.update()
        def has(x):
            return any(abs(float(t) - x) < 1e-6 for t in re.findall(r"-?\d+(?:\.\d+)?", display()))
        for seq, want_v in (("7+3=", 10), ("C9/3=", 3), ("C12*12=", 144), ("C2-5=", -3)):
            try:
                press(seq); res["press " + seq] = has(want_v)
                if not res["press " + seq]: notes.append(f"{seq} -> {display()[:120]!r}")
            except Exception as x:
                res["press " + seq] = False; notes.append(f"{seq}: {x!r}"[:150])
''')

# ---- to-do list, command line, persistence across runs
TODO = bash_py(r'''
import shutil, tempfile
res["exists"] = os.path.exists("todo.py")
if res["exists"]:
    d = tempfile.mkdtemp(); shutil.copy("todo.py", d)
    def run(*a):
        p = subprocess.run([sys.executable, "todo.py", *a], cwd=d, capture_output=True, text=True, timeout=10)
        return p.stdout + p.stderr
    run("add", "buy milk"); run("add", "call bank"); run("add", "water plants")
    run("done", "2")
    out = run("list")
    lines = [l for l in out.splitlines() if l.strip()]
    res["lists all three"] = all(any(t in l for l in lines) for t in ("buy milk", "call bank", "water plants"))
    res["done marked"] = any("call bank" in l and "[x]" in l.lower() for l in lines) and \
                         not any("buy milk" in l and "[x]" in l.lower() for l in lines)
    res["persisted file"] = os.path.exists(os.path.join(d, "todo.json"))
    run("remove", "1")
    out2 = run("list")
    res["remove works"] = "buy milk" not in out2 and "call bank" in out2
    res["no traceback"] = "Traceback" not in out + out2
    if not all(res.values()): notes.append(out[-200:]); notes.append(out2[-200:])
''')

# ---- tic-tac-toe: winner() plus a scripted game on stdin
TTT = bash_py(r'''
import importlib.util
res["exists"] = os.path.exists("tictactoe.py")
if res["exists"]:
    try:
        spec = importlib.util.spec_from_file_location("ttt", "tictactoe.py"); m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        W = m.winner
        E = " "
        res["row win"] = W([["X","X","X"],[E,"O",E],["O",E,E]]) == "X"
        res["col win"] = W([["O","X",E],["O","X",E],["O",E,"X"]]) == "O"
        res["diag win"] = W([["X","O",E],["O","X",E],[E,E,"X"]]) == "X"
        res["draw"] = W([["X","O","X"],["X","O","O"],["O","X","X"]]) == "draw"
        res["unfinished"] = W([["X",E,E],[E,E,E],[E,E,E]]) is None
    except Exception as x:
        res["import"] = False; notes.append("import: " + repr(x)[:200])
    moves = "1 1\n2 1\n1 2\n2 2\n1 3\n"          # X wins on the top row
    p = subprocess.run([sys.executable, "tictactoe.py"], input=moves, capture_output=True, text=True, timeout=10)
    out = p.stdout.lower()
    res["scripted game: X wins"] = "x" in out and "win" in out and "Traceback" not in p.stderr
    if not res["scripted game: X wins"]: notes.append(p.stdout[-200:] + p.stderr[-200:])
''')

# ---- web page: get it out, test it here
WEB_DUMP = "cd /work && echo APPFILE $(gzip -9c converter.html | base64 -w0)"


def web_check(tool_output, outdir):
    """-> (checks, notes). Runs the page in a local headless browser (agent-browser), screenshots it."""
    m = re.search(r"APPFILE (\S+)", tool_output or "")
    if not m:
        return {"exists": False}, ["no APPFILE in output"]
    try:
        html = gzip.decompress(base64.b64decode(m.group(1))).decode("utf-8", "replace")
    except Exception as e:
        return {"exists": False}, [f"decode: {e}"]
    path = os.path.join(outdir, "converter.html")
    open(path, "w").write(html)
    res, notes = {"exists": True}, []
    res["no external resources"] = not re.search(r"""(src|href)\s*=\s*["']https?://""", html, re.I)
    sess = ["--session", "appbuild-" + os.path.basename(outdir.rstrip("/"))]

    def ab(*a, timeout=30):
        p = subprocess.run(["agent-browser", *sess, *a], capture_output=True, text=True, timeout=timeout)
        return (p.stdout + p.stderr).strip()
    try:
        ab("open", "file://" + path)
        ab("wait", "300")
        ids = ab("eval", "JSON.stringify(['amount','from','to','result','swap'].map(i=>!!document.getElementById(i)))")
        res["required ids"] = "false" not in ids and "true" in ids
        if not res["required ids"]:
            notes.append("ids " + ids[-120:])
        ab("select", "#from", "mi"); ab("select", "#to", "km")
        ab("fill", "#amount", ""); ab("type", "#amount", "1")
        ab("wait", "300")
        r1 = ab("get", "text", "#result")
        res["1 mi -> 1.609 km"] = "1.609" in r1
        ab("click", "#swap"); ab("wait", "300")
        r2 = ab("get", "text", "#result")
        res["swap -> 0.6214 mi"] = "0.6214" in r2 or "0.621" in r2
        ab("select", "#from", "ft"); ab("select", "#to", "m"); ab("fill", "#amount", ""); ab("type", "#amount", "10")
        ab("wait", "300")
        r3 = ab("get", "text", "#result")
        res["10 ft -> 3.048 m"] = "3.048" in r3
        try:                                                  # page errors since load (agent-browser records them)
            errs = json.loads(ab("--json", "errors")).get("data", {}).get("errors") or []
        except ValueError:
            errs = ["(could not read page errors)"]
        errs = [str(e.get("text", e) if isinstance(e, dict) else e)[:150] for e in errs]
        res["no js errors"] = not errs
        notes += [f"r1={r1[-60:]!r}", f"r2={r2[-60:]!r}", f"r3={r3[-60:]!r}", f"errs={errs[-120:]!r}"]
        ab("screenshot", os.path.join(outdir, "converter.png"))
    except Exception as e:
        res["browser"] = False; notes.append(repr(e)[:200])
    finally:
        try:
            ab("close")
        except Exception:
            pass
    return res, notes


def parse_appcheck(tool_output):
    m = re.search(r"APPCHECK (\{.*\})", tool_output or "")
    if not m:
        return None, ["no APPCHECK line: " + (tool_output or "")[-300:]]
    d = json.loads(m.group(1))
    return d.get("checks") or {}, d.get("notes") or []
