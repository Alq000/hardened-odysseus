"""titan patch 42: harness notes stay where they were added (off unless TITAN_TRAILING_NOTES=1).

Odysseus adds mid-turn instructions (loop breaker, "assess the sources", tool-availability corrections, ...) as
system messages, and llm_core merges every system message into the FIRST one. That puts the instruction far from
where the model is reading, and it rewrites the system prompt, so the prefix cache is lost from there on: in the
qwen4 eval baseline, calls whose system prompt changed got 16% cache hits (8.4K tokens recomputed per call) vs 86%
(2.3K) for the others. With the switch on, a system message that comes after the conversation has started is sent,
in place, as a user-role message marked as a harness note; the leading system prompt is unchanged."""
import os

NOTE_PREFIX = "[Note from the agent harness, not the user]\n"


def enabled():
    """On with env TITAN_TRAILING_NOTES=1 or the setting titan_trailing_notes (Settings JSON; titan patch 54)."""
    if os.environ.get("TITAN_TRAILING_NOTES", "").strip() == "1":
        return True
    try:
        from src.settings import get_setting
        return str(get_setting("titan_trailing_notes", False)).strip().lower() in ("1", "true", "on")
    except Exception:  # noqa: BLE001
        return False


def trailing_notes(messages):
    if not enabled() or not isinstance(messages, list):
        return messages
    out, started = [], False
    for m in messages:
        if isinstance(m, dict) and m.get("role") == "system" and started and isinstance(m.get("content"), str):
            out.append({"role": "user", "content": NOTE_PREFIX + m["content"]})
            continue
        if isinstance(m, dict) and m.get("role") != "system":
            started = True
        out.append(m)
    return out
