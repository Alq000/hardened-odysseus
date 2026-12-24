"""titan patch 32 (src/titan_status.py): replay a recorded chat stream, check the states written."""
import importlib.util, json, os, time
HERE = os.path.dirname(os.path.abspath(__file__))


def load(tmp_path, monkeypatch):
    monkeypatch.setenv("TITAN_STATUS_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("titan_status", os.path.join(HERE, "..", "src", "titan_status.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def sse(ev):
    return f"data: {json.dumps(ev)}\n\n"


def read(tmp_path):
    return json.load(open(tmp_path / "odysseus.json"))["chats"]


def test_states_through_a_turn(tmp_path, monkeypatch):
    S = load(tmp_path, monkeypatch)
    S.start("s1")
    assert read(tmp_path)[0]["state"] == "prep"
    S.observe("s1", sse({"type": "model_info", "model": "GLM-5.3-Flash"}))
    S.observe("s1", sse({"delta": "Hmm", "thinking": True, "round": 1}))
    S._write(force=True); assert read(tmp_path)[0]["state"] == "thinking"
    S.observe("s1", sse({"type": "tool_start", "tool": "web_search"}))
    c = read(tmp_path)[0]; assert c["state"] == "tool" and c["tool"] == "web_search" and c["model"] == "GLM-5.3-Flash"
    S.observe("s1", sse({"type": "tool_output", "tool": "web_search"}))
    S.observe("s1", sse({"delta": "The answer", "thinking": False, "round": 2}))
    S._write(force=True); assert read(tmp_path)[0]["state"] == "writing"
    S.observe("s1", sse({"type": "ask_user", "data": {"kind": "tool_approval", "tool": "br_click"}}))
    c = read(tmp_path)[0]; assert c["state"] == "approval" and c["approval"] == "br_click"
    S.end("s1")
    assert read(tmp_path)[0]["state"] == "approval"           # still waiting for the user
    S.start("s1"); S.observe("s1", sse({"type": "final_response"})); S.end("s1")
    c = read(tmp_path)[0]; assert c["state"] == "done" and "_t0" not in c


def test_cancel_and_disabled(tmp_path, monkeypatch):
    S = load(tmp_path, monkeypatch)
    S.start("s2"); S.observe("s2", sse({"delta": "x", "thinking": False})); S.end("s2", cancelled=True)
    assert read(tmp_path)[0]["state"] == "stopped"
    monkeypatch.setattr(S, "DIR", str(tmp_path / "missing"))
    S.start("s3"); S.observe("s3", sse({"type": "tool_start", "tool": "x"}))
    assert all(c["id"] != "s3" for c in read(tmp_path))


def test_replay_recorded_eval_stream(tmp_path, monkeypatch):
    runs = sorted(p for p in __import__("glob").glob("/work/evals/runs/*glm53*/*/events.jsonl"))
    if not runs:
        return
    S = load(tmp_path, monkeypatch)
    S.start("r")
    seen = []
    t0 = time.perf_counter(); n = 0
    for line in open(runs[0]):
        ev = json.loads(line); ev.pop("t", None); n += 1
        S.observe("r", sse(ev)); seen.append(S._chats["r"]["state"])
    per = (time.perf_counter() - t0) / max(1, n) * 1e6
    S.end("r")
    assert "thinking" in seen or "writing" in seen
    assert read(tmp_path)[0]["state"] in ("done", "approval", "waiting")
    assert per < 200, f"{per:.0f} us per event"
