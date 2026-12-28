#!/usr/bin/env python3
"""MTP stability burst against http://gpu:8000: 16 parallel streaming requests (~15K-token prompts, 400 tokens out)
plus one 40K-token request at the same time. Prints ok/failed counts; exit 1 if any request failed or the server died."""
import json, sys, concurrent.futures as cf, urllib.request
URL = "http://gpu:8000/v1/chat/completions"
model = json.load(urllib.request.urlopen("http://gpu:8000/v1/models"))["data"][0]["id"]
sys.path.insert(0, "/work/evals/speed"); from qwen4_speed import corpus
base = corpus()
def req(i, chars):
    text = (base * (1 + chars // max(1, len(base))))[i * 997: i * 997 + chars]
    body = {"model": model, "max_tokens": 400, "temperature": 0.7, "stream": False,
            "messages": [{"role": "user", "content": text + "\n\nSummarise the text above in detail."}],
            "chat_template_kwargs": {"enable_thinking": False}}
    try:
        r = json.load(urllib.request.urlopen(urllib.request.Request(URL, json.dumps(body).encode(),
                      {"Content-Type": "application/json"}), timeout=600))
        return "ok", r["usage"]["prompt_tokens"], r["usage"]["completion_tokens"]
    except Exception as e:
        return "FAIL " + str(e)[:120], 0, 0
with cf.ThreadPoolExecutor(17) as ex:
    futs = [ex.submit(req, i, 55000) for i in range(16)] + [ex.submit(req, 99, 150000)]
    res = [f.result() for f in futs]
ok = sum(r[0] == "ok" for r in res)
print(f"ok {ok}/17  prompt tokens {[r[1] for r in res]}")
for r in res:
    if r[0] != "ok": print(r[0])
sys.exit(0 if ok == 17 else 1)
