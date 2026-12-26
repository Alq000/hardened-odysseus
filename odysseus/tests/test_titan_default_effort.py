"""titan patch 60: setting titan_default_effort fills in the reasoning effort for chats without their own choice."""
import pathlib
from src import titan_effort as E
from src.chatgpt_subscription import validate_reasoning_effort

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_unset_setting_means_high(monkeypatch):
    monkeypatch.setattr("src.settings.get_setting", lambda k, d=None: d)
    assert E.default_effort(None) == "high" and E.default_effort("max") == "max"


def test_setting_default_keeps_the_models_own_default(monkeypatch):
    monkeypatch.setattr("src.settings.get_setting", lambda k, d=None: "default" if k == "titan_default_effort" else d)
    assert E.default_effort(None) is None


def test_setting_fills_in_only_when_the_chat_has_no_choice(monkeypatch):
    monkeypatch.setattr("src.settings.get_setting", lambda k, d=None: " High " if k == "titan_default_effort" else d)
    assert E.default_effort(None) == "high"
    assert E.default_effort("") == "high"
    assert E.default_effort("max") == "max"            # the chat's own choice wins
    assert E.default_effort("default") == "default"    # picking "default" explicitly keeps the model's default


def test_validation_still_applies():
    assert validate_reasoning_effort("GLM-5.3-Flash", "high") == "high"
    assert validate_reasoning_effort("GLM-5.3-Flash", "bogus") is None
    assert validate_reasoning_effort("GLM-5.3-Flash", "default") is None
    assert validate_reasoning_effort("some-local-model", "high") is None   # no levels -> no effort sent


def test_both_chat_routes_use_it_before_validation():
    src = (ROOT / "routes" / "chat_routes.py").read_text(encoding="utf-8")
    call = "reasoning_effort = _titan_default_effort(reasoning_effort)  # titan patch 60"
    assert src.count(call) == 2
    for i in [j for j in range(len(src)) if src.startswith(call, j)]:
        assert src.find("validate_reasoning_effort(sess.model, reasoning_effort)", i) - i < 300
