"""titan: adaptive thinking tier per message (none / short / full) for the local reasoning models (glm53, qwen4).

A cheap, deterministic classification (no model call, ~microseconds) of the user's latest message:
  full  - research, anything needing tools or current information, multi-step work, code, maths, long requests,
          follow-ups inside an agentic task. Thinking stays fully on (no budget).
  short - explanations, how-tos, advice: thinking on with a small budget (budget forcing in vLLM).
  none  - quick facts, greetings, yes/no trivia, one-liners: thinking off.
When unsure it picks the HIGHER tier: quality first, the savings come from the obvious cases.
Budgets come from env (TITAN_THINK_BUDGET_SHORT, default 512 tokens) so they can be tuned without a patch.
"""
import os
import re

_FULL = re.compile(r"""(
    \bsearch\b|\blook\s*(it\s*)?up\b|\bfind\b|\blatest\b|\bcurrent(ly)?\b|\btoday\b|\bthis\s+(week|year|month)\b|
    \bnews\b|\bsources?\b|\bcite\b|\bcitations?\b|\bresearch\b|\bbrowse\b|\bwebsite\b|\bpage\b|https?://|www\.|
    \b(open|click|visit|go\s+to)\b|\bfile\b|\bfolder\b|\bworkspace\b|\bcsv\b|\bpdf\b|\bdownload\b|\bupload\b|
    \brun\b|\bexecute\b|\bscript\b|\bcode\b|\bprogram\b|\bdebug\b|\bbug\b|\bfix\b|\brefactor\b|\bimplement\b|
    \btests?\b|\bpython\b(?!\s+virtual)|\bjavascript\b|\bsql\b|\bregex\b|\bcalculate\b|\bcompute\b|\bsolve\b|
    \bprove\b|\banaly[sz]e\b|\banalysis\b|\bplan\b|\bschedule\b|\bitinerary\b|\bcompare\b.*\b(and|vs|with)\b|
    \bstep[\s-]by[\s-]step\b|\bremind\b|\bcalendar\b|\bemail\b|\bmail\b|\bsend\b|\bbook\b|\border\b|\bbuy\b|
    \bpicture\b|\bimage\b|\bphoto\b|\bdraw\b|\bvideo\b|\bmemory\b|\bremember\b|\bnote\b|\bwhich\s+rfc\b|
    \bprice\b|\bweather\b|\bscore\b|\bstock\b|\brelease[sd]?\b|\bversion\b|\bwikipedia\b|\binfobox\b|
    \bpopulation\b|\bfounded\b|\bcreate\b|\baccount\b|\bsign\s*up\b|\blog\s*in\b|\blogos?\b|\bideas\b|\bdesign\b|
    \bwrite\s+(me\s+)?(a|an)\s+(essay|report|article|story|letter|email|proposal|cover)\b
)""", re.I | re.X)
_MATH = re.compile(r"\d\s*[-+*/^%]\s*\d|\b\d{4,}\b.*\b\d{2,}\b|∫|√|\bderivative\b|\bintegral\b|\bequation\b")
_NONE = re.compile(r"""^(
    (hi|hey|hello|thanks|thank\s+you|ok(ay)?|cool|nice|great|good\s+(morning|night|evening))\b[\s!.?]*$|
    (what('?s|\s+is)\s+the\s+(capital|population|currency|boiling\s+point|speed|height|tallest|largest|
       smallest|longest|chemical\s+symbol)\b)|
    (how\s+(many|much|tall|far|old|long|fast|big|heavy|deep|hot|cold)\b)|(do(es)?\s+\w+\s+(or\s+\w+\s+)?(have|boil|contain)\b)|(who\s+(is|was|wrote|painted|invented|discovered)\b)|
    (when\s+(did|was|is)\b)|(where\s+(is|was)\b)|(is\s+it\s+true\b)|(do(es)?\s+\w+\s+have\b)|
    (can\s+you\s+see\b)|(what\s+year\b)|(how\s+do\s+i\s+(take\s+a\s+screenshot|undo|make\s+a\s+python\s+virtual))
)""", re.I | re.X)


