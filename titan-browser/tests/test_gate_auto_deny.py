"""gate.py: no answer within WAIT_S -> deny (the safe option); an answer in time still counts; /pending reports wait_s."""
import importlib.util, pathlib, threading, time

def _gate(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("gate_under_test", pathlib.Path(__file__).parent.parent / "files" / "gate.py")
    g = importlib.util.module_from_spec(spec)
    monkeypatch.setattr("sys.argv", ["gate.py", str(tmp_path / "ask.sock"), str(tmp_path / "ui.sock"), str(tmp_path)])
    spec.loader.exec_module(g)                            # module level only reads argv; the servers start in main
    return g

def test_default_wait_is_two_minutes(tmp_path, monkeypatch):
    assert _gate(tmp_path, monkeypatch).WAIT_S == 120

def test_no_answer_denies(tmp_path, monkeypatch):
    g = _gate(tmp_path, monkeypatch); monkeypatch.setattr(g, "WAIT_S", 0.5)
    t = time.time(); r = g.ask("br_click", "c1", "click Buy now")
    assert r["allow"] is False and "denied automatically" in r["why"] and time.time() - t < 3
    assert not g.PENDING                                  # nothing left that a late click could approve

def test_answer_in_time_counts(tmp_path, monkeypatch):
    g = _gate(tmp_path, monkeypatch); monkeypatch.setattr(g, "WAIT_S", 5)
    def click():
        end = time.time() + 3
        while not g.PENDING and time.time() < end: time.sleep(0.02)
        if g.PENDING: g.decide(next(iter(g.PENDING)), "once")
    threading.Thread(target=click, daemon=True).start()
    assert g.ask("br_click", "c1", "click")["allow"] is True
