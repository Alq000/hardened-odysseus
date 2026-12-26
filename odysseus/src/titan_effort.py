"""titan patch 60: a default reasoning effort for chats that haven't picked one (setting titan_default_effort).
Empty (the default) = no change: the model's own default applies (GLM-5.3's chat template: max). An explicit choice
in the chat (the per-chat Effort control, or a request field) always wins, and the result still goes through
validate_reasoning_effort, so a model without that level gets no effort at all."""


def default_effort(current):
    if current:
        return current
    try:
        from src.settings import get_setting
        value = str(get_setting("titan_default_effort", "") or "").strip().lower()
    except Exception:
        return None
    return value or None
