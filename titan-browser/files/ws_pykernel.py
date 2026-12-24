"""ws_pykernel.py - the stateful Python behind ws_run_python, run INSIDE a chat's workspace container.

ws_mcp.py copies this file to /tmp/.titan-py/ws_pykernel.py in the container and runs it as
`ws_pykernel.py client <timeout_s> <fresh 0|1>` with the cell's code on stdin, via `podman exec` (no network,
the container's limits). The client starts the kernel on first use (same file,
mode "kernel"), sends the code over a socket in /tmp/.titan-py, and prints ONE JSON line with the result:
  {"ok", "new_kernel", "stdout", "stderr", "error", "display": [...], "figures": ["/work/outputs/..png"],
   "timeout", "seconds"}
The kernel keeps one namespace (variables, imports) until `fresh`, a timeout (the kernel is killed), or the
container stops. matplotlib runs headless (Agg); open figures are saved to /work/outputs/ after each cell.
The value of a cell's last expression is shown like in a notebook: DataFrames/Series as a table (structured
cells, never HTML), anything else as repr text.

Everything here runs with the chat's own rights inside its container; ws_mcp.py treats the printed JSON as
untrusted (checks figure paths, caps sizes). Standard library only (matplotlib/pandas if the cell uses them).
"""
import ast
import contextlib
import io
import json
import os
import signal
import socket
import subprocess
import sys
import time
import traceback

DIR = os.environ.get("TITAN_PY_DIR", "/tmp/.titan-py")       # overridable only for the tests outside a container
WORKDIR = os.environ.get("TITAN_PY_WORK", "/work")
SOCK = os.path.join(DIR, "k.sock")
PIDF = os.path.join(DIR, "k.pid")
OUTDIR = os.path.join(WORKDIR, "outputs")
MAX_TEXT = 30000
MAX_ROWS = 50
MAX_COLS = 30
MAX_CELL = 200


def _send(conn, obj):
    data = json.dumps(obj).encode()
    conn.sendall(len(data).to_bytes(8, "big") + data)


def _recv(conn):
    head = b""
    while len(head) < 8:
        chunk = conn.recv(8 - len(head))
        if not chunk:
            raise ConnectionError("closed")
        head += chunk
    n, buf = int.from_bytes(head, "big"), bytearray()
    while len(buf) < n:
        chunk = conn.recv(min(1 << 20, n - len(buf)))
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    return json.loads(buf)


# ---------------------------------------------------------------- kernel (long-running, in the container)

def _cell(v):
    s = str(v)
    return s if len(s) <= MAX_CELL else s[:MAX_CELL - 1] + "…"


def _show(val):
    """A display item for a cell's last value."""
    mod = type(val).__module__ or ""
    if mod.startswith("pandas"):
        try:
            import pandas as pd
            if isinstance(val, pd.Series):
                val = val.to_frame()
            if isinstance(val, pd.DataFrame):
                df = val.iloc[:MAX_ROWS, :MAX_COLS]
                idx = [_cell(i) for i in df.index]
                return {"kind": "table", "columns": [""] + [_cell(c) for c in df.columns],
                        "rows": [[idx[n]] + [_cell(x) for x in row] for n, row in enumerate(df.itertuples(index=False))],
                        "total_rows": int(val.shape[0]), "total_columns": int(val.shape[1])}
        except Exception:
            pass
    text = repr(val)
    return {"kind": "text", "text": text[:MAX_TEXT]}


