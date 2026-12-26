"""titan patch 60: a default reasoning effort for chats that haven't picked one (setting titan_default_effort).
Empty (the default) = "high" (12-26 measurements on GLM-5.3: agent tasks same success 88% at -64% time, chat answers
same correctness at -22% time vs the template's max). Set "default" for the model's own default (GLM-5.3: max). An explicit choice
in the chat (the per-chat Effort control, or a request field) always wins, and the result still goes through
validate_reasoning_effort, so a model without that level gets no effort at all."""

DEFAULT = "high"   # titan 12-26: see above


def default_effort(current):
    if current:
        return current
    try:
        from src.settings import get_setting
        value = str(get_setting("titan_default_effort", "") or "").strip().lower()
    except Exception:
        value = ""
    if value == "default":
        return None
    return value or DEFAULT
