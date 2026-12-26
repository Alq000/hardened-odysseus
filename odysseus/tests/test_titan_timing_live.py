from src import titan_timing as T


class Clock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t


def test_live_gate_events_win_over_the_routes_burst():
    c = Clock(); t = T.Timer(clock=c); T.bind(t)
    for i in range(10):                       # live, inside the gate: 10 thinking deltas over 2 s
        c.t = i * 0.2; T.observe_live({"delta": "x", "thinking": True})
    c.t = 2.0; T.observe_live({"delta": "answer"})
    c.t = 5.0                                 # the route gets the replayed burst at the end
    for _ in range(10):
        t.observe({"delta": "x", "thinking": True})
    t.observe({"delta": "answer"})
    s = t.summary()
    assert s["thinking_tokens_est"] == 10 and s["thinking_time_s"] == 2.0


def test_without_a_gate_the_route_measures():
    c = Clock(); t = T.Timer(clock=c)
    for i in range(5):
        c.t = i; t.observe({"delta": "x", "thinking": True})
    c.t = 5; t.observe({"delta": "a"})
    assert t.summary()["thinking_time_s"] == 5.0
