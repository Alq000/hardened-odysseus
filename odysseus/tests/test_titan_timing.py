"""titan patch 40 (src/titan_timing.py)."""
import glob, importlib.util, json, os, time
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("titan_timing", os.path.join(HERE, "..", "src", "titan_timing.py"))
T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)


class Clock:
    def __init__(self): self.t = 100.0
    def __call__(self): return self.t


def test_thinking_tools_and_answer():
    c = Clock(); t = T.Timer(clock=c)
    for i in range(5):
        t.observe({"delta": "x", "thinking": True, "round": 1}); c.t += 0.5      # 100.0 .. 102.5
    t.observe({"type": "tool_start", "tool": "a"}); c.t += 1.0                    # thinking ends at 102.5
    t.observe({"type": "tool_start", "tool": "b"}); c.t += 2.0                    # overlapping
    t.observe({"type": "tool_output", "tool": "a"}); c.t += 1.0
    t.observe({"type": "tool_output", "tool": "b"})                                # tools 102.5 .. 106.5 = 4.0
    t.observe({"delta": "y", "thinking": True, "round": 2}); c.t += 1.0
    t.observe({"delta": "Answer", "thinking": False, "round": 2}); c.t += 3.0      # 1.0 more thinking
    t.observe({"type": "metrics", "data": {}})
    assert t.summary() == {"thinking_time_s": 3.5, "thinking_tokens_est": 6, "tool_time_s": 4.0}


def test_nothing_and_unmatched_tool():
    c = Clock(); t = T.Timer(clock=c)
    t.observe({"delta": "hi", "thinking": False}); t.observe("junk"); t.observe({"type": "tool_output"})
    assert t.summary() == {}
    t.observe({"type": "tool_start"}); c.t += 5                                    # waits for approval, no output
    assert t.summary() == {}


def test_replay_recorded_stream_is_cheap():
    runs = sorted(glob.glob("/work/evals/runs/*glm53*/*/events.jsonl"))
    if not runs:
        return
    evs = [json.loads(l) for l in open(runs[0])]
    t = T.Timer(); t0 = time.perf_counter()
    for e in evs:
        t.observe(e)
    per = (time.perf_counter() - t0) / len(evs) * 1e6
    s = t.summary()
    assert per < 20, f"{per:.1f} us/event"
    assert s.get("thinking_tokens_est", 0) == sum(1 for e in evs if e.get("thinking") and "delta" in e)
