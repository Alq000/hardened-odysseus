#!/usr/bin/env python3
"""Answer-fit eval: everyday questions through the dev Odysseus, then a rubric judge (local model, length-controlled).

  python3 answerfit.py run   --model qwen4 [--label baseline] [--only id,..] [--repeats N]
  python3 answerfit.py judge runs/answerfit-<...>          (judge with the model now behind the proxy)
  python3 answerfit.py report runs/answerfit-<...> [runs/answerfit-<other>]
  python3 answerfit.py sheet runs/answerfit-<...> [N]      (HTML sheet of N answers for the user to rate)

Per answer: thinking tokens, answer tokens, words, wall time, TTFT; judge scores 0-10 for correctness (must-haves),
completeness, fit. fit = mean(judge fit, deterministic length/format fit) so a judge that likes long answers
can't win alone; the judge also sees the word count and the target range and is told longer is not better.
"""
import argparse, glob, html, json, math, os, random, re, sys, time, tomllib, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "harness"))
import run as H   # noqa: E402

QS = {q["id"]: q for q in tomllib.load(open(os.path.join(HERE, "questions.toml"), "rb"))["q"]}


def stream_texts(recs):
    """thinking and answer text of the model calls (SSE deltas recorded by proxy.py)."""
    think, ans = [], []
    for r in recs:
        for ln in (r.get("response_raw") or "").splitlines():
            if not ln.startswith("data:") or ln.strip() == "data: [DONE]":
                continue
            try:
                d = json.loads(ln[5:])
            except ValueError:
                continue
            for ch in d.get("choices") or []:
                de = ch.get("delta") or ch.get("message") or {}
                think.append(de.get("reasoning_content") or de.get("reasoning") or "")
                ans.append(de.get("content") or "")
    return "".join(think), "".join(ans)


def ntok(text):
    if not text:
        return 0
    req = urllib.request.Request(H.CFG["proxy"]["url"] + "/tokenize", data=json.dumps({"prompt": text}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60)).get("count") or 0
    except Exception:
        return len(text) // 4


def words(t):
    return len(re.findall(r"\b\w+\b", re.sub(r"```.*?```", " code ", t or "", flags=re.S)))


def length_fit(q, answer):
    """1.0 inside the target range, falling off in log space (2x too long ~0.5), plus format cues."""
    lo, hi = q["words"]
    w = max(1, words(answer))
    s = 1.0 if lo <= w <= hi else max(0.0, 1 - abs(math.log2(w / (hi if w > hi else lo))) / 2)
    heads = len(re.findall(r"^#{1,6} ", answer, re.M))
    bullets = len(re.findall(r"^\s*(?:[-*]|\d+[.)])\s", answer, re.M))
    if q["format"] in ("prose", "short") and (heads > 0 or bullets > 6):
        s -= 0.25                     # structure where plain prose fits better
    if q["format"] == "short" and w > 3 * hi:
        s -= 0.25
    if q["format"] == "steps" and bullets < 2:
        s -= 0.15
    return round(max(0.0, s) * 10, 1)


def cmd_run(a):
    if a.resume:      # survive interrupts: same settings, only questions without a saved result run
        out = os.path.abspath(a.resume if os.path.isdir(a.resume) else os.path.join(H.ROOT, "runs", a.resume))
        run = os.path.basename(out)
        prev = json.load(open(os.path.join(out, "run.json")))
        if prev["model_label"] != a.model:
            sys.exit(f"--resume: {run} was run with --model {prev['model_label']}")
        a.effort, a.repeats, a.label = prev.get("effort", ""), int(prev["repeats"]), prev.get("label", a.label)
        qs = [QS[i] for i in prev["questions"]]
        ep_id, model = H.ensure_endpoint()
        if model != prev["served_model"]:
            sys.exit(f"--resume: the endpoint now serves {model}, the run used {prev['served_model']}")
    else:
        qs = [q for q in QS.values() if not a.only or any(q["id"].startswith(p) for p in a.only.split(","))]
        run = f"answerfit-{time.strftime('%Y%m%d-%H%M%S')}-{a.label}-{a.model}"
        out = os.path.join(H.ROOT, "runs", run)
        os.makedirs(out)
        ep_id, model = H.ensure_endpoint()
        json.dump({"model_label": a.model, "served_model": model, "label": a.label, "effort": a.effort,
                   "questions": [q["id"] for q in qs], "repeats": a.repeats, "started": time.time()},
                  open(os.path.join(out, "run.json"), "w"), indent=1)
    print(f"run {run}: {len(qs)} questions x {a.repeats}, model {model}", flush=True)
    for rep in range(1, a.repeats + 1):
        for q in qs:
            key = f"{q['id']}.r{rep}"
            if os.path.exists(os.path.join(out, f"{key}.json")):
                continue
            try:
                ask_one(a, q, rep, key, run, out, ep_id, model)
            except Exception as e:  # noqa: BLE001   one bad question must not end the run; a resume retries it
                print(f"  {key:26s} ERROR {type(e).__name__}: {e}", flush=True)
    print(f"done: {out}")


