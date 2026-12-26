# GLM-5.3-Flash decode speed on the eval server: ~18 tok/s (correcting an earlier ~10)

The user measures ~18.6 tok/s for GLM-5.3-Flash on titan's real setup; earlier reports here said ~10 tok/s.
Measured from data that already existed (no extra GPU run): the eval proxy records every model request with its
generated tokens, total time and time to first byte.

**Method** (`decode_speed.py`): per request, generated tokens / (total time − time to first byte); only long
generations (≥ 300 tokens), HTTP 200, no overlapping request. Run over the proxy logs of five glm53 runs.

**Result** (`output.txt`):

| run | requests | median | p10 | p90 |
|---|---|---|---|---|
| phase-1 baseline | 97 | 16.8 | 15.3 | 18.4 |
| race: Odysseus loop | 116 | 18.2 | 16.8 | 19.8 |
| race: thin loop | 96 | 18.5 | 17.3 | 19.7 |
| race: Pydantic AI | 97 | 17.4 | 15.6 | 19.8 |
| effort high (partial) | 14 | 18.9 | 17.9 | 20.0 |

- **The eval server decodes at the same speed as titan's real setup (~18–19 tok/s).** The ~10 tok/s figure was
  wrong; it most likely divided generated tokens by whole request time, which includes prompt processing.
- Corrected where it was used: the Phase 1 draft (thinking is ~57 of 103 s per task, not "most"), the
  answer-not-streamed note (hidden answer time ~5.5 s median, not 10 s), the cache-hunt note (conclusion unchanged).
- The phase-1 baseline is a little slower (16.8). Not investigated; it ran on an earlier server start and before
  several harness fixes, so its conditions differ from the later runs.
