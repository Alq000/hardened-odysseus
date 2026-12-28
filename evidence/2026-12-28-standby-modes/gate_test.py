"""llm_gate in front of qwen4 (GPU workbench): dev endpoints blocked on the public socket, auto-sleep after 20 s idle,
wake on the next chat request (timed, 3 cycles). Public = what Odysseus/agent/cc-llm get; control = launcher only."""
import json, socket, sys, time, urllib.request
PUB, CTL = "/work/.gpu-home/gate/pub.sock", "/work/.gpu-home/gate/ctl.sock"

def uhttp(sock, method, path, body=None, timeout=600):
    s = socket.socket(socket.AF_UNIX); s.settimeout(timeout); s.connect(sock)
    data = json.dumps(body).encode() if body is not None else b""
    s.sendall(f"{method} {path} HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode() + data)
    out = b""
    while c := s.recv(65536):
        out += c
    head, _, b = out.partition(b"\r\n\r\n")
    return int(head.split()[1]), b.decode("utf-8", "replace")

def direct_sleeping():
    with urllib.request.urlopen("http://gpu:8000/is_sleeping", timeout=10) as r:
        return json.loads(r.read())["is_sleeping"]

def chat():
    t0 = time.time()
    st, b = uhttp(PUB, "POST", "/v1/chat/completions", {"model": "qwen4-35b-a3b", "max_tokens": 20, "temperature": 0,
        "messages": [{"role": "user", "content": "What is 17*23? Answer with the number only."}],
        "chat_template_kwargs": {"enable_thinking": False}})
    ans = json.loads(b)["choices"][0]["message"]["content"].strip() if st == 200 else b[:200]
    return st, round(time.time() - t0, 2), ans

out = {"blocked": {}}
for m, p in (("POST", "/sleep?level=1"), ("POST", "/wake_up"), ("GET", "/is_sleeping"), ("POST", "/collective_rpc"),
             ("POST", "/reset_prefix_cache"), ("POST", "/start_profile"), ("POST", "/v1/chat/completions/../../sleep"),
             ("POST", "/%73leep"), ("GET", "/v1/models?x=/sleep")):
    st, b = uhttp(PUB, m, p, {} if m == "POST" else None)
    out["blocked"][f"{m} {p}"] = st
out["vllm_still_awake_after_attempts"] = direct_sleeping() is False
out["chat_through_gate"] = chat()
cycles = []
for i in range(3):
    t0 = time.time()
    while True:
        s = json.loads(uhttp(CTL, "GET", "/state")[1])
        if s["asleep"] or time.time() - t0 > 90:
            break
        time.sleep(1)
    rec = {"asleep_after_s": round(time.time() - t0, 1), "asleep": s["asleep"], "sleep_broken": s["sleep_broken"],
           "vllm_is_sleeping": direct_sleeping()}
    rec["chat_wakes_it"] = chat()
    rec["gate_last_wake_s"] = json.loads(uhttp(CTL, "GET", "/state")[1])["last_wake_s"]
    rec["chat_after_wake"] = chat()
    cycles.append(rec); print(i, rec, flush=True)
out["cycles"] = cycles
out["state"] = json.loads(uhttp(CTL, "GET", "/state")[1])
print(json.dumps(out, indent=1))