def ask_one(a, q, rep, key, run, out, ep_id, model):
    H.proxy_tag(f"{run}/{key}")
    sid = H.new_chat(f"answerfit {run} {key}", ep_id, model)
    events, t0 = [], time.time()
    H.stream_turn(sid, ep_id, model, q["q"], a.effort, events, t0)
    wall = time.time() - t0
    time.sleep(1.0)
    _, hist = H.request(H.ODY, "GET", f"/api/history/{sid}")
    answer, meta = H.final_answer(hist)
    recs = H.model_calls(f"{run}/{key}")
    toks = [e for e in events if "delta" in e and e.get("type") is None]
    think = "".join(e["delta"] for e in toks if e.get("thinking")) or stream_texts(recs)[0]
    ttft = next((e["t"] for e in toks), None)                         # first token (thinking counts)
    ttfa = next((e["t"] for e in toks if not e.get("thinking")), None)  # first ANSWER token
    res = {"id": q["id"], "repeat": rep, "session": sid, "answer": answer, "wall_s": round(wall, 2),
           "ttft_s": ttft, "ttfa_s": ttfa, "think_tokens": ntok(think), "answer_tokens": ntok(answer), "words": words(answer),
           "length_fit": length_fit(q, answer), **H.summarize_calls(recs)}
    json.dump(res, open(os.path.join(out, f"{key}.json"), "w"), indent=1)
    print(f"  {key:26s} {wall:6.1f}s think {res['think_tokens']:5d} answer {res['answer_tokens']:5d} "
          f"words {res['words']:4d} lenfit {res['length_fit']}", flush=True)


JUDGE = """You grade an assistant's answer to an everyday question. Be strict and calibrated.

Question: {q}
Expected format: {fmt}. A good answer is roughly {lo}-{hi} words. This answer has {w} words.
Must-have points for a correct, complete answer:
{must}

Answer to grade:
<<<
{answer}
>>>

Score three things from 0 to 10:
- correctness: are the facts right? Any error, invented detail or wrong claim lowers this sharply. Missing points do
  NOT lower correctness (that is completeness).
- completeness: how many must-have points are covered (clearly, not just name-dropped)?
- fit: is the length and format right for THIS question? Longer is NOT better: padding, restating the question,
  unnecessary headings/lists, disclaimers and covering things nobody asked about all lower fit. Too short to be
  useful also lowers it. Answer-first is better.
Reply with JSON only: {{"correctness": n, "completeness": n, "fit": n, "why": "<one short sentence>"}}"""


