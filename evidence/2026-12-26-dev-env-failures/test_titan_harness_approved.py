"""titan patch 59: an approval continuation whose exact approved action is rejected by dispatch (blocked / needs a new
approval) ends the turn with that message, as Odysseus's own loop does; the model is not asked to improvise.
An approved action that runs (or fails normally) still goes back to the model."""
import types
import pytest

from tests.test_titan_harness import FakeLLM, llm, backend, collect, make_turn   # noqa: F401  (fixtures)


def approval():
    pending = types.SimpleNamespace(tool_name="manage_memory", content='{"action": "search", "query": "city"}',
                                    external_untrusted_context_seen=False)
    return types.SimpleNamespace(pending=pending, allow_remaining_actions=False)


def test_rejected_approved_action_ends_the_turn(llm, monkeypatch, backend):
    FakeLLM.script = [{"content": "I will improvise something else."}]
    executed = []
    t = make_turn(llm, monkeypatch, executed, exact_approval=approval(),
                  result={"error": "Approved action has no sealed owned resource identity", "blocked": True, "exit_code": 1})
    evs, raw = collect(t, backend)
    assert [x[0] for x in executed] == ["manage_memory"]            # the approved action itself ran through dispatch
    assert FakeLLM.seen == []                                       # ... and the model was not called afterwards
    msg = "The approved manage_memory action could not run: Approved action has no sealed owned resource identity"
    assert any(e.get("type") == "final_response" and e["content"] == msg for e in evs)
    assert "".join(e["delta"] for e in evs if "delta" in e and not e.get("thinking")) == msg
    m = [e for e in evs if e.get("type") == "metrics"]
    assert m and m[-1]["data"]["approved_action_rejected"] is True and raw[-1] == "data: [DONE]\n\n"


def test_successful_or_normally_failing_approved_action_goes_back_to_the_model(llm, monkeypatch, backend):
    for result in ({"output": "Berlin", "exit_code": 0}, {"error": "network unreachable", "exit_code": 1}):
        FakeLLM.script, FakeLLM.seen = [{"content": "Done."}], []
        executed = []
        evs, _ = collect(make_turn(llm, monkeypatch, executed, exact_approval=approval(), result=result), backend)
        assert [x[0] for x in executed] == ["manage_memory"] and len(FakeLLM.seen) == 1
        sent = str(FakeLLM.seen[0]["messages"])
        assert "The user approved manage_memory" in sent
        assert not any(e.get("type") == "metrics" and e["data"].get("approved_action_rejected") for e in evs)
