"""titan patch 75: images from tools (ws_view_image, screenshots) reach the model as pixels in the thin loop - before,
only the tool's text line ("Image /work/x.png (800x600 px)") did, so the model never saw what it checked. A model
served text-only gets no pixels and is told it can't see the image. At most N images per request (server limit):
the user's own images are never touched, older tool images become a text note."""
from tests.test_titan_harness import FakeLLM, llm, collect, make_turn   # noqa: F401  (fixtures)
from src.titan_harness import thin

PNG = "iVBORw0KGgo="


def _images(body):
    return [p for m in body["messages"] if isinstance(m.get("content"), list)
            for p in m["content"] if isinstance(p, dict) and p.get("type") == "image_url"]


def _run(url, monkeypatch, can_see, n_images=1):
    result = {"output": "Image /work/app.png (800x600 px, shown at 800x600)", "exit_code": 0,
              "images": [{"data": PNG, "mimeType": "image/png"}] * n_images}
    t = make_turn(url, monkeypatch, [], result=result)
    monkeypatch.setattr("src.agent_loop._allow_visual_tool_evidence_for_model", lambda m, u="": can_see)
    FakeLLM.script = [{"calls": [("web_search", {"q": "x"})]}, {"content": "Looks fine."}]
    collect(t, thin)
    return FakeLLM.seen


def test_tool_image_reaches_the_model_as_pixels(llm, monkeypatch):
    seen = _run(llm, monkeypatch, can_see=True)
    assert _images(seen[0]) == []
    imgs = _images(seen[1])
    assert imgs == [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{PNG}"}}]
    msgs = seen[1]["messages"]
    i = next(k for k, m in enumerate(msgs) if isinstance(m.get("content"), list))
    assert msgs[i - 1]["role"] == "tool" and msgs[i]["role"] == "user"            # right after the tool result
    assert "not as you intended" in msgs[i]["content"][0]["text"]                  # guarded note, then the image


def test_text_only_model_gets_no_pixels_and_is_told(llm, monkeypatch):
    seen = _run(llm, monkeypatch, can_see=False)
    assert _images(seen[1]) == []
    tool = next(m for m in seen[1]["messages"] if m["role"] == "tool")
    assert "You cannot see this image" in tool["content"]


def test_unknown_visual_rule_means_no_pixels(llm, monkeypatch):
    result = {"output": "Image", "exit_code": 0, "images": [{"data": PNG, "mimeType": "image/png"}]}
    t = make_turn(llm, monkeypatch, [], result=result)
    monkeypatch.delattr("src.agent_loop._allow_visual_tool_evidence_for_model")   # rule missing -> fail closed
    FakeLLM.script = [{"calls": [("web_search", {"q": "x"})]}, {"content": "ok"}]
    collect(t, thin)
    assert _images(FakeLLM.seen[1]) == []


def test_image_limit_keeps_users_images_and_newest_tool_images():
    img = lambda tag: {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{tag}"}}
    user = {"role": "user", "content": [{"type": "text", "text": "make it like this"}, img("U")]}
    msgs = [user, thin.visual_message([img("A")]), thin.visual_message([img("B"), img("C")]),
            {"role": "user", "content": "nudge"}, thin.visual_message([img("D")])]
    thin.prune_images(msgs, 3)
    kept = [p["image_url"]["url"][-1] for m in msgs if isinstance(m["content"], list)
            for p in m["content"] if p.get("type") == "image_url"]
    assert kept == ["U", "C", "D"]                                          # user's 1 + newest 2 tool images
    assert "removed to stay within the image limit" in str(msgs[1]["content"]) + str(msgs[2]["content"])


def test_limit_setting(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_MAX_VISUAL_EVIDENCE_FRAMES", "5")
    assert thin.max_images() == 5
    monkeypatch.setenv("ODYSSEUS_MAX_VISUAL_EVIDENCE_FRAMES", "junk")
    assert thin.max_images() == 3


def test_server_refusing_images_gets_a_retry_without_them(llm, monkeypatch):
    """The endpoint list can be wrong (dev: 127.0.0.1:8092 isn't in TITAN_TEXT_ONLY_ENDPOINTS): if vLLM refuses images,
    they are replaced by a note, the call is retried once, and later images this turn go in as text only."""
    FakeLLM.reject_images = True
    result = {"output": "Image /work/app.png", "exit_code": 0, "images": [{"data": PNG, "mimeType": "image/png"}]}
    t = make_turn(llm, monkeypatch, [], result=result)
    monkeypatch.setattr("src.agent_loop._allow_visual_tool_evidence_for_model", lambda m, u="": True)
    FakeLLM.script = [{"calls": [("web_search", {"q": "x"})]}, {"calls": [("web_search", {"q": "y"})]},
                      {"content": "It is red."}]
    evs, _ = collect(t, thin)
    assert [bool(_images(b)) for b in FakeLLM.seen] == [False, True, False, False]   # refused once, then never again
    assert "image not shown" in str(FakeLLM.seen[2]["messages"])
    tools = [m["content"] for m in FakeLLM.seen[-1]["messages"] if m["role"] == "tool"]
    assert "You cannot see this image" in tools[1]                 # the second screenshot: told, no pixels
    assert not any(e.get("type") == "error" for e in evs)
