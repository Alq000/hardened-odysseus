# Concurrency validation (glm53, sandbox server)

Pass rule (fixed before the run): aggregate generated tok/s at 2 parallel requests must be >= 1.30x serial.

| parallel | aggregate gen tok/s (median of 3) |
|---|---|
| 1 | 14.42 |
| 2 | 9.98 (0.69x) |
| 3 | 10.91 |

Verdict: FAIL -> all experiments stay serial (validate.sh set N=0). Running two requests at once is slower in total,
which fits the offload profile: decode is bound by CPU memory bandwidth (expert weights in RAM), so parallel requests
compete for the same bandwidth instead of sharing the weight reads. prun.py is not used.