def budget_short():
    try:
        return max(64, int(os.environ.get("TITAN_THINK_BUDGET_SHORT", "512")))
    except ValueError:
        return 512


_ORDER = {"none": 0, "short": 1, "full": 2}
_FOLLOWUP = re.compile(r"^(and|now|also|then|ok|okay|so|but|what about|how about|same|again|it|that|this|those|"
                       r"them|add|remove|change|make it|pick|use|try|no[,.!]? i meant)\b", re.I)


def classify(message, *, prior_tool_calls=0, has_attachments=False, prior_tier=None):
    """-> (tier, thinking_token_budget or None). prior_tier = the tier of the previous user turn in this chat."""
    m = (message or "").strip()
    if has_attachments or prior_tool_calls > 0:
        return "full", None                     # inside agentic work, or files/images involved
    own = _classify(m)
    if prior_tier in _ORDER and _ORDER[prior_tier] > _ORDER[own[0]] and len(m.split()) <= 15 \
            and (_FOLLOWUP.search(m) or len(m.split()) <= 6):
        return (prior_tier, None if prior_tier == "full" else (0 if prior_tier == "none" else budget_short()))
    return own


def _classify(m):
    if len(m) > 400 or m.count("\n") >= 4 or m.count("?") >= 3:
        return "full", None                     # long or multi-part requests
    if _FULL.search(m) or _MATH.search(m):
        return "full", None
    words = len(m.split())
    if words <= 14 and _NONE.search(m):
        return "none", 0
    return "short", budget_short()


# ---- runtime glue (titan patch 41). Inert unless TITAN_ADAPTIVE_THINKING=1.
# The tier only sets vLLM's sampler-side `thinking_token_budget`; the prompt is never changed (GLM-5.3 and Qwen4 put
# their effort / thinking switch at the START of the prompt, so switching those per turn would throw away the whole
# prefix cache). A user's explicit "thinking off" is respected and never turned back on.
import contextvars

CURRENT = contextvars.ContextVar("titan_thinking", default=None)    # (tier, budget or None) for this request
_last_tier = {}


def enabled():
    """On with env TITAN_ADAPTIVE_THINKING=1 or the setting titan_adaptive_thinking (Settings JSON)."""
    if os.environ.get("TITAN_ADAPTIVE_THINKING", "").strip() == "1":
        return True
    try:
        from src.settings import get_setting
        return str(get_setting("titan_adaptive_thinking", False)).strip().lower() in ("1", "true", "on")
    except Exception:  # noqa: BLE001
        return False


def budget_none():
    try:
        return max(0, int(os.environ.get("TITAN_THINK_BUDGET_NONE", "0")))
    except ValueError:
        return 0


def _role_md(m):
    role = getattr(m, "role", None) if not isinstance(m, dict) else m.get("role")
    md = getattr(m, "metadata", None) if not isinstance(m, dict) else m.get("metadata")
    return role, md if isinstance(md, dict) else {}


def prior_tool_calls(history):
    """Tool calls in the latest assistant reply of this chat (0 if none / no history)."""
    for m in reversed(list(history or [])[-12:]):
        role, md = _role_md(m)
        if role == "assistant":
            ev = md.get("tool_events")
            return len(ev) if isinstance(ev, list) else 0
    return 0


def decide(session_id, message, *, history=None, has_attachments=False, thinking_mode=None):
    """-> (tier, budget) for this request, or None when adaptive thinking is off / the user turned thinking off."""
    if not enabled() or thinking_mode == "off":
        return None
    tier, budget = classify(message, prior_tool_calls=prior_tool_calls(history), has_attachments=has_attachments,
                            prior_tier=_last_tier.get(session_id))
    if tier == "none":
        budget = budget_none()
    if len(_last_tier) > 2000:
        _last_tier.clear()
    _last_tier[session_id] = tier
    return tier, budget


def apply_payload(payload, local):
    """Called where the request body for a local endpoint is built."""
    d = CURRENT.get()
    if d and local and d[1] is not None and isinstance(payload, dict):
        payload["thinking_token_budget"] = int(d[1])


def metrics():
    d = CURRENT.get()
    return {"thinking_tier": d[0], "thinking_budget": d[1]} if d else {}