def _save_figures():
    plt = sys.modules.get("matplotlib.pyplot")
    if plt is None:
        return []
    paths = []
    try:
        nums = plt.get_fignums()
        if nums:
            os.makedirs(OUTDIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for i, num in enumerate(nums[:8], 1):
            name = f"figure-{stamp}-{i}.png"
            plt.figure(num).savefig(os.path.join(OUTDIR, name), dpi=100, bbox_inches="tight")
            paths.append("/work/outputs/" + name)   # as the model and ws_mcp.py see it
    finally:
        plt.close("all")
    return paths


def _run(ns, code):
    out, err, display, error = io.StringIO(), io.StringIO(), [], None
    t0 = time.time()
    try:
        tree = ast.parse(code, "<cell>", "exec")
        last = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            last = ast.Expression(tree.body.pop().value)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            exec(compile(tree, "<cell>", "exec"), ns)
            if last is not None:
                val = eval(compile(last, "<cell>", "eval"), ns)
                if val is not None:
                    ns["_"] = val
                    display.append(_show(val))
    except BaseException as e:   # noqa: BLE001 - the cell's own errors (incl. SystemExit) are its output
        try:
            tb = traceback.TracebackException.from_exception(e)
            tb.stack = traceback.StackSummary.from_list([f for f in tb.stack if f.filename == "<cell>"])
            error = "".join(tb.format())
        except Exception:  # noqa: BLE001
            error = f"{type(e).__name__}: {e}"
    figures = []
    try:
        figures = _save_figures()
    except Exception as e:  # noqa: BLE001
        err.write(f"\n[figures not saved: {e}]")
    return {"ok": error is None, "stdout": out.getvalue()[-MAX_TEXT:], "stderr": err.getvalue()[-MAX_TEXT:],
            "error": (error or "")[-MAX_TEXT:], "display": display, "figures": figures,
            "seconds": round(time.time() - t0, 3)}


def kernel():
    os.environ.setdefault("MPLBACKEND", "Agg")
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    try:
        os.unlink(SOCK)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    os.chmod(SOCK, 0o600)
    srv.listen(1)
    with open(PIDF, "w") as f:
        f.write(str(os.getpid()))
    if os.path.isdir(WORKDIR):
        os.chdir(WORKDIR)
    sys.path.insert(0, os.getcwd())
    ns = {"__name__": "__main__", "__builtins__": __builtins__}
    while True:
        conn, _ = srv.accept()
        with conn:
            try:
                req = _recv(conn)
                _send(conn, _run(ns, str(req.get("code", ""))))
            except Exception:  # noqa: BLE001 - a broken client must not end the kernel
                pass


# ---------------------------------------------------------------- client (one per ws_run_python call)

def _alive():
    try:
        with open(PIDF) as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError):
        return None


def _kill():
    pid = _alive()
    if pid:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    for p in (SOCK, PIDF):
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass


def _connect():
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(SOCK)
    return s


def client(timeout_s, fresh):
    code = sys.stdin.read()
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    if fresh:
        _kill()
    new = False
    conn = None
    if _alive():
        try:
            conn = _connect()
        except OSError:
            conn = None
    if conn is None:
        _kill()
        subprocess.Popen([sys.executable, "-I", __file__, "kernel"], start_new_session=True, cwd="/",
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=dict(os.environ, MPLBACKEND="Agg"))
        new = True
        for _ in range(200):
            time.sleep(0.05)
            try:
                conn = _connect()
                break
            except OSError:
                conn = None
        if conn is None:
            print(json.dumps({"ok": False, "new_kernel": True, "error": "the Python kernel did not start"}))
            return
    t0 = time.time()
    conn.settimeout(max(1, timeout_s))
    try:
        _send(conn, {"code": code})
        res = _recv(conn)
    except (socket.timeout, TimeoutError):
        _kill()
        res = {"ok": False, "timeout": True,
               "error": f"stopped after {timeout_s} s (timeout); the Python state was reset"}
    except (OSError, ConnectionError, ValueError):
        alive = _alive()
        _kill()
        res = {"ok": False, "error": "the Python kernel ended during the run (out of memory, os._exit, or a crash); "
                                     "the Python state was reset" + ("" if alive else ".")}
    finally:
        conn.close()
    res["new_kernel"] = new
    res.setdefault("seconds", round(time.time() - t0, 3))
    print(json.dumps(res))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "kernel":
        kernel()
    elif mode == "client":
        client(int(sys.argv[2]), sys.argv[3] == "1")
    else:
        sys.exit("usage: ws_pykernel.py client <timeout_s> <fresh 0|1> | kernel")
