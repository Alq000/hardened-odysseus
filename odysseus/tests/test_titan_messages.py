"""titan patch 42 (src/titan_messages.py)."""
import importlib.util, os
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("titan_messages", os.path.join(HERE, "..", "src", "titan_messages.py"))
M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)
MSGS = [{"role": "system", "content": "A"}, {"role": "system", "content": "B"}, {"role": "user", "content": "q"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]}, {"role": "tool", "content": "r"},
        {"role": "system", "content": "Stop using tools."}]


def test_off_is_identity(monkeypatch):
    monkeypatch.delenv("TITAN_TRAILING_NOTES", raising=False)
    assert M.trailing_notes(MSGS) is MSGS


def test_on_keeps_leading_system_and_moves_nothing(monkeypatch):
    monkeypatch.setenv("TITAN_TRAILING_NOTES", "1")
    out = M.trailing_notes(MSGS)
    assert [m["role"] for m in out] == ["system", "system", "user", "assistant", "tool", "user"]
    assert out[:5] == MSGS[:5] and out[5]["content"] == M.NOTE_PREFIX + "Stop using tools."
    assert MSGS[5]["role"] == "system"                                  # input not mutated
    weird = [{"role": "user", "content": "q"}, {"role": "system", "content": [{"type": "text", "text": "x"}]}]
    assert M.trailing_notes(weird) == weird                              # structured content left alone
