#!/usr/bin/env python3
"""qwen4_speed.py LABEL OUT.jsonl [--ctx 2000,15000,40000] [--reps 3] [--gen 300] [--url http://gpu:8000]

Decode speed of the running server at several context lengths. Each request: a realistic long document (Odysseus's
own docs + source, cut to the target token count with the server's tokenizer) + "summarize it", streamed,
temperature 0, ignore_eos so every run generates exactly --gen tokens. Per request:
  ttft_s           time to the first token (prefill)
  decode_tok_s     (tokens - 1) / (time of last token - time of first token)
A different document offset per repetition so the prefix cache never serves the prompt. Appends one JSON line per
request; prints median and min-max per context."""
import argparse, glob, json, os, statistics as st, sys, time, urllib.request


def corpus():
    parts = []
    for pat in ("/work/odysseus/docs/**/*.md", "/work/odysseus/src/**/*.py", "/work/odysseus/static/js/*.js"):
        for p in sorted(glob.glob(pat, recursive=True)):
            try:
                parts.append(f"\n\n### {os.path.relpath(p, '/work/odysseus')}\n" + open(p, errors="replace").read())
            except OSError:
                pass
    return "".join(parts)


def post(url, body, stream=False, timeout=900):
    r = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(r, timeout=timeout) if stream else json.load(urllib.request.urlopen(r, timeout=timeout))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("label")
    ap.add_argument("out")
    ap.add_argument("--ctx", default="2000,15000,40000")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--gen", type=int, default=300)
    ap.add_argument("--url", default="http://gpu:8000")
    a = ap.parse_args()
    info = json.load(urllib.request.urlopen(f"{a.url}/v1/models"))["data"][0]
    model, max_len = info["id"], info.get("max_model_len") or 10**9
    text = corpus()
    # /tokenize rejects texts longer than the server's max_model_len -> tokenize in pieces
    toks, step = [], 12000
    for i in range(0, len(text), step):
        toks += post(f"{a.url}/tokenize", {"model": model, "prompt": text[i:i + step],
                                          "add_special_tokens": False})["tokens"]
    print(f"corpus {len(toks)} tokens", flush=True)
    summary = {}
    for ctx in [int(x) for x in a.ctx.split(",")]:
        if ctx + a.gen + 300 > max_len:   # the server can't hold this context: record that, don't fake it
            r = {"label": a.label, "ctx": ctx, "skipped": f"max_model_len {max_len}", "t": time.time()}
            open(a.out, "a").write(json.dumps(r) + "\n")
            print(f"{a.label} ctx {ctx}: SKIPPED (server max_model_len {max_len})", flush=True)
            continue
        rows = []
        for rep in range(a.reps):
            off = (rep * 7919 + ctx) % max(1, len(toks) - ctx)
            doc = post(f"{a.url}/detokenize", {"model": model, "tokens": toks[off:off + ctx]})["prompt"]
            body = {"model": model, "stream": True, "temperature": 0, "max_tokens": a.gen, "ignore_eos": True,
                    "chat_template_kwargs": {"enable_thinking": False},
                    "messages": [{"role": "user", "content": doc + "\n\nSummarize the document above in detail: "
                                  "what each part does and how the parts connect."}]}
            t0 = time.perf_counter()
            times, n = [], 0
            with post(f"{a.url}/v1/chat/completions", body, stream=True) as resp:
                for line in resp:
                    line = line.strip()
                    if not line.startswith(b"data: ") or line == b"data: [DONE]":
                        continue
                    ch = json.loads(line[6:])["choices"]
                    if ch and (ch[0]["delta"].get("content") or ch[0]["delta"].get("reasoning_content")):
                        times.append(time.perf_counter())
            usage_n = len(times)
            r = {"label": a.label, "ctx": ctx, "rep": rep, "chunks": usage_n, "ttft_s": round(times[0] - t0, 3),
                 "decode_tok_s": round((a.gen - 1) / (times[-1] - times[0]), 2), "gen": a.gen, "t": time.time()}
            rows.append(r)
            open(a.out, "a").write(json.dumps(r) + "\n")
            print(f"  {a.label} ctx {ctx} rep {rep}: ttft {r['ttft_s']} s, decode {r['decode_tok_s']} tok/s", flush=True)
        d = [r["decode_tok_s"] for r in rows]
        tt = [r["ttft_s"] for r in rows]
        summary[ctx] = f"decode median {st.median(d):.1f} tok/s ({min(d):.1f}-{max(d):.1f}), ttft median {st.median(tt):.2f} s"
        print(f"{a.label} ctx {ctx}: {summary[ctx]}", flush=True)


if __name__ == "__main__":
    main()
