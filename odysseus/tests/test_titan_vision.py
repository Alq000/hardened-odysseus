"""titan patch 43 (src/titan_vision.py): retry once without images on a 'no image input' 400."""
import asyncio, importlib.util, json, os
import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("titan_vision", os.path.join(HERE, "..", "src", "titan_vision.py"))
V = importlib.util.module_from_spec(spec); spec.loader.exec_module(V)

VLLM_400 = ('{"error":{"message":"At most 0 image(s) may be provided in one prompt. (parameter=image)",'
            '"type":"BadRequestError","param":"image","code":400}}')
IMG = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}


def server(seen, text_only=True, other_400=False):
    def handler(req):
        body = json.loads(req.content)
        seen.append(body)
        imgs = sum(1 for m in body["messages"] if isinstance(m["content"], list)
                   for b in m["content"] if b.get("type") == "image_url")
        if other_400:
            return httpx.Response(400, text='{"error":{"message":"bad tool schema"}}')
        if imgs and text_only:
            return httpx.Response(400, text=VLLM_400)
        return httpx.Response(200, text="data: ok\n\n")
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def payload():
    hist_msg = {"role": "user", "content": [{"type": "text", "text": "Here is the image"}, IMG]}
    return {"model": "m", "messages": [{"role": "system", "content": "s"}, hist_msg]}, hist_msg


async def go(client, p, url="http://127.0.0.1:8092/v1/chat/completions", model="GLM"):
    async with V.stream(client, url, p, {}, 30, model) as r:
        return r.status_code, (await r.aread()).decode()


def test_retry_without_images_and_remember():
    V._TEXT_ONLY.clear()
    seen = []
    p, hist_msg = payload()
    st, body = asyncio.run(go(server(seen), p))
    assert st == 200 and body == "data: ok\n\n"
    assert len(seen) == 2                                         # failed once, retried once
    assert seen[1]["messages"][1]["content"] == "Here is the image\n" + V.NOTE
    assert hist_msg["content"][1] is IMG                          # the caller's history is not modified
    seen.clear()
    p2, _ = payload()
    st, _ = asyncio.run(go(server(seen), p2))                     # remembered: no failing request any more
    assert st == 200 and len(seen) == 1 and not V.has_images(seen[0])


def test_vision_server_untouched():
    V._TEXT_ONLY.clear()
    seen = []
    p, _ = payload()
    st, _ = asyncio.run(go(server(seen, text_only=False), p, model="qwen4"))
    assert st == 200 and len(seen) == 1 and V.has_images(seen[0])


def test_other_400_passes_through_with_body():
    V._TEXT_ONLY.clear()
    seen = []
    p, _ = payload()
    st, body = asyncio.run(go(server(seen, other_400=True), p))
    assert st == 400 and "bad tool schema" in body and len(seen) == 1
    assert not V._TEXT_ONLY


def test_no_images_no_extra_work():
    V._TEXT_ONLY.clear()
    seen = []
    p = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    st, _ = asyncio.run(go(server(seen), p))
    assert st == 200 and len(seen) == 1


def test_remembered_per_endpoint_and_model():
    V._TEXT_ONLY.clear()
    V._TEXT_ONLY.add(V._key("http://127.0.0.1:8092/v1/chat/completions", "GLM"))
    seen = []
    p, _ = payload()
    asyncio.run(go(server(seen, text_only=False), p, url="http://127.0.0.1:8091/v1/chat/completions"))
    assert V.has_images(seen[0])                                  # other endpoint keeps its images
