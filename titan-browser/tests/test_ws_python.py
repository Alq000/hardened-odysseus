"""ws_run_python (stateful kernel) through ws_mcp.call(), with fake_podman.py instead of containers.
Run:  /models-cc/venvs/pytest-sci/bin/python -m pytest -q /work/titan-browser/tests/test_ws_python.py
(needs numpy/pandas/matplotlib in that Python; the real ones live in the ws-base image)."""
import base64, importlib.util, os, sys, tempfile, time
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("WS_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("WS_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("WS_PODMAN", os.path.join(HERE, "fake_podman.py"))
    monkeypatch.setenv("FAKE_PY", sys.executable)
    pydir = tempfile.mkdtemp(prefix="tpy", dir="/tmp")    # short: unix socket paths are limited to ~107 bytes
    monkeypatch.setenv("FAKE_PYDIR", pydir)
    monkeypatch.setattr(sys, "argv", ["ws_mcp.py", str(tmp_path / "ws.sock")])
    spec = importlib.util.spec_from_file_location("ws_mcp_under_test", os.path.join(FILES, "ws_mcp.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    yield m, tmp_path
    for root, _, files in os.walk(pydir):      # stop kernels this test started
        if "k.pid" in files:
            try:
                os.kill(int(open(os.path.join(root, "k.pid")).read()), 9)
            except (OSError, ValueError):
                pass


def run(m, code, sid="chat-A", **kw):
    a = {"code": code, "_odysseus_session_id": sid, **kw}
    return m.call("ws_run_python", a)


def test_state_is_kept_between_calls_and_fresh_resets(ws):
    m, _ = ws
    text, failed, _ = run(m, "x = 41\nimport math")
    assert not failed and "new Python session" in text
    text, failed, _ = run(m, "x + 1")
    assert not failed and "[result] 42" in text and "new Python session" not in text
    text, failed, _ = run(m, "x", fresh=True)
    assert failed and "NameError" in text and "new Python session" in text


def test_chats_do_not_share_state(ws):
    m, _ = ws
    run(m, "secret = 'A'", sid="chat-A")
    text, failed, _ = run(m, "secret", sid="chat-B")
    assert failed and "NameError" in text


def test_stdout_stderr_and_traceback_only_show_the_cell(ws):
    m, _ = ws
    text, failed, _ = run(m, "import sys\nprint('hello')\nprint('warn', file=sys.stderr)\n1/0")
    assert failed and "hello" in text and "[stderr]\nwarn" in text and "ZeroDivisionError" in text
    assert "ws_pykernel" not in text, "kernel frames must not leak into the traceback"


def test_dataframe_is_shown_as_a_table(ws):
    m, _ = ws
    text, failed, _ = run(m, "import pandas as pd\npd.DataFrame({'a': range(100), 'b': ['<b>x</b>'] * 100})")
    assert not failed and "[table]" in text and "(100 rows x 2 columns, first 50 shown)" in text
    assert "<b>x</b>" in text     # plain text, never rendered as HTML by this server


def test_matplotlib_figure_is_saved_and_returned_as_png(ws):
    pytest.importorskip("matplotlib")    # the fake kernel runs this machine's Python; the real one has it (ws-base)
    m, tmp = ws
    text, failed, images = run(m, "import matplotlib.pyplot as plt\nplt.plot([1, 3, 2])\nplt.title('t')")
    assert not failed and len(images) == 1
    assert base64.b64decode(images[0]).startswith(b"\x89PNG")
    assert "[figures: /work/outputs/figure-" in text
    saved = os.listdir(tmp / "work" / m.env_id("chat-A") / "outputs")
    assert len(saved) == 1 and saved[0].endswith(".png")
    text, _, images = run(m, "1")
    assert images == [], "figures are closed after each cell"


def test_timeout_kills_the_kernel_and_resets_state(ws):
    m, _ = ws
    run(m, "y = 5")
    t0 = time.time()
    text, failed, _ = run(m, "import time\ntime.sleep(30)", timeout_s=2)
    assert failed and "timeout" in text and time.time() - t0 < 15
    text, failed, _ = run(m, "y")
    assert failed and "NameError" in text and "new Python session" in text


def test_kernel_crash_is_reported_and_recovers(ws):
    m, _ = ws
    text, failed, _ = run(m, "import os\nos._exit(3)")
    assert failed and "kernel ended during the run" in text
    text, failed, _ = run(m, "2 + 2")
    assert not failed and "[result] 4" in text


def test_figure_symlink_to_a_host_file_is_not_read(ws, tmp_path):
    m, tmp = ws
    secret = tmp_path / "host-secret.png"
    secret.write_bytes(b"\x89PNG\r\n\x1a\n" + b"SECRET")
    env = m.env_id("chat-A")
    run(m, "1")                                     # creates the folder
    out = tmp / "work" / env / "outputs"
    out.mkdir(exist_ok=True)
    os.symlink(secret, out / "evil.png")
    assert m.read_host_png(env, "/work/outputs/evil.png") is None
    assert m.read_host_png(env, "/work/../../host-secret.png") is None
    (out / "notpng.png").write_bytes(b"GIF89a")
    assert m.read_host_png(env, "/work/outputs/notpng.png") is None


def test_forged_kernel_reply_cannot_return_host_files(ws, tmp_path):
    """The cell can replace the kernel (same container). Whatever JSON it prints, ws_mcp only returns PNGs
    from inside this chat's own folder."""
    m, tmp = ws
    secret = tmp_path / "host.png"
    secret.write_bytes(b"\x89PNG\r\n\x1a\nHOST")
    code = ("import json,os,sys\n"
            f"print(json.dumps({{'ok': True, 'figures': ['{secret}', '/work/../host.png', '/etc/passwd']}}))\n"
            "sys.stdout.flush(); os._exit(0)")
    # run the forged reply as the CLIENT's output: replace the client with this code for one call
    env = m.env_id("chat-A")
    os.makedirs(tmp / "work" / env, exist_ok=True)
    real = m.PYK_BOOT
    try:
        m.PYK_BOOT = code
        text, failed, images = run(m, "ignored")
    finally:
        m.PYK_BOOT = real
    assert images == [] and "[figures:" not in text


def test_inside_accepts_absolute_work_paths(ws):
    m, _ = ws
    assert m.inside("/work/a/b.txt") == "/work/a/b.txt"
    assert m.inside("a/b.txt") == "/work/a/b.txt"
    assert m.inside("/work") == "/work"
    with pytest.raises(ValueError):
        m.inside("/work/../etc/passwd")
