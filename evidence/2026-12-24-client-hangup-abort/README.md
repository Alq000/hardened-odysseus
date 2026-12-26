# A client that hangs up now aborts its model request (llm_gate.py + eval proxy)

## Found (glm53 baseline redo, 12-24 12:55-13:04)
Right after task X01, Odysseus sent a background request (no task tag; most likely skill extraction, whose timeout is
30 s in the baseline tree) and gave up on it - but the request ran on for 247 s, because the proxy in front of vLLM
kept its upstream connection open and vLLM never learned that the client had left. glm53 runs one request at a time,
so the next task's requests queued behind it, timed out after ~60 s, were retried, and each abandoned try kept running
too: 9 minutes in which every request ended "client-gone" (ttfb 150-340 s). X02.r2 and X03.r2 failed outright
(X03.r2: 0 model calls, "Model request failed"); X07.r2 and X08.r2 also lost requests.

titan's `llm_gate.py` has the same shape: once it has forwarded a request it only reads the upstream; a client that
hangs up is noticed only when the gate writes to it - for a non-streaming or queued request that is when the answer is
finished. So on titan an Odysseus background call that times out would keep glm53 busy for nobody, and the user's next
message would wait behind it.

## Fix
- `llm_gate.py`: while the response is piped, also watch the client; when it hangs up, close the upstream
  connection (vLLM aborts a request whose connection drops). The upstream connection is now always closed in
  `finally`. Counter `client_gone` in the gate state. Diff: `llm_gate.hangup.diff`.
- Eval proxy (`evals/harness/proxy.py`, dev only): a watcher thread does the same; such requests are logged as
  `client-gone`. Diff: `proxy.hangup.diff`.

## Tested
- New `titan-browser/tests/test_llm_gate_disconnect.py` (slow fake upstream that thinks for 4 s):
  old gate: the upstream ran the full 4 s and answered nobody (test fails); fixed gate: upstream closed < 2 s after
  the hang-up; a client that waits still gets the whole answer. All gate tests: 33 passed (`tests_gate_all.txt`).
- Eval proxy, same fake (`proxy_hangup_test.txt`): old -> upstream answered after 4.0 s for nobody; fixed -> upstream
  closed at 0.5 s (right at the hang-up); a waiting client still gets HTTP 200.
- Live, real glm53 behind the fixed proxy (`live_vllm_test.txt`): a non-streaming request with max_tokens 3000, client
  hangs up after 3 s; the next request is answered 3.6 s later. (Had the abandoned generation kept running, the next
  request would have queued behind minutes of it, like the 247 s orphan above; this vLLM build doesn't log aborts at
  INFO level, so the timing is the evidence.)

## Effect on the glm53 baseline
The 4 affected results were redone with the fixed proxy (old results kept in `_superseded/`): X02.r2, X03.r2 and
X08.r2 now PASS; X07.r2 still fails (the known dev-only owner artifact). glm53 baseline: 75/92 -> 78/92 = 84.8% raw,
94.0% adjusted (repeat 2: 80.4% -> 87.0% raw).

## Files
`titan-browser/files/llm_gate.py` (titan, via cc promote), `titan-browser/tests/test_llm_gate_disconnect.py`,
`evals/harness/proxy.py` (dev only).
