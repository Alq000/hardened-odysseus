"""titan patch 55: the alternative agent loops send the same UI events as Odysseus's loop for tool results
(web sources, document editor stream/update/suggestions, UI changes, plan updates, generated images)."""
import json

from src.titan_harness.turn import Turn
from src.tool_types import ToolBlock


def events(gen):
    out = []
    for chunk in gen:
        assert chunk.startswith("data: ") and chunk.endswith("\n\n")
        out.append(json.loads(chunk[6:]))
    return out


T = Turn.__new__(Turn)     # the event helpers don't touch turn state


def test_web_search_sources_become_chips_and_leave_the_model_text():
    res = {"output": 'Result one\nResult two\n<!-- SOURCES:[{"url": "https://a.example", "title": "A"}] -->', "exit_code": 0}
    ev = events(T._ui_events(ToolBlock("web_search", "q"), res))
    assert ev == [{"type": "web_sources", "data": [{"url": "https://a.example", "title": "A"}]}]
    assert res["output"] == "Result one\nResult two"


def test_bad_sources_marker_is_left_alone():
    res = {"output": "x <!-- SOURCES:not json -->", "exit_code": 0}
    assert events(T._ui_events(ToolBlock("web_search", "q"), res)) == []
    assert res["output"] == "x <!-- SOURCES:not json -->"


def test_created_document_streams_into_the_editor_then_updates():
    res = {"action": "create", "doc_id": "d1", "content": "hello", "version": 1, "title": "Notes", "exit_code": 0}
    ev = events(T._ui_events(ToolBlock("create_document", "Notes\nHello world, this is the text."), res))
    assert [e["type"] for e in ev] == ["doc_stream_open", "doc_stream_delta", "doc_update"]
    assert ev[-1] == {"type": "doc_update", "doc_id": "d1", "content": "hello", "version": 1, "title": "Notes", "language": None}


def test_suggestions_go_to_the_editor():
    res = {"action": "suggest", "doc_id": "d1", "suggestions": [{"find": "a", "replace": "b"}], "exit_code": 0}
    ev = events(T._ui_events(ToolBlock("suggest_document", "x"), res))
    assert ev[-1] == {"type": "doc_suggestions", "doc_id": "d1", "suggestions": [{"find": "a", "replace": "b"}]}


def test_failed_document_tool_does_not_touch_the_editor():
    res = {"error": "denied", "exit_code": 1}
    assert events(T._ui_events(ToolBlock("create_document", "Notes\nhello"), res)) == []


def test_ui_control_and_plan_update():
    res = {"ui_event": "set_theme", "value": "dark", "plan_update": {"steps": [{"done": True}]}, "exit_code": 0}
    ev = events(T._ui_events(ToolBlock("update_plan", "{}"), res))
    assert ev == [{"type": "ui_control", "data": res}, {"type": "plan_update", "data": {"steps": [{"done": True}]}}]


def test_generated_image_card():
    res = {"image_url": "/api/gallery/x.png", "image_id": "x", "image_prompt": "a cat", "exit_code": 0}
    ev = events(T._image_events(res))
    assert ev == [{"type": "generated_image", "url": "/api/gallery/x.png", "image_url": "/api/gallery/x.png",
                   "image_id": "x", "image_prompt": "a cat"}]
    assert events(T._image_events({"output": "no image"})) == []
