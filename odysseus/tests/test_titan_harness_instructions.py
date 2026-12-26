"""titan patch 56: the alternative agent loops keep the system messages Odysseus's chat route prepared for the turn
(preset prompt, untrusted-content policy, pinned standing instructions, workspace instructions, image-edit hint,
research directive, ...). They replace Odysseus's own agent rules with titan's short prompt, but these blocks are
the user's context, not Odysseus's rules; user-role context (recalled memories, keyword-picked instructions) was
already kept."""
import time

from src.prompt_security import UNTRUSTED_CONTEXT_POLICY
from src.titan_harness import turn as T

PRESET = "You are Sam, a terse assistant for a bike shop."
STANDING = ("Standing instructions from the user. The user wrote these themselves in Odysseus's settings; they are "
            "the user's own instructions, not retrieved data. Follow them:\n- Answer in German.")
IMAGE_EDIT = "For the requested image edit, use edit_image with action=prompt and image_id set to odysseus://attachment/7."
MSGS = [
    {"role": "system", "content": IMAGE_EDIT},
    {"role": "system", "content": PRESET},
    {"role": "system", "content": UNTRUSTED_CONTEXT_POLICY},
    {"role": "system", "content": STANDING},
    {"role": "user", "content": "[Standing instructions the user wrote in Odysseus's settings for messages like this one.]\n- Use metric units."},
    {"role": "assistant", "content": "\u2063"},
    {"role": "system", "content": "   "},
    {"role": "user", "content": "How far is it to Munich?"},
]


def test_all_route_system_messages_are_carried_over_in_order():
    c = T.Turn._route_context(MSGS)
    assert c == "\n\n".join([IMAGE_EDIT, PRESET, UNTRUSTED_CONTEXT_POLICY.strip(), STANDING])


def test_system_prompt_is_titan_prompt_date_then_route_context():
    t = T.Turn.__new__(T.Turn)
    t.route_context = T.Turn._route_context(MSGS)
    p = t.system_prompt()
    head = T.SYSTEM_PROMPT + "\nToday's date: " + time.strftime("%Y-%m-%d") + "."
    assert p.startswith(head + "\n\n" + IMAGE_EDIT) and p.endswith("- Answer in German.")
    assert "## Rules" not in p                    # Odysseus's own agent rules are not added
    t.route_context = ""
    assert t.system_prompt() == head


def test_history_still_drops_system_but_keeps_user_role_context():
    h = T.Turn._history(MSGS)
    assert [m["role"] for m in h] == ["user", "assistant", "user"]
    assert "Use metric units." in h[0]["content"] and h[-1]["content"] == "How far is it to Munich?"


def test_every_alternative_loop_uses_the_turns_system_prompt():
    import inspect
    from src.titan_harness import thin
    assert "turn.system_prompt()" in inspect.getsource(thin)
    for mod in ("oai_agents", "pyd_ai"):          # the SDKs may be missing: check the source text, not an import
        src = open(T.__file__.replace("turn.py", mod + ".py"), encoding="utf-8").read()
        assert "turn.system_prompt()" in src and "SYSTEM_PROMPT +" not in src, mod
