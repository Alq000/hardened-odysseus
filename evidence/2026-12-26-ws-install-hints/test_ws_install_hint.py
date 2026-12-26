"""ws_install failure feedback: a failed install says why it probably failed (apt without 'apt-get update', a check
chained onto the install) so the model doesn't retry blindly; every retry asks the user again.
Seen in the race (qwen4 H02.r2): apt really installed libcairo2, a chained python check failed, the install was
discarded and reported only as "install failed" -> 6 more ws_install calls.
Run: python3 -m pytest -q tests/test_ws_install_hint.py"""
import importlib.util, os, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("WS_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("WS_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("WS_SHOW", str(tmp_path / "show"))
    monkeypatch.setenv("WS_PODMAN", os.path.join(HERE, "fake_podman.py"))
    monkeypatch.setattr(sys, "argv", ["ws_mcp.py", str(tmp_path / "ws.sock")])
    spec = importlib.util.spec_from_file_location("ws_mcp_install", os.path.join(FILES, "ws_mcp.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    calls = []
    state = {"run": (0, "ok\n")}

    def fake_pod(*argv, timeout=None):
        calls.append(argv)
        return state["run"] if argv[0] == "run" else (0, "")
    monkeypatch.setattr(m, "pod", fake_pod)
    monkeypatch.setattr(m, "gate_ask", lambda session, text: (True, "", 0))
    monkeypatch.setattr(m, "touch", lambda *a, **k: None)
    return m, state, calls


def test_apt_without_update_gets_the_update_hint(ws):
    m, state, calls = ws
    state["run"] = (100, "Reading package lists...\nE: Unable to locate package libcairo2\n")
    out, failed = m.install("env1", "apt-get install -y libcairo2", None)
    assert failed and out.startswith("[install failed: exit code 100; the environment is unchanged]")
    assert "E: Unable to locate package libcairo2" in out
    assert "start the command with 'apt-get update && '" in out
    assert "nothing from it was kept" in out
    assert not any(c[0] == "commit" for c in calls)


def test_chained_check_failure_says_the_working_part_was_discarded_too(ws):
    m, state, _ = ws
    state["run"] = (1, "Setting up libcairo2:amd64 (1.18.4-1+b1) ...\nTraceback (most recent call last):\nOSError: no library\n")
    out, failed = m.install("env1", "apt-get update && apt-get install -y libcairo2 && python3 -c 'import cairosvg'", None)
    assert failed and "nothing from it was kept, not even parts that worked" in out
    assert "check the result with ws_run_bash afterwards" in out
    assert "apt-get update &&'" not in out and "start the command with" not in out


def test_writing_into_work_during_install_gets_the_read_only_hint(ws):
    m, state, _ = ws          # race glm53 H02.r2 (curl into /work/fonts) and qwen4 H02.r2 (rsvg-convert -> /work)
    state["run"] = (1, 'Error opening output "logo1.png": Error opening file "/work/logos/logo1.png": Read-only file system\n')
    out, failed = m.install("env1", "apt-get update && apt-get install -y librsvg2-bin && rsvg-convert a.svg -o logo1.png", None)
    assert failed and "/work is read-only during ws_install" in out and "with ws_run_bash" in out
    state["run"] = (23, "curl: (23) client returned ERROR on write of 803 bytes\n")
    out, failed = m.install("env1", "curl -sSL --fail -o /work/fonts/P.ttf https://example.org/P.ttf", None)
    assert failed and "/work is read-only during ws_install" in out


def test_success_has_no_hint_and_is_saved(ws):
    m, state, calls = ws
    state["run"] = (0, "Successfully installed requests\n")
    out, failed = m.install("env1", "pip install requests", None)
    assert not failed and out.startswith("[installed; saved into this environment]") and "[hint:" not in out
    assert any(c[0] == "commit" for c in calls)


def test_description_tells_the_model_up_front(ws):
    m, _, _ = ws
    d = next(t for t in m.TOOLS if t["name"] == "ws_install")["description"]
    assert "Put only install steps in it and check the result with ws_run_bash afterwards" in d