def judge_one(q, answer, model):
    prompt = JUDGE.format(q=q["q"], fmt=q["format"], lo=q["words"][0], hi=q["words"][1], w=words(answer),
                          must="\n".join(f"- {m}" for m in q["must"]), answer=answer[:12000])
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.0, "max_tokens": 4000,
            "chat_template_kwargs": {"enable_thinking": False, "thinking": False}}
    txt = ""
    for attempt in range(3):          # a network hiccup must not end an overnight queue
        try:
            req = urllib.request.Request(H.CFG["proxy"]["url"] + "/v1/chat/completions", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            txt = json.load(urllib.request.urlopen(req, timeout=600))["choices"][0]["message"]["content"] or ""
            break
        except Exception as e:  # noqa: BLE001
            if attempt == 2:
                return {"error": f"request failed: {type(e).__name__}: {e}"[:300]}
            time.sleep(10)
    m = re.search(r"\{[^{}]*\"correctness\"[^{}]*\}", txt, re.S)
    if not m:
        return {"error": txt[:300]}
    try:                              # tolerate small JSON slips (trailing comma, "8/10")
        raw = re.sub(r",\s*}", "}", m.group(0))
        d = json.loads(raw)
        num = lambda v: float(str(v).split("/")[0])
        return {k: max(0.0, min(10.0, num(d.get(k, 0)))) for k in ("correctness", "completeness", "fit")} | {"why": str(d.get("why", ""))[:200]}
    except (ValueError, TypeError) as e:
        return {"error": f"unparsable judge reply ({e}): {txt[:250]}"}


def cmd_judge(a):
    _, served = H.request(H.CFG["proxy"]["url"], "GET", "/v1/models")
    model = served["data"][0]["id"]
    H.proxy_tag(f"{os.path.basename(a.run)}/judge")
    for f in sorted(glob.glob(os.path.join(a.run, "*.r*.json"))):
        r = json.load(open(f))
        if "judge" in r and "error" not in r["judge"] and not a.again:   # errors are retried
            continue
        r["judge"] = judge_one(QS[r["id"]], r["answer"], model)
        r["judge_model"] = model
        if "fit" in r["judge"]:
            r["fit_final"] = round((r["judge"]["fit"] + r["length_fit"]) / 2, 2)
        json.dump(r, open(f, "w"), indent=1)
        print(f"  {os.path.basename(f):30s} {r['judge']}", flush=True)


def load(run):
    return [json.load(open(f)) for f in sorted(glob.glob(os.path.join(run, "*.r*.json")))]


def agg(rs):
    m = lambda k: sum(k(r) for r in rs) / len(rs) if rs else float("nan")
    j = [r for r in rs if "fit_final" in r]
    mj = lambda k: sum(k(r) for r in j) / len(j) if j else float("nan")
    return {"n": len(rs), "think_tok": m(lambda r: r["think_tokens"]), "answer_tok": m(lambda r: r["answer_tokens"]),
            "words": m(lambda r: r["words"]), "wall_s": m(lambda r: r["wall_s"]),
            "ttfa_s": m(lambda r: r.get("ttfa_s") or r["wall_s"]),
            "correct": mj(lambda r: r["judge"]["correctness"]), "complete": mj(lambda r: r["judge"]["completeness"]),
            "fit": mj(lambda r: r["fit_final"]), "len_fit": m(lambda r: r["length_fit"])}


def cmd_report(a):
    runs = [a.run] + ([a.other] if a.other else [])
    cols = ["n", "think_tok", "answer_tok", "words", "wall_s", "ttfa_s", "correct", "complete", "fit", "len_fit"]
    lines = ["| run | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for r in runs:
        g = agg(load(r))
        lines.append(f"| {os.path.basename(r)} | " + " | ".join(f"{g[c]:.1f}" if isinstance(g[c], float) else str(g[c]) for c in cols) + " |")
    for fmt in ("short", "prose", "list", "steps"):
        for r in runs:
            g = agg([x for x in load(r) if QS[x["id"]]["format"] == fmt])
            lines.append(f"| {fmt}: {os.path.basename(r)[-30:]} | " + " | ".join(f"{g[c]:.1f}" if isinstance(g[c], float) else str(g[c]) for c in cols) + " |")
    md = "\n".join(lines) + "\n"
    print(md)
    open(os.path.join(a.run, "report.md"), "w").write(md)


def cmd_sheet(a):
    rs = load(a.run)
    random.Random(7).shuffle(rs)
    rs = rs[:a.n]
    rows = []
    for i, r in enumerate(rs):
        q = QS[r["id"]]
        rows.append(f"<section><h3>{i + 1}. {html.escape(q['q'])}</h3><pre>{html.escape(r['answer'])}</pre>"
                    f"<p>Your scores 0-10 - correctness: ___ completeness: ___ fit (length/format): ___ "
                    f"<small>(id {r['id']}.r{r['repeat']})</small></p></section>")
    page = ("<!doctype html><meta charset=utf-8><title>Rate these answers</title><style>body{font:15px system-ui;"
            "max-width:860px;margin:auto}pre{white-space:pre-wrap;background:#f6f6f6;padding:10px}</style>"
            "<h1>Rate these answers (judge spot-check)</h1><p>Judge scores are hidden on purpose.</p>" + "".join(rows))
    p = os.path.join(a.run, "rate-me.html")
    open(p, "w").write(page)
    print(p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("run"); r.add_argument("--model", required=True); r.add_argument("--label", default="baseline")
    r.add_argument("--only", default=""); r.add_argument("--repeats", type=int, default=1); r.add_argument("--effort", default=""); r.add_argument("--resume", default="")
    j = sp.add_parser("judge"); j.add_argument("run"); j.add_argument("--again", action="store_true")
    rp = sp.add_parser("report"); rp.add_argument("run"); rp.add_argument("other", nargs="?")
    sh = sp.add_parser("sheet"); sh.add_argument("run"); sh.add_argument("n", nargs="?", type=int, default=12)
    a = ap.parse_args()
    {"run": cmd_run, "judge": cmd_judge, "report": cmd_report, "sheet": cmd_sheet}[a.cmd](a)
