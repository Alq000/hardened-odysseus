"""titan adaptive thinking tiers (src/titan_thinking.py): the eval tasks stay 'full', quick facts 'none'."""
import importlib.util, os, pathlib, tomllib
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("titan_thinking", os.path.join(HERE, "..", "src", "titan_thinking.py"))
T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)


def test_examples():
    assert T.classify("hey")[0] == "none"
    assert T.classify("What's the capital of Australia?") == ("none", 0)
    assert T.classify("How does a fridge keep things cold?")[0] == "short"
    assert T.classify("How does a fridge keep things cold?")[1] == T.budget_short()
    for m in ("Search the web for the latest Python release and cite sources.",
              "Open https://example.com and tell me what it says.",
              "Find the bug:\ndef f(x):\n  return x+1\n\nprint(f('a'))",
              "What is 2^100 exactly?", "Draw a watercolor lighthouse.", "Remember that I like Helix."):
        assert T.classify(m) == ("full", None), m


def test_agentic_context_forces_full():
    assert T.classify("hey", prior_tool_calls=2)[0] == "full"
    assert T.classify("thanks", has_attachments=True)[0] == "full"


def test_followups_inherit_higher_tier_only():
    assert T.classify("Now plot a histogram of them.", prior_tier="full")[0] == "full"
    assert T.classify("And how long by train?", prior_tier="short")[0] == "short"
    assert T.classify("What's the capital of Australia?", prior_tier="none")[0] == "none"
    long_new = "How do vaccines work, and why do some need boosters while others last for life?"
    assert T.classify(long_new, prior_tier="full")[0] == "short"     # a new, unrelated question


def test_budget_env(monkeypatch):
    monkeypatch.setenv("TITAN_THINK_BUDGET_SHORT", "300")
    assert T.classify("Why is the sky blue?") == ("short", 300)
    monkeypatch.setenv("TITAN_THINK_BUDGET_SHORT", "junk")
    assert T.budget_short() == 512


def test_glue_inert_unless_enabled(monkeypatch):
    monkeypatch.delenv("TITAN_ADAPTIVE_THINKING", raising=False)
    assert T.decide("s", "hi") is None
    monkeypatch.setenv("TITAN_ADAPTIVE_THINKING", "1")
    assert T.decide("s1", "hi") == ("none", 0)
    assert T.decide("s1", "hi", thinking_mode="off") is None           # explicit off is respected


def test_glue_agentic_followup_and_payload(monkeypatch):
    monkeypatch.setenv("TITAN_ADAPTIVE_THINKING", "1")
    monkeypatch.setenv("TITAN_THINK_BUDGET_NONE", "16")
    hist = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y", "metadata": {"tool_events": [{}, {}]}}]
    assert T.decide("s2", "thanks", history=hist) == ("full", None)     # right after a tool-using reply
    assert T.decide("s3", "thanks")[0] == "none" and T.decide("s4", "thanks")[1] == 16
    tok = T.CURRENT.set(("short", 512))
    try:
        p = {}; T.apply_payload(p, local=True); assert p == {"thinking_token_budget": 512}
        p = {}; T.apply_payload(p, local=False); assert p == {}          # hosted APIs never get the field
        assert T.metrics() == {"thinking_tier": "short", "thinking_budget": 512}
    finally:
        T.CURRENT.reset(tok)
    p = {}; T.apply_payload(p, local=True); assert p == {} and T.metrics() == {}
