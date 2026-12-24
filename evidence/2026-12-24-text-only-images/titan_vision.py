"""titan patch 43: a model server without image input answers a request carrying images with HTTP 400 ("At most 0
image(s) may be provided in one prompt" on vLLM) and the whole agent turn dies (e.g. after ws_view_image).
stream() wraps the OpenAI-compatible streaming request in llm_core: on exactly that 400 it retries once with every
image replaced by a short text note, and remembers the endpoint+model for this process, so later requests are sent
without images straight away. Works for any model / endpoint - nothing is hardcoded; patch 17's endpoint list
still applies first."""
import contextlib
import logging

logger = logging.getLogger(__name__)

NOTE = "[Image omitted: this model has no image input. Check the file with tools instead.]"
_MARKERS = ("at most 0 image(s)", "image input is not supported", "does not support image",
            "is not a multimodal model", "images are not supported")
_TEXT_ONLY = set()


def _key(url, model):
    return (str(url or "").lower().split("/chat/completions")[0].rstrip("/"), str(model or "").lower())


def is_no_image_error(status, raw):
    return status == 400 and any(m in str(raw or "").lower() for m in _MARKERS)


def has_images(payload):
    for m in (payload or {}).get("messages") or ():
        c = m.get("content") if isinstance(m, dict) else None
        if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "image_url" for b in c):
            return True
    return False


def strip_images(payload):
    """Replace image_url blocks with NOTE (copies the affected messages; the caller's history is untouched).
    -> number of images removed."""
    n = 0
    out = []
    for m in payload.get("messages") or []:
        c = m.get("content") if isinstance(m, dict) else None
        if not (isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "image_url" for b in c)):
            out.append(m)
            continue
        texts, imgs = [], 0
        for b in c:
            if isinstance(b, dict) and b.get("type") == "image_url":
                imgs += 1
            elif isinstance(b, dict) and b.get("type") == "text":
                texts.append(str(b.get("text") or ""))
            elif isinstance(b, str):
                texts.append(b)
        n += imgs
        mm = dict(m)
        mm["content"] = "\n".join(t for t in texts + [NOTE] if t)
        out.append(mm)
    payload["messages"] = out
    return n


@contextlib.asynccontextmanager
async def stream(client, url, payload, headers, timeout, model):
    key = _key(url, model)
    if key in _TEXT_ONLY and has_images(payload):
        strip_images(payload)
    retry = False
    async with client.stream('POST', url, json=payload, headers=headers, timeout=timeout) as r:
        if r.status_code == 400 and has_images(payload):
            raw = (await r.aread()).decode(errors="replace")   # cached: the caller's r.aread() gets it again
            retry = is_no_image_error(400, raw)
        if not retry:
            yield r
            return
    _TEXT_ONLY.add(key)
    n = strip_images(payload)
    logger.warning("titan patch 43: %s (%s) takes no images; retrying without %d image(s), and sending none "
                   "from now on", key[0], model, n)
    async with client.stream('POST', url, json=payload, headers=headers, timeout=timeout) as r:
        yield r
