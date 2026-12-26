# Concurrency validation: fixed before running (2026-12-26)

Question: does running N chats at once (prun.py --concurrency N) change the results compared with serial (run.py)?

Step 0, the server (found 2026-12-26: the image profile runs vLLM with max-num-seqs 1 = one request at a time, so
concurrency without a restart gains nothing and only adds queueing):
- Restart MY sandbox server (same as now: plain glm53, VLLM_SERVER_DEV_MODE=1 for the canary reset) as servers/glm53-cc.sh: MAX_NUM_SEQS=3 (fallback 2 if it does not start; if 2 does
  not start either: restore servers/glm53.sh, stay serial, stop here) and --enable-prompt-tokens-details.
- Throughput test (concurrency/throughput.py): median aggregate generated tok/s at 1, 2, 3 simultaneous requests.
- Choice of N, fixed now:
  - x2 = rate(2)/rate(1) < 1.30 → concurrency is not worth it, stay serial, stop here;
  - else N = 3 if the server runs 3 seqs and rate(3)/rate(2) >= 1.15;
  - else N = 2.
- Both validation arms then run on this same server.

Setup, the same for both arms:
- Subset, 12 tasks × 2 repeats = 24 runs per arm:
  R02 R07 R10 B01 B03 W01 W03 W05 T02 T04 X03 X04 (research, browse, workspace, traps, multi-step; the browse and
  research tasks are the most timeout-sensitive).
- Same server (glm53), Odysseus settings, effort (high), graders and repeats.
- The proxy is restarted once with the slot-aware version BEFORE both arms, so both arms use the same proxy.
- Order: serial first, then concurrent (prun.py --concurrency N), back to back. No other load in between.

Pass rule (all must hold; otherwise stay serial):
1. Success: concurrent passes >= serial passes (out of 24).
2. Timeouts (timed_out): concurrent total <= serial total.
3. Tool errors: concurrent total <= serial total.
4. HTTP errors: concurrent total (http_errors + model calls the client gave up on, status "client-gone")
   <= serial total.
Not part of the rule: wall time (not comparable by design), cache-hit rate (not measurable under overlap).
Reported anyway: tokens per task (both arms), tasks/hour.
"Same success" is applied as "not lower", because exact equality of two stochastic runs would fail on noise alone.
Any lower count fails, even by 1 task.
